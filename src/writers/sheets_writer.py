from __future__ import annotations

from googleapiclient.discovery import Resource
from loguru import logger

from src.clients import sheets_client
from src.models import ExtractionConfidence, ReviewEntry, StaffMember
from src.utils.date_utils import format_sheet_date, month_tab_name, prev_month_name

_PLATFORM_CODES = {
    "Google": "GBP",
    "Yelp": "Yelp",
    "Other": "Other",
    "Unknown": "",
}


def write_review(
    service: Resource,
    review: ReviewEntry,
    staff: StaffMember,
    dry_run: bool = True,
    sandbox_mode: bool = False,
    sandbox_sheet_id: str = "",
) -> bool:
    tab = month_tab_name(review.review_date)
    date_str = format_sheet_date(review.review_date)
    row = _build_row(review, date_str, staff)

    if dry_run:
        logger.info(f"[DRY RUN] Would write to '{tab}' for {staff.name}: {row}")
        return True

    if sandbox_mode and sandbox_sheet_id:
        sheet_id = sandbox_sheet_id
        logger.info(f"[SANDBOX] Routing write to sandbox sheet {sandbox_sheet_id}")
    else:
        sheet_id = staff.individual_sheet_id

    if not sheet_id:
        logger.warning(f"No sheet ID for {staff.name} — skipping write")
        return False

    if row_exists(service, sheet_id, tab, review.reviewer_name, date_str):
        logger.info(
            f"Skip duplicate: {review.reviewer_name} on {date_str} "
            f"already in '{tab}' for {staff.name}"
        )
        return False

    ensure_month_tab(service, sheet_id, tab)
    updated_range = sheets_client.append_row(service, sheet_id, tab, row)
    logger.info(f"Written row for {review.reviewer_name} -> {staff.name} @ {updated_range}")
    return True


def row_exists(service: Resource, sheet_id: str, tab: str, reviewer_name: str, date_str: str) -> bool:
    try:
        values = sheets_client.read_range(service, sheet_id, f"'{tab}'!A:B")
    except Exception:
        return False
    for row in values:
        if len(row) >= 2 and row[0] == reviewer_name and row[1] == date_str:
            return True
    return False


def ensure_month_tab(service: Resource, sheet_id: str, tab_name: str) -> None:
    existing = sheets_client.get_tab_names(service, sheet_id)
    if tab_name in existing:
        return

    prev = prev_month_name(tab_name)
    if prev in existing:
        logger.info(f"Duplicating tab '{prev}' -> '{tab_name}' for sheet {sheet_id}")
        sheets_client.duplicate_tab(service, sheet_id, prev, tab_name)
        sheets_client.clear_range(service, sheet_id, f"'{tab_name}'!A2:J")
    else:
        logger.info(f"Creating blank tab '{tab_name}' in sheet {sheet_id}")
        sheets_client.create_tab(service, sheet_id, tab_name)

    _ensure_tab_headers(service, sheet_id, tab_name)


def _ensure_tab_headers(service: Resource, sheet_id: str, tab_name: str) -> None:
    row1 = sheets_client.read_range(service, sheet_id, f"'{tab_name}'!A1:A1")
    if row1 and row1[0] and row1[0][0] == "Review Name":
        return
    sheets_client.setup_tab_headers(service, sheet_id, tab_name)


def _clean_note(review: ReviewEntry) -> str:
    if review.star_rating is None:
        return "⚠️ Star rating unclear — check original screenshot"
    reviewer = (review.reviewer_name or "").strip().lower()
    if not reviewer or reviewer == "unknown":
        return "⚠️ No reviewer name found in screenshot"
    if review.needs_manual_review or review.extraction_confidence == ExtractionConfidence.LOW:
        return "⚠️ Verify before paying — AI unsure of details"
    if review.sub_total_payout == 5.0:
        return "Short review — no written text"
    return ""


def _build_row(review: ReviewEntry, date_str: str, staff: StaffMember) -> list:
    platform_code = _PLATFORM_CODES.get(review.platform.value, "")
    note = _clean_note(review)
    payout = review.sub_total_payout or 0.0

    return [
        review.reviewer_name,   # A — Review Name
        date_str,               # B — Date (Notified)
        staff.facility,         # C — BU
        platform_code,          # D — Platform
        "",                     # E — Not Live (manual)
        "",                     # F — Family/Friend of (manual)
        note,                   # G — Note
        payout,                 # H — Sub-Total Payout
        "",                     # I — Best Review Award (mark_best_review_winner fills this)
        payout,                 # J — Total Payout (= H until best review is applied)
    ]


def mark_best_review_winner(
    service: Resource,
    sheet_id: str,
    tab: str,
    reviewer_name: str,
    date_str: str,
) -> bool:
    values = sheets_client.read_range(service, sheet_id, f"'{tab}'!A:J")
    for idx, row in enumerate(values):
        if len(row) >= 2 and row[0] == reviewer_name and row[1] == date_str:
            row_num = idx + 1
            try:
                sub_total = float(str(row[7]).replace("$", "").replace(",", "")) if len(row) > 7 and row[7] else 0.0
            except (ValueError, TypeError):
                sub_total = 0.0
            total = sub_total + 100.0
            sheets_client.write_range(
                service, sheet_id, f"'{tab}'!I{row_num}:J{row_num}",
                [[100.0, total]]
            )
            logger.info(f"Marked $100 Best Review Award for {reviewer_name} row {row_num}")
            return True
    logger.warning(f"Could not find row for {reviewer_name} on {date_str} to mark best review")
    return False
