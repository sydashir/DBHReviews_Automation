from __future__ import annotations

from googleapiclient.discovery import Resource
from loguru import logger

from src.clients import sheets_client
from src.models import ExtractionConfidence, ReviewEntry, StaffMember
from src.utils.date_utils import format_sheet_date, month_tab_name, prev_month_name

# Column layout (0-indexed): A=0 Staff Member, B=1 Review Name, C=2 Date,
# D=3 BU, E=4 Platform, F=5 Not Live, G=6 Family/Friend of, H=7 Note,
# I=8 Sub-Total Payout, J=9 Best Review Award, K=10 Total Payout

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
    seen_this_run: set | None = None,
) -> bool:
    tab = month_tab_name(review.review_date)
    date_str = format_sheet_date(review.review_date)

    # Run-level dedup (within a single run, across all messages)
    if seen_this_run is not None:
        bu = review.facility_mentioned or staff.facility
        key = (staff.name, review.reviewer_name, date_str, bu, review.platform.value)
        if key in seen_this_run:
            logger.warning(
                f"DUPLICATE SKIPPED: {review.reviewer_name} already recorded "
                f"for {staff.name} on {date_str} [{review.platform.value}|{bu}] in this run"
            )
            return False
        seen_this_run.add(key)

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

    # Sheet-level dedup (prevents double-writes across separate runs)
    platform_code = _PLATFORM_CODES.get(review.platform.value, "")
    bu = review.facility_mentioned or staff.facility
    if row_exists(service, sheet_id, tab, review.reviewer_name, date_str, platform_code, bu):
        logger.info(
            f"DUPLICATE SKIPPED: {review.reviewer_name} on {date_str} "
            f"[{platform_code or 'unknown platform'}|{bu}] already in '{tab}' for {staff.name}"
        )
        return False

    ensure_month_tab(service, sheet_id, tab)
    updated_range = sheets_client.append_row(service, sheet_id, tab, row)
    logger.info(f"Written row for {review.reviewer_name} -> {staff.name} @ {updated_range}")
    return True


def row_exists(
    service: Resource, sheet_id: str, tab: str, reviewer_name: str, date_str: str,
    platform_code: str = "",
    bu: str = "",
) -> bool:
    """Check if an identical row already exists in the tab.

    Checks reviewer_name + date + platform + BU (facility).
    All four must match to be considered a duplicate — so the same patient
    reviewing the same staff member at two different facilities (e.g. District
    Recovery Community AND RR) on the same day is NOT blocked.
    Falls back gracefully when platform or BU are unknown (empty string).
    """
    try:
        values = sheets_client.read_range(service, sheet_id, f"'{tab}'!A:E")
    except Exception:
        return False
    for row in values:
        if len(row) < 3 or row[1] != reviewer_name or row[2] != date_str:
            continue
        if platform_code:
            row_platform = row[4] if len(row) >= 5 else ""
            if row_platform != platform_code:
                continue  # different platform — not a duplicate
        if bu:
            row_bu = row[3] if len(row) >= 4 else ""
            if row_bu != bu:
                continue  # different facility — not a duplicate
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
        sheets_client.clear_range(service, sheet_id, f"'{tab_name}'!A2:K")
    else:
        logger.info(f"Creating blank tab '{tab_name}' in sheet {sheet_id}")
        sheets_client.create_tab(service, sheet_id, tab_name)

    _ensure_tab_headers(service, sheet_id, tab_name)


def _ensure_tab_headers(service: Resource, sheet_id: str, tab_name: str) -> None:
    row1 = sheets_client.read_range(service, sheet_id, f"'{tab_name}'!A1:A1")
    if row1 and row1[0] and row1[0][0] == "Staff Member":
        return
    sheets_client.setup_tab_headers(service, sheet_id, tab_name)


def _clean_note(review: ReviewEntry) -> str:
    if review.star_rating is None:
        if review.has_text:
            if review.extraction_confidence == ExtractionConfidence.HIGH:
                return "⚠️ Stars unclear — verify screenshot"
            return "⚠️ Low confidence — verify before paying"
        return "⚠️ Stars and text unclear — verify"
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
    # Use the specific facility named in the review (e.g. "RR" vs "District Recovery Community")
    # so that a patient reviewing the same staff member at two locations produces distinct BU values.
    # Falls back to staff's registered facility when Claude couldn't identify one from the screenshot.
    bu = review.facility_mentioned or staff.facility

    return [
        staff.name,              # A — Staff Member
        review.reviewer_name,    # B — Review Name
        date_str,                # C — Date (Notified)
        bu,                      # D — BU (facility where the review was posted)
        platform_code,           # E — Platform
        "",                      # F — Not Live (manual)
        "",                      # G — Family/Friend of (manual)
        note,                    # H — Note
        payout,                  # I — Sub-Total Payout
        "",                      # J — Best Review Award (mark_best_review_winner fills this)
        payout,                  # K — Total Payout (= I until best review applied)
    ]


