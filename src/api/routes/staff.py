from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException

from typing import List
from src.api.models import StaffCreateRequest, StaffUpdateRequest, AssignNumberRequest

router = APIRouter(prefix="/api", tags=["staff"])


def _get_registry_path() -> Path:
    from src.config import load_config
    config = load_config()
    return config.staff_registry_path


@router.get("/staff")
async def get_staff():
    path = _get_registry_path()
    raw = json.loads(path.read_text())

    total = len(raw)
    with_phone = sum(1 for s in raw if s.get("phone_numbers"))
    with_sheet = sum(1 for s in raw if s.get("individual_sheet_id"))
    missing = sum(1 for s in raw if not s.get("phone_numbers") or not s.get("individual_sheet_id"))

    return {
        "stats": {
            "total": total,
            "with_phone": with_phone,
            "with_sheet": with_sheet,
            "missing_data": missing,
        },
        "staff": raw,
    }


@router.post("/staff")
async def create_staff(body: StaffCreateRequest):
    path = _get_registry_path()
    raw = json.loads(path.read_text())

    # Determine facility code (simple slugify)
    facility_code = body.facility.upper().replace(" ", "_")

    new_member = {
        "name": body.name,
        "display_name_master": f"{body.name} ({body.facility})",
        "facility": body.facility,
        "facility_code": facility_code,
        "phone_numbers": [body.phone] if body.phone else [],
        "individual_sheet_id": "",
        "individual_sheet_url": body.sheet_url or "",
        "master_sheet_row": max((s.get("master_sheet_row", 0) for s in raw), default=2) + 1,
        "status": "active",
        "onboarded_date": None,
        "review_link": None,
        "email": body.email,
    }

    # Extract sheet ID from URL if provided
    if body.sheet_url and "/d/" in body.sheet_url:
        try:
            sheet_id = body.sheet_url.split("/d/")[1].split("/")[0]
            new_member["individual_sheet_id"] = sheet_id
        except Exception:
            pass

    raw.append(new_member)
    path.write_text(json.dumps(raw, indent=2, default=str))
    return {"status": "created", "member": new_member}


@router.put("/staff/{staff_name}")
async def update_staff(staff_name: str, body: StaffUpdateRequest):
    path = _get_registry_path()
    raw = json.loads(path.read_text())

    decoded_name = staff_name.replace("%20", " ").replace("+", " ")
    found = False
    for member in raw:
        if member["name"].lower() == decoded_name.lower():
            if body.phone is not None:
                phones = member.get("phone_numbers", [])
                if body.phone and body.phone not in phones:
                    phones.append(body.phone)
                member["phone_numbers"] = phones
            if body.sheet_id is not None:
                member["individual_sheet_id"] = body.sheet_id
            if body.sheet_url is not None:
                member["individual_sheet_url"] = body.sheet_url
                if "/d/" in body.sheet_url:
                    try:
                        member["individual_sheet_id"] = body.sheet_url.split("/d/")[1].split("/")[0]
                    except Exception:
                        pass
            if body.facility is not None:
                member["facility"] = body.facility
            if body.status is not None:
                member["status"] = body.status
            if body.email is not None:
                member["email"] = body.email
            found = True
            updated = member
            break

    if not found:
        raise HTTPException(404, f"Staff member '{decoded_name}' not found")

    path.write_text(json.dumps(raw, indent=2, default=str))
    return {"status": "updated", "member": updated}


@router.delete("/staff/{staff_name}")
async def delete_staff(staff_name: str):
    path = _get_registry_path()
    raw = json.loads(path.read_text())
    decoded_name = staff_name.replace("%20", " ").replace("+", " ")
    new_raw = [m for m in raw if m["name"].lower() != decoded_name.lower()]
    if len(new_raw) == len(raw):
        raise HTTPException(404, f"Staff member '{decoded_name}' not found")
    path.write_text(json.dumps(new_raw, indent=2, default=str))
    return {"status": "deleted", "name": decoded_name}


from pydantic import BaseModel


class BulkStatusRequest(BaseModel):
    names: List[str]
    status: str


class BulkDeleteRequest(BaseModel):
    names: List[str]


@router.post("/staff/bulk/status")
async def bulk_update_status(body: BulkStatusRequest):
    if body.status not in ("active", "inactive"):
        raise HTTPException(400, "status must be 'active' or 'inactive'")
    path = _get_registry_path()
    raw = json.loads(path.read_text())
    lower_names = {n.lower() for n in body.names}
    updated = 0
    for member in raw:
        if member["name"].lower() in lower_names:
            member["status"] = body.status
            updated += 1
    path.write_text(json.dumps(raw, indent=2, default=str))
    return {"status": "updated", "count": updated}


