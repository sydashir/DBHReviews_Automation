from __future__ import annotations

from datetime import datetime

import anthropic
from loguru import logger

from src.clients.anthropic_client import extract_from_text
from src.config import Config
from src.models import ExtractionConfidence, Platform, ReviewEntry


def extract(
    body: str,
    client: anthropic.Anthropic,
    config: Config,
    received_at: datetime,
    staff_id: str,
    run_id: str,
    source_message_id: str,
) -> ReviewEntry | None:
    system_prompt = config.load_prompt("text_extraction")

    try:
        result = extract_from_text(
            client=client,
            message_body=body,
            system_prompt=system_prompt,
            model=config.anthropic_model_fallback,
        )
    except Exception as exc:
        logger.error(f"Text extraction failed for message {source_message_id}: {exc}")
        return None

    msg_type = result.get("message_type", "unclear")
    if msg_type in ("acknowledgment", "question", "unclear"):
        logger.info(f"Text message classified as '{msg_type}', skipping")
        return None

    reviewer_name = result.get("reviewer_name")
    if not reviewer_name:
        logger.info("No reviewer name found in text message, skipping")
        return None

    note = "Screenshot not provided — name only" if msg_type == "reviewer_name_only" else None
    if result.get("needs_followup"):
        note = (note or "") + " | Flagged for followup"

    return ReviewEntry(
        reviewer_name=reviewer_name,
        star_rating=None,
        review_text=result.get("review_text"),
        platform=Platform.UNKNOWN,
        has_text=bool(result.get("review_text")),
        word_count=len((result.get("review_text") or "").split()),
        quality_score=0,
        review_date=received_at,
        extraction_confidence=ExtractionConfidence.MEDIUM,
        extraction_notes=f"Extracted from plain text message. type={msg_type}",
        source_message_id=source_message_id,
        staff_id=staff_id,
        run_id=run_id,
        note=note,
    )
