from __future__ import annotations

from datetime import datetime

from googleapiclient.discovery import Resource
from loguru import logger

from src.clients import drive_client, gmail_client, sheets_client
from src.config import Config
from src.models import StaffMember
from src.registry.staff_registry import StaffRegistry


def onboard_new_staff(
    phone: str,
    first_message: str,
    gmail_svc: Resource,
    sheets_svc: Resource,
    drive_svc: Resource,
    registry: StaffRegistry,
    config: Config,
    dry_run: bool = True,
) -> StaffMember | None:
    if not config.template_sheet_id:
        logger.error("TEMPLATE_SHEET_ID not configured — cannot onboard new staff")
        return None

    display_name = f"New Staff ({phone})"
    sheet_name = f"{display_name} - Review Payout Tracker"

    if dry_run:
        logger.info(f"[DRY RUN] Would onboard new staff: phone={phone}")
        return None

    new_file = drive_client.copy_file(drive_svc, config.template_sheet_id, sheet_name)
    new_sheet_id = new_file["id"]
    new_sheet_url = new_file["webViewLink"]

    _clear_template_data(sheets_svc, new_sheet_id)

    if config.operator_email:
        drive_client.share_file(drive_svc, new_sheet_id, config.operator_email, role="writer")

    formula = (
        f'=IMPORTRANGE("https://docs.google.com/spreadsheets/d/{new_sheet_id}/edit", '
        f'"Review Counts!J8")'
    )
    sheets_client.append_row(
        sheets_svc,
        config.master_sheet_id,
        _current_month_tab(),
        [display_name, formula, new_sheet_url, "", "", "", "", ""],
    )

    member = StaffMember(
        name=display_name,
        display_name_master=display_name,
        facility="",
        facility_code="",
        phone_numbers=[phone],
        individual_sheet_id=new_sheet_id,
        individual_sheet_url=new_sheet_url,
        master_sheet_row=0,
        status="active",
        onboarded_date=datetime.utcnow(),
    )
    registry.add(member)
    registry.save()

    if config.operator_email:
        _send_approval_email(gmail_svc, phone, new_sheet_url, config)

    logger.info(f"Onboarded new staff: phone={phone} sheet={new_sheet_url}")
    return member


def _clear_template_data(sheets_svc: Resource, sheet_id: str) -> None:
    tabs = sheets_client.get_tab_names(sheets_svc, sheet_id)
    for tab in tabs:
        try:
            sheets_client.clear_range(sheets_svc, sheet_id, f"'{tab}'!A:Z")
        except Exception as exc:
            logger.warning(f"Could not clear tab '{tab}': {exc}")


def _current_month_tab() -> str:
    from src.utils.date_utils import month_tab_name
    return month_tab_name(datetime.utcnow())


def _send_approval_email(gmail_svc: Resource, phone: str, sheet_url: str, config: Config) -> None:
    body = (
        f"New staff member detected from phone: {phone}\n\n"
        f"A new payout tracker has been created:\n{sheet_url}\n\n"
        f"Action required:\n"
        f"1. Identify the staff member and update the registry with their name and facility\n"
        f"2. Send them their facility review link and QR codes\n"
        f"3. Update the master sheet row with their correct name\n\n"
        f"— DBH Review Automation"
    )
    gmail_client.send_email(
        gmail_svc,
        to=config.operator_email,
        subject=f"[DBH] New Staff Detected — {phone}",
        body=body,
    )
    logger.info(f"Operator approval email sent for new staff: {phone}")