@router.post("/staff/bulk/delete")
async def bulk_delete_staff(body: BulkDeleteRequest):
    path = _get_registry_path()
    raw = json.loads(path.read_text())
    lower_names = {n.lower() for n in body.names}
    new_raw = [m for m in raw if m["name"].lower() not in lower_names]
    deleted = len(raw) - len(new_raw)
    path.write_text(json.dumps(new_raw, indent=2, default=str))
    return {"status": "deleted", "count": deleted}


@router.post("/staff/onboard")
async def onboard_staff(body: StaffCreateRequest):
    """Full onboarding: adds registry entry + optionally duplicates template sheet
    and wires IMPORTRANGE into master sheet.

    If sheet_url is provided: skip Drive copy, link directly to that sheet.
    If no sheet_url and TEMPLATE_SHEET_ID is set: duplicate template via Drive API.
    If no sheet_url and no template: registry-only entry (sheet must be linked later).
    """
    from src.config import load_config
    from src.registry.staff_registry import StaffRegistry

    config = load_config()
    path = config.staff_registry_path
    registry = StaffRegistry(path)

    # Resolve sheet_id from provided URL
    sheet_id = ""
    sheet_url = body.sheet_url or ""
    if sheet_url and "/d/" in sheet_url:
        try:
            sheet_id = sheet_url.split("/d/")[1].split("/")[0]
        except Exception:
            sheet_id = ""

    if sheet_id or not config.template_sheet_id:
        # No Drive copy needed — use provided sheet or leave blank
        from src.models import StaffMember
        from datetime import datetime

        facility_code = body.facility.upper().replace(" ", "_")
        member = StaffMember(
            name=body.name,
            display_name_master=f"{body.name} ({body.facility})",
            facility=body.facility,
            facility_code=facility_code,
            phone_numbers=[body.phone] if body.phone else [],
            individual_sheet_id=sheet_id,
            individual_sheet_url=sheet_url,
            master_sheet_row=0,
            status="active",
            onboarded_date=datetime.utcnow(),
            email=body.email,
        )
        registry.add(member)
        registry.save()
        return {
            "status": "added",
            "sheet_created": False,
            "member": json.loads(member.model_dump_json()),
        }

    # Full onboarding: duplicate template + add IMPORTRANGE to master sheet
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from src.clients import drive_client, gmail_client, sheets_client
        from src.flows.onboarding import onboard_new_staff

        creds = Credentials.from_authorized_user_file(str(config.google_credentials_path))
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
        gmail_svc = gmail_client.build_service(creds)
        sheets_svc = sheets_client.build_service(creds)
        drive_svc = drive_client.build_service(creds)
    except Exception as exc:
        raise HTTPException(500, f"Auth failed: {exc}")

    try:
        member = onboard_new_staff(
            phone=body.phone or "",
            first_message="",
            gmail_svc=gmail_svc,
            sheets_svc=sheets_svc,
            drive_svc=drive_svc,
            registry=registry,
            config=config,
            dry_run=False,
        )
        if not member:
            raise HTTPException(500, "Onboarding failed — check TEMPLATE_SHEET_ID in .env")
        # Update name/facility/email fields (onboard_new_staff uses phone-based placeholder)
        from src.models import StaffMember
        from datetime import datetime
        updated_raw = json.loads(path.read_text())
        for entry in updated_raw:
            if entry["name"] == member.name:
                entry["name"] = body.name
                entry["display_name_master"] = f"{body.name} ({body.facility})"
                entry["facility"] = body.facility
                entry["facility_code"] = body.facility.upper().replace(" ", "_")
                if body.email:
                    entry["email"] = body.email
                break
        path.write_text(json.dumps(updated_raw, indent=2, default=str))
        member = json.loads(member.model_dump_json())
        member["name"] = body.name
        return {"status": "onboarded", "sheet_created": True, "member": member}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, f"Onboarding failed: {exc}")


@router.post("/staff/assign-number")
async def assign_number(body: AssignNumberRequest):
    path = _get_registry_path()
    raw = json.loads(path.read_text())

    found = False
    for member in raw:
        if member["name"].lower() == body.staff_name.lower():
            phones = member.get("phone_numbers", [])
            if body.phone not in phones:
                phones.append(body.phone)
            member["phone_numbers"] = phones
            found = True
            break

    if not found:
        raise HTTPException(404, f"Staff member '{body.staff_name}' not found")

    path.write_text(json.dumps(raw, indent=2, default=str))
    return {"status": "assigned", "phone": body.phone, "staff": body.staff_name}
