from __future__ import annotations

import time
from typing import Any

from googleapiclient.discovery import Resource
from googleapiclient.errors import HttpError
from loguru import logger


def build_service(creds) -> Resource:
    from googleapiclient.discovery import build
    return build("sheets", "v4", credentials=creds)


def get_tab_names(service: Resource, sheet_id: str) -> list[str]:
    meta = service.spreadsheets().get(spreadsheetId=sheet_id).execute()
    return [s["properties"]["title"] for s in meta.get("sheets", [])]


def get_sheet_id_for_tab(service: Resource, sheet_id: str, tab_name: str) -> int | None:
    meta = service.spreadsheets().get(spreadsheetId=sheet_id).execute()
    for s in meta.get("sheets", []):
        if s["properties"]["title"] == tab_name:
            return s["properties"]["sheetId"]
    return None


def read_range(service: Resource, sheet_id: str, range_: str) -> list[list[str]]:
    result = service.spreadsheets().values().get(
        spreadsheetId=sheet_id,
        range=range_,
    ).execute()
    return result.get("values", [])


def append_row(service: Resource, sheet_id: str, tab_name: str, row: list[Any]) -> str:
    body = {"values": [row]}
    result = service.spreadsheets().values().append(
        spreadsheetId=sheet_id,
        range=f"'{tab_name}'!A:K",
        valueInputOption="USER_ENTERED",
        insertDataOption="INSERT_ROWS",
        body=body,
    ).execute()
    return result.get("updates", {}).get("updatedRange", "")


def write_range(service: Resource, sheet_id: str, range_: str, values: list[list[Any]]) -> None:
    service.spreadsheets().values().update(
        spreadsheetId=sheet_id,
        range=range_,
        valueInputOption="RAW",
        body={"values": values},
    ).execute()


def clear_range(service: Resource, sheet_id: str, range_: str) -> None:
    service.spreadsheets().values().clear(
        spreadsheetId=sheet_id,
        range=range_,
        body={},
    ).execute()


def get_all_values(service: Resource, sheet_id: str, tab_name: str) -> list[list[str]]:
    return read_range(service, sheet_id, f"'{tab_name}'!A:Z")


def create_tab(service: Resource, sheet_id: str, tab_name: str) -> None:
    body = {
        "requests": [{
            "addSheet": {
                "properties": {"title": tab_name}
            }
        }]
    }
    service.spreadsheets().batchUpdate(spreadsheetId=sheet_id, body=body).execute()
    logger.info(f"Created tab '{tab_name}' in sheet {sheet_id}")


def duplicate_tab(service: Resource, sheet_id: str, source_tab: str, new_tab: str) -> None:
    src_sheet_id = get_sheet_id_for_tab(service, sheet_id, source_tab)
    if src_sheet_id is None:
        raise ValueError(f"Tab '{source_tab}' not found in sheet {sheet_id}")

    meta = service.spreadsheets().get(spreadsheetId=sheet_id).execute()
    max_index = max(s["properties"]["index"] for s in meta["sheets"])

    body = {
        "requests": [{
            "duplicateSheet": {
                "sourceSheetId": src_sheet_id,
                "insertSheetIndex": max_index + 1,
                "newSheetName": new_tab,
            }
        }]
    }
    service.spreadsheets().batchUpdate(spreadsheetId=sheet_id, body=body).execute()
    logger.info(f"Duplicated tab '{source_tab}' -> '{new_tab}' in sheet {sheet_id}")


def freeze_tab_as_values(service: Resource, sheet_id: str, tab_name: str) -> None:
    """Replaces all formulas in a tab with their current computed values."""
    values = get_all_values(service, sheet_id, tab_name)
    if not values:
        return
    clear_range(service, sheet_id, f"'{tab_name}'!A:Z")
    time.sleep(0.5)
    write_range(service, sheet_id, f"'{tab_name}'!A1", values)
    logger.info(f"Froze tab '{tab_name}' as static values in sheet {sheet_id}")


def batch_write(service: Resource, requests: list[dict], sheet_id: str) -> None:
    service.spreadsheets().batchUpdate(
        spreadsheetId=sheet_id,
        body={"requests": requests},
    ).execute()


# A  Staff Member | B  Review Name | C  Date | D  BU | E  Platform |
# F  Not Live | G  Family/Friend of | H  Note |
# I  Sub-Total Payout | J  Best Review Award | K  Total Payout
_HEADER_LABELS = [
    "Staff Member", "Review Name", "Date (Notified)", "BU", "Platform",
    "Not Live", "Family/Friend of", "Note",
    "Sub-Total Payout", "Best Review Award", "Total Payout",
]
_HEADER_COL_WIDTHS = [150, 180, 120, 80, 90, 80, 100, 300, 130, 150, 120]


def setup_tab_headers(service: Resource, sheet_id: str, tab_name: str) -> None:
    """Write the 11-column header row and apply formatting to a month tab."""
    tab_id = get_sheet_id_for_tab(service, sheet_id, tab_name)
    if tab_id is None:
        logger.warning(f"Cannot format tab '{tab_name}' — sheetId not found")
        return

    write_range(service, sheet_id, f"'{tab_name}'!A1:K1", [_HEADER_LABELS])

    requests: list[dict] = [
        # Freeze row 1
        {
            "updateSheetProperties": {
                "properties": {
                    "sheetId": tab_id,
                    "gridProperties": {"frozenRowCount": 1},
                },
                "fields": "gridProperties.frozenRowCount",
            }
        },
        # Dark blue header background + white bold text (A–K)
        {
            "repeatCell": {
                "range": {
                    "sheetId": tab_id,
                    "startRowIndex": 0,
                    "endRowIndex": 1,
                    "startColumnIndex": 0,
                    "endColumnIndex": 11,
                },
                "cell": {
                    "userEnteredFormat": {
                        "backgroundColor": {"red": 0.102, "green": 0.235, "blue": 0.369},
                        "textFormat": {
                            "bold": True,
                            "foregroundColor": {"red": 1.0, "green": 1.0, "blue": 1.0},
                        },
                        "horizontalAlignment": "CENTER",
                    }
                },
                "fields": "userEnteredFormat(backgroundColor,textFormat,horizontalAlignment)",
            }
        },
        # Currency format for columns I, J, K (indices 8–10, data rows only)
        {
            "repeatCell": {
                "range": {
                    "sheetId": tab_id,
                    "startRowIndex": 1,
                    "endRowIndex": 1000,
                    "startColumnIndex": 8,
                    "endColumnIndex": 11,
                },
                "cell": {
                    "userEnteredFormat": {
                        "numberFormat": {
                            "type": "CURRENCY",
                            "pattern": '"$"#,##0.00',
                        }
                    }
                },
                "fields": "userEnteredFormat.numberFormat",
            }
        },
    ]

    # Column widths A–K
    for col_idx, width_px in enumerate(_HEADER_COL_WIDTHS):
        requests.append({
            "updateDimensionProperties": {
                "range": {
                    "sheetId": tab_id,
                    "dimension": "COLUMNS",
                    "startIndex": col_idx,
                    "endIndex": col_idx + 1,
                },
                "properties": {"pixelSize": width_px},
                "fields": "pixelSize",
            }
        })

    batch_write(service, requests, sheet_id)
    logger.info(f"Applied header formatting to '{tab_name}' in sheet {sheet_id}")