def mark_best_review_winner(
    service: Resource,
    sheet_id: str,
    tab: str,
    reviewer_name: str,
    date_str: str,
) -> bool:
    """Write $100 to column J and update column K (total) for the winner row.

    Column B (index 1) = Review Name, Column C (index 2) = Date,
    Column I (index 8) = Sub-Total Payout, Column J = Best Review Award,
    Column K = Total Payout.
    """
    values = sheets_client.read_range(service, sheet_id, f"'{tab}'!A:K")
    for idx, row in enumerate(values):
        if len(row) >= 3 and row[1] == reviewer_name and row[2] == date_str:
            row_num = idx + 1
            try:
                sub_total = (
                    float(str(row[8]).replace("$", "").replace(",", ""))
                    if len(row) > 8 and row[8]
                    else 0.0
                )
            except (ValueError, TypeError):
                sub_total = 0.0
            total = sub_total + 100.0
            sheets_client.write_range(
                service, sheet_id, f"'{tab}'!J{row_num}:K{row_num}",
                [[100.0, total]]
            )
            logger.info(
                f"Marked $100 Best Review Award for {reviewer_name} "
                f"(sub_total={sub_total}) at row {row_num}"
            )
            return True
    logger.warning(
        f"Could not find row for reviewer='{reviewer_name}' date='{date_str}' "
        f"in tab '{tab}' to mark best review"
    )
    return False


def write_winner_summary_row(
    service: Resource,
    sheet_id: str,
    tab: str,
    staff_name: str,
    reviewer_name: str,
) -> None:
    """Append a bold yellow summary row at the bottom of the month tab."""
    try:
        values = sheets_client.read_range(service, sheet_id, f"'{tab}'!A:A")
        last_data_row = len(values)
        summary_row_num = last_data_row + 2  # blank row gap then summary

        summary_text = (
            f"BEST REVIEW WINNER: {staff_name} — {reviewer_name} — $100 bonus awarded"
        )
        sheets_client.write_range(
            service, sheet_id,
            f"'{tab}'!A{summary_row_num}",
            [[summary_text]],
        )

        tab_id = sheets_client.get_sheet_id_for_tab(service, sheet_id, tab)
        if tab_id is not None:
            sheets_client.batch_write(service, [
                {
                    "repeatCell": {
                        "range": {
                            "sheetId": tab_id,
                            "startRowIndex": summary_row_num - 1,
                            "endRowIndex": summary_row_num,
                            "startColumnIndex": 0,
                            "endColumnIndex": 11,
                        },
                        "cell": {
                            "userEnteredFormat": {
                                "backgroundColor": {
                                    "red": 1.0, "green": 0.976, "blue": 0.804
                                },
                                "textFormat": {"bold": True},
                            }
                        },
                        "fields": "userEnteredFormat(backgroundColor,textFormat)",
                    }
                }
            ], sheet_id)

        logger.info(
            f"Written winner summary row for {staff_name} / {reviewer_name} "
            f"at row {summary_row_num} in '{tab}'"
        )
    except Exception as exc:
        logger.warning(f"Could not write winner summary row: {exc}")


def write_winner_to_master_sheet(
    service: Resource,
    master_sheet_id: str,
    tab: str,
    staff_name: str,
    reviewer_name: str,
    dry_run: bool = True,
) -> None:
    """Write the best review winner into cell G2 of the master sheet's month tab.

    Row 2 is the month metadata row (Month:, Total Cost:, Est. Monthly Reviews:).
    G2 is unused and safe — no IMPORTRANGE formulas in that cell.
    """
    if dry_run:
        logger.info(
            f"[DRY RUN] Would write best review winner '{staff_name}' "
            f"to master sheet tab '{tab}' cell G2"
        )
        return

    winner_text = f"Best Review Winner: {staff_name} — Reviewer: {reviewer_name}"

    try:
        sheets_client.write_range(
            service, master_sheet_id,
            f"'{tab}'!G2",
            [[winner_text]],
        )

        tab_id = sheets_client.get_sheet_id_for_tab(service, master_sheet_id, tab)
        if tab_id is not None:
            sheets_client.batch_write(service, [
                {
                    "repeatCell": {
                        "range": {
                            "sheetId": tab_id,
                            "startRowIndex": 1,
                            "endRowIndex": 2,
                            "startColumnIndex": 6,
                            "endColumnIndex": 7,
                        },
                        "cell": {
                            "userEnteredFormat": {
                                "backgroundColor": {
                                    "red": 1.0, "green": 0.976, "blue": 0.804
                                },
                                "textFormat": {"bold": True},
                            }
                        },
                        "fields": "userEnteredFormat(backgroundColor,textFormat)",
                    }
                }
            ], master_sheet_id)

        logger.info(
            f"Written best review winner to master sheet tab '{tab}' G2: {staff_name}"
        )
    except Exception as exc:
        logger.warning(f"Could not write winner to master sheet: {exc}")


def count_paid_rows_in_tab(
    service: Resource,
    sheet_id: str,
    tab: str,
) -> int:
    """Count rows that already have a Sub-Total Payout > 0 (column I, index 8)."""
    try:
        values = sheets_client.read_range(service, sheet_id, f"'{tab}'!I2:I1000")
        count = 0
        for row in values:
            if row and row[0]:
                try:
                    if float(str(row[0]).replace("$", "").replace(",", "")) > 0:
                        count += 1
                except (ValueError, TypeError):
                    pass
        return count
    except Exception:
        return 0
