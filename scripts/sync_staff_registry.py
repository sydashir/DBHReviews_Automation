"""
Reads the master Google Sheet and updates config/staff_registry.json
with current staff names, sheet URLs, and sheet IDs.

Column B of the master sheet contains =IMPORTRANGE("sheet_url", ...) formulas
that reference each staff member's individual payout sheet. The sheet URL
(and thus sheet ID) is embedded in the formula.

Column C is plain display text, not a hyperlink — the task description was wrong
about C; the actual data is in B.

Run: python3 -m src.main sync-registry
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from loguru import logger

# Phone number pattern — rows that are just phone numbers, not staff names
_PHONE_RE = re.compile(r"^\s*[‪‬()\d\s\-+]+\s*$")
# Metadata row patterns to skip
_SKIP_PATTERNS = ["month:", "total cost:", "est. monthly"]

# IMPORTRANGE URL extractor — col B formula looks like:
# =iferror(IMPORTRANGE("https://docs.google.com/spreadsheets/d/SHEET_ID/...", "..."), 0)
_IMPORTRANGE_URL_RE = re.compile(
    r'IMPORTRANGE\("(https://docs\.google\.com/spreadsheets/d/[^"]+)"',
    re.IGNORECASE,
)


def sync(config=None, creds=None) -> None:
    if config is None:
        import sys
        sys.path.insert(0, str(Path(__file__).parent.parent))
        from src.config import load_config
        config = load_config()

    if creds is None:
        import google.auth.exceptions
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        creds = Credentials.from_authorized_user_file(str(config.google_credentials_path))
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except google.auth.exceptions.TransportError as exc:
                logger.error(f"Token refresh failed (network error): {exc}")
                raise
            except google.auth.exceptions.RefreshError as exc:
                logger.error(f"Token refresh failed (auth error): {exc}")
                raise

    from src.clients import sheets_client
    svc = sheets_client.build_service(creds)

    tabs = sheets_client.get_tab_names(svc, config.master_sheet_id)
    logger.info(f"Master sheet tabs: {tabs}")

    # Use first tab — it's the most recent month (e.g. "Apr 2026")
    latest_tab = tabs[0] if tabs else None
    if not latest_tab:
        logger.error("No tabs found in master sheet")
        return

    logger.info(f"Reading staff from tab: '{latest_tab}'")

    # Single API call: formattedValue (col A names) + userEnteredValue (col B formulas)
    row_data = _fetch_rows_with_formulas(svc, config.master_sheet_id, latest_tab)
    if not row_data:
        logger.error(f"No data in tab '{latest_tab}'")
        return

    existing_path = config.staff_registry_path
    with open(existing_path) as f:
        existing: list[dict] = json.load(f)
    existing_by_name = {e["display_name_master"]: e for e in existing}

    importrange_count = 0
    new_ids_filled = 0
    updated: list[dict] = []

    for row_idx, row in enumerate(row_data[1:], start=2):  # skip header row
        values = row.get("values", [])
        if not values:
            continue

        display_name = (values[0].get("formattedValue", "") if values else "").strip()
        if not display_name:
            continue

        # Skip metadata rows (Month:, Total Cost:, etc.)
        if any(display_name.lower().startswith(p) for p in _SKIP_PATTERNS):
            continue

        # Skip rows that are just phone numbers
        if _PHONE_RE.match(display_name):
            logger.info(f"Skipping phone-number row: {display_name!r}")
            continue

        # Column B (index 1) — IMPORTRANGE formula contains the individual sheet URL
        col_b = values[1] if len(values) > 1 else {}
        formula = col_b.get("userEnteredValue", {}).get("formulaValue", "")
        sheet_url = ""
        if formula:
            m = _IMPORTRANGE_URL_RE.search(formula)
            if m:
                sheet_url = m.group(1)
                importrange_count += 1
        sheet_id = _extract_sheet_id(sheet_url)

        if display_name in existing_by_name:
            entry = existing_by_name[display_name].copy()
            # Only fill if currently missing a confirmed sheet ID.
            # The 13 manually confirmed IDs from Voice messages are preserved.
            if sheet_id and not entry.get("individual_sheet_id"):
                entry["individual_sheet_url"] = sheet_url
                entry["individual_sheet_id"] = sheet_id
                logger.info(f"Sheet ID filled: {display_name} → {sheet_id}")
                new_ids_filled += 1
            elif entry.get("individual_sheet_id"):
                logger.debug(f"Preserving existing ID for {display_name}")
            entry["master_sheet_row"] = row_idx
        else:
            entry = {
                "name": _clean_name(display_name),
                "display_name_master": display_name,
                "facility": _infer_facility(display_name),
                "facility_code": "",
                "phone_numbers": [],
                "individual_sheet_id": sheet_id,
                "individual_sheet_url": sheet_url,
                "master_sheet_row": row_idx,
                "status": "active",
                "onboarded_date": None,
                "review_link": None,
                "email": None,
            }
            logger.info(f"New staff found in master: {display_name}")

        updated.append(entry)

    with open(existing_path, "w") as f:
        json.dump(updated, f, indent=2, default=str)

    with_id = sum(1 for e in updated if e.get("individual_sheet_id"))
    logger.info(
        f"Sync complete: {len(updated)} staff · "
        f"{importrange_count} IMPORTRANGE formulas found · "
        f"{new_ids_filled} new sheet IDs filled · "
        f"{with_id}/{len(updated)} total have sheet IDs"
    )

    # Drive fallback disabled — matches wrong files (hiking trails etc).
    # Use scripts/extract_sheet_ids.py (Gmail-based) to fill missing IDs instead.
    # _drive_fallback(updated, existing_path, creds)


def _fetch_rows_with_formulas(svc, spreadsheet_id: str, tab_name: str) -> list[dict]:
    """
    Single Sheets API call returning rowData with both formattedValue (col A names)
    and userEnteredValue (col B IMPORTRANGE formulas containing individual sheet URLs).

    The IMPORTRANGE formula in col B looks like:
        =iferror(IMPORTRANGE("https://docs.google.com/spreadsheets/d/SHEET_ID/...", ...), 0)

    Returns list of rowData dicts.
    """
    try:
        result = svc.spreadsheets().get(
            spreadsheetId=spreadsheet_id,
            ranges=[f"'{tab_name}'"],
            fields=(
                "sheets/data/rowData/values/formattedValue,"
                "sheets/data/rowData/values/userEnteredValue"
            ),
        ).execute()
        return result["sheets"][0]["data"][0].get("rowData", [])
    except Exception as exc:
        logger.error(f"Could not fetch sheet data for '{tab_name}': {exc}")
        return []


def _extract_sheet_id(url: str) -> str:
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9_-]+)", url)
    return m.group(1) if m else ""


def _clean_name(display_name: str) -> str:
    return re.sub(r"\s*\(.*?\)\s*", "", display_name).strip()


def _infer_facility(display_name: str) -> str:
    m = re.search(r"\(([^)]+)\)", display_name)
    return m.group(1).strip() if m else ""


# ── kept for reference only — disabled ───────────────────────────────────────
def _drive_fallback(staff_list: list[dict], registry_path, creds) -> None:
    """Disabled — matches wrong files. See scripts/extract_sheet_ids.py instead."""
    pass


if __name__ == "__main__":
    sync()
