from __future__ import annotations

from datetime import date, datetime, timedelta
from calendar import monthrange


_MONTH_ABBR = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4,
    "may": 5, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

_MONTH_NAMES = [
    "", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


def parse_month_range(month_str: str) -> tuple[date, date]:
    """'Mar 2026' -> (date(2026,3,1), date(2026,4,1))

    The end date is the FIRST DAY OF THE NEXT MONTH because Gmail's
    before: filter is exclusive. Using the last day of the month (e.g.
    Mar 31) would silently drop all messages received on that day.
    """
    parts = month_str.strip().split()
    if len(parts) != 2:
        raise ValueError(f"Expected 'Mon YYYY', got: {month_str!r}")
    month_num = _MONTH_ABBR.get(parts[0].lower())
    if not month_num:
        raise ValueError(f"Unknown month abbreviation: {parts[0]!r}")
    year = int(parts[1])
    start = date(year, month_num, 1)
    if month_num == 12:
        end = date(year + 1, 1, 1)
    else:
        end = date(year, month_num + 1, 1)
    return start, end


def format_sheet_date(dt: datetime | date) -> str:
    """Returns MM/DD/YYYY as required by staff sheets."""
    return dt.strftime("%m/%d/%Y")


def month_tab_name(dt: datetime | date) -> str:
    """Returns tab name like 'Mar 2026'."""
    return f"{_MONTH_NAMES[dt.month]} {dt.year}"


def next_month_name(tab_name: str) -> str:
    """'Mar 2026' -> 'Apr 2026'"""
    start, _ = parse_month_range(tab_name)
    if start.month == 12:
        next_dt = date(start.year + 1, 1, 1)
    else:
        next_dt = date(start.year, start.month + 1, 1)
    return month_tab_name(next_dt)


def prev_month_name(tab_name: str) -> str:
    """'Mar 2026' -> 'Feb 2026'"""
    start, _ = parse_month_range(tab_name)
    if start.month == 1:
        prev_dt = date(start.year - 1, 12, 1)
    else:
        prev_dt = date(start.year, start.month - 1, 1)
    return month_tab_name(prev_dt)


def gmail_date_format(dt: date) -> str:
    """Returns YYYY/MM/DD for Gmail API query strings."""
    return dt.strftime("%Y/%m/%d")
