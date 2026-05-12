from __future__ import annotations

import base64
import email
import re
from datetime import datetime, timezone
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Iterator

from googleapiclient.discovery import Resource
from loguru import logger

_VOICE_SENDER_DOMAIN = "txt.voice.google.com"
# Phone is embedded in the From address: digits.1{10-digit-phone}.hash@txt.voice.google.com
# Hash may contain hyphens (e.g. 8RM-BB52sR), so use [\w-]+ not \w+
_PHONE_FROM_HEADER_RE = re.compile(r"\d+\.1(\d{10})\.[\w-]+@txt\.voice\.google\.com")


def build_service(creds) -> Resource:
    from googleapiclient.discovery import build
    return build("gmail", "v1", credentials=creds)


def iter_voice_messages(service: Resource, start: str, end: str) -> Iterator[dict]:
    """Yields full message dicts for all Voice-forwarded SMS/MMS emails in [start, end).

    Args:
        start: YYYY/MM/DD
        end:   YYYY/MM/DD (exclusive)
    """
    query = f"from:@{_VOICE_SENDER_DOMAIN} after:{start} before:{end}"
    page_token = None

    while True:
        kwargs: dict = {"userId": "me", "q": query}
        if page_token:
            kwargs["pageToken"] = page_token

        result = service.users().messages().list(**kwargs).execute()
        for stub in result.get("messages", []):
            yield _get_full_message(service, stub["id"])

        page_token = result.get("nextPageToken")
        if not page_token:
            break


def _get_full_message(service: Resource, msg_id: str) -> dict:
    return service.users().messages().get(
        userId="me",
        id=msg_id,
        format="full",
    ).execute()


def parse_sender_phone(raw_msg: dict) -> str | None:
    """Extracts sender phone from the Gmail message's From header.

    Google Voice SMS forwards come from:
      '{gv_number}.1{sender_10_digits}.{hash}@txt.voice.google.com'
    """
    headers = raw_msg.get("payload", {}).get("headers", [])
    for h in headers:
        if h.get("name") == "From":
            m = _PHONE_FROM_HEADER_RE.search(h["value"])
            if m:
                return f"+1{m.group(1)}"
    return None


def parse_received_at(message: dict) -> datetime:
    """Extracts the exact received timestamp from Gmail internal date (milliseconds epoch)."""
    internal_date_ms = int(message.get("internalDate", 0))
    return datetime.fromtimestamp(internal_date_ms / 1000, tz=timezone.utc)


def extract_body_and_attachments(message: dict) -> tuple[str, list[dict]]:
    """Returns (plain_text_body, list_of_attachment_metadata)."""
    payload = message.get("payload", {})
    body_text = _extract_text(payload)
    attachments = _collect_attachments(payload)
    return body_text, attachments


def _extract_text(payload: dict) -> str:
    mime = payload.get("mimeType", "")
    if mime == "text/plain":
        data = payload.get("body", {}).get("data", "")
        return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace") if data else ""

    parts = payload.get("parts", [])
    for part in parts:
        if part.get("mimeType") == "text/plain":
            data = part.get("body", {}).get("data", "")
            return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace") if data else ""
        if "parts" in part:
            text = _extract_text(part)
            if text:
                return text
    return ""


def _collect_attachments(payload: dict, result: list | None = None) -> list[dict]:
    if result is None:
        result = []
    mime = payload.get("mimeType", "")
    if mime.startswith("image/"):
        body = payload.get("body", {})
        if body.get("attachmentId"):
            result.append({
                "attachment_id": body["attachmentId"],
                "mime_type": mime,
                "filename": payload.get("filename", "attachment"),
                "size": body.get("size", 0),
            })
    for part in payload.get("parts", []):
        _collect_attachments(part, result)
    return result


def download_attachment(service: Resource, message_id: str, attachment_id: str) -> bytes:
    result = service.users().messages().attachments().get(
        userId="me",
        messageId=message_id,
        id=attachment_id,
    ).execute()
    return base64.urlsafe_b64decode(result["data"] + "==")


def send_email(
    service: Resource,
    to: str,
    subject: str,
    body: str,
    attachments: list[Path] | None = None,
) -> dict:
    if attachments:
        msg: MIMEMultipart | MIMEText = MIMEMultipart()
        msg.attach(MIMEText(body, "plain"))
        for path in attachments:
            with open(path, "rb") as f:
                part = MIMEApplication(f.read(), Name=path.name)
            part["Content-Disposition"] = f'attachment; filename="{path.name}"'
            msg.attach(part)
    else:
        msg = MIMEText(body, "plain")

    msg["to"] = to
    msg["subject"] = subject

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    return service.users().messages().send(
        userId="me",
        body={"raw": raw},
    ).execute()


def search_reply_from(service: Resource, from_email: str, subject_contains: str, after_date: str) -> list[dict]:
    """Searches for a reply from a given sender after a date."""
    query = f"from:{from_email} subject:{subject_contains!r} after:{after_date}"
    result = service.users().messages().list(userId="me", q=query).execute()
    messages = result.get("messages", [])
    return [_get_full_message(service, m["id"]) for m in messages]
