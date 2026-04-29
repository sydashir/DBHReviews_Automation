from __future__ import annotations

from googleapiclient.discovery import Resource
from loguru import logger

from src.clients import sheets_client
from src.config import Config
from src.models import MonthlyRunReport
from src.utils.date_utils import next_month_name


def finalize_month(
    month: str,
    report: MonthlyRunReport,
    gmail_svc: Resource,
    sheets_svc: Resource,
    config: Config,
    dry_run: bool = True,
) -> None:
    logger.info(f"Starting end-of-month finalization for {month}")

    if dry_run:
        logger.info(f"[DRY RUN] Would finalize {month}: freeze tabs, create next month tab")
        return

    _freeze_active_staff_tabs(sheets_svc, report, month, config)
    _create_next_month_tab(sheets_svc, month, config)

    logger.info(f"End-of-month finalization complete for {month}")


def _freeze_active_staff_tabs(
    sheets_svc: Resource,
    report: MonthlyRunReport,
    month: str,
    config: Config,
) -> None:
    from src.registry.staff_registry import StaffRegistry
    registry = StaffRegistry(config.staff_registry_path)

    for staff_name in report.staff_with_reviews:
        member = registry.find_by_name(staff_name)
        if not member or not member.individual_sheet_id:
            logger.warning(f"Cannot freeze tab for '{staff_name}' — no sheet ID in registry")
            continue
        try:
            sheets_client.freeze_tab_as_values(sheets_svc, member.individual_sheet_id, month)
        except Exception as exc:
            logger.error(f"Failed to freeze tab for {staff_name}: {exc}")


def _create_next_month_tab(sheets_svc: Resource, month: str, config: Config) -> None:
    next_tab = next_month_name(month)
    existing = sheets_client.get_tab_names(sheets_svc, config.master_sheet_id)

    if next_tab in existing:
        logger.info(f"Master sheet already has tab '{next_tab}' — skipping duplication")
        return

    try:
        sheets_client.duplicate_tab(sheets_svc, config.master_sheet_id, month, next_tab)
        sheets_client.clear_range(sheets_svc, config.master_sheet_id, f"'{next_tab}'!B:B")
        logger.info(f"Created next month tab '{next_tab}' in master sheet")
    except Exception as exc:
        logger.error(f"Failed to create next month tab: {exc}")
