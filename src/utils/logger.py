from __future__ import annotations

import sys
from datetime import datetime
from typing import TYPE_CHECKING

from loguru import logger

if TYPE_CHECKING:
    from googleapiclient.discovery import Resource
    from src.config import Config
    from src.models import AuditLogEntry


def configure_logger(log_level: str = "INFO") -> None:
    logger.remove()
    logger.add(
        sys.stderr,
        level=log_level,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
        colorize=True,
    )
    logger.add(
        "logs/dbh_{time:YYYY-MM-DD}.log",
        level="DEBUG",
        rotation="1 day",
        retention="30 days",
        compression="zip",
    )


class AuditLogger:
    SHEET_HEADERS = [
        "Timestamp", "Run ID", "Action", "Staff Name",
        "Source Message ID", "Confidence", "Status", "Error", "Detail",
    ]

    def __init__(self, sheets_service: "Resource", audit_sheet_id: str, run_id: str) -> None:
        self._svc = sheets_service
        self._sheet_id = audit_sheet_id
        self._run_id = run_id
        self._buffer: list[list] = []

    def log(self, entry: "AuditLogEntry") -> None:
        logger.log(
            "WARNING" if entry.status == "warning" else entry.status.upper(),
            f"[{entry.action}] staff={entry.staff_name} status={entry.status} {entry.detail}",
        )
        self._buffer.append([
            entry.timestamp.isoformat(),
            entry.run_id,
            entry.action,
            entry.staff_name or "",
            entry.source_message_id or "",
            entry.confidence or "",
            entry.status,
            entry.error or "",
            str(entry.detail),
        ])

    def flush(self) -> None:
        if not self._buffer or not self._sheet_id:
            self._buffer.clear()
            return
        try:
            self._svc.spreadsheets().values().append(
                spreadsheetId=self._sheet_id,
                range="Audit Log!A:I",
                valueInputOption="RAW",
                insertDataOption="INSERT_ROWS",
                body={"values": self._buffer},
            ).execute()
        except Exception as exc:
            logger.error(f"Audit sheet write failed: {exc}")
        finally:
            self._buffer.clear()

    def alert_operator(self, gmail_service: "Resource", operator_email: str, subject: str, body: str) -> None:
        from src.clients.gmail_client import send_email
        try:
            send_email(gmail_service, to=operator_email, subject=subject, body=body)
        except Exception as exc:
            logger.error(f"Operator alert email failed: {exc}")
