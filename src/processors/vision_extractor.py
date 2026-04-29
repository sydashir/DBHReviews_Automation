from __future__ import annotations

from datetime import datetime

import anthropic
from loguru import logger

from src.clients.anthropic_client import extract_reviews_from_image
from src.config import Config
from src.models import ExtractionConfidence, Platform, ReviewEntry


def _coerce_platform(raw: str | None) -> Platform:
    if not raw:
        return Platform.UNKNOWN
    lower = raw.lower()
    if "google" in lower:
        return Platform.GOOGLE
    if "yelp" in lower:
        return Platform.YELP
    if raw == "Other":
        return Platform.OTHER
    return Platform.UNKNOWN


def _confidence_meets_threshold(confidence: str, threshold: str) -> bool:
    order = {"high": 3, "medium": 2, "low": 1}
    return order.get(confidence, 0) >= order.get(threshold, 2)


def extract(
    image_bytes: bytes,
    client: anthropic.Anthropic,
    config: Config,
    received_at: datetime,
    staff_id: str,
    run_id: str,
    source_message_id: str,
    source_attachment_id: str,
) -> list[ReviewEntry]:
    system_prompt = config.load_prompt("vision_extraction")

    try:
        raw_results = extract_reviews_from_image(
            client=client,
            image_bytes=image_bytes,
            system_prompt=system_prompt,
            primary_model=config.anthropic_model_primary,
            fallback_model=config.anthropic_model_fallback,
        )
    except (anthropic.AuthenticationError, anthropic.BadRequestError):
        raise  # fatal — let monthly_run halt the entire run
    except Exception as exc:
        logger.error(f"Vision extraction failed for attachment {source_attachment_id}: {exc}")
        return []

    entries: list[ReviewEntry] = []
    for item in raw_results:
        confidence = item.get("extraction_confidence", "low")
        reviewer_name = item.get("reviewer_name")

        below_threshold = not _confidence_meets_threshold(
            confidence, config.vision_confidence_threshold
        )

        if below_threshold:
            if not reviewer_name:
                logger.warning(
                    f"Discarding low-confidence extraction with no reviewer name "
                    f"(confidence={confidence})"
                )
                continue
            logger.warning(
                f"Low-confidence extraction ({confidence}) — flagging for manual review: "
                f"reviewer={reviewer_name}"
            )
            entries.append(ReviewEntry(
                reviewer_name=reviewer_name,
                star_rating=item.get("star_rating"),
                review_text=item.get("review_text"),
                platform=_coerce_platform(item.get("platform")),
                has_text=bool(item.get("has_text", False)),
                word_count=int(item.get("word_count", 0)),
                quality_score=int(item.get("quality_score", 0)),
                facility_mentioned=item.get("facility_mentioned"),
                review_date=received_at,
                extraction_confidence=ExtractionConfidence(confidence),
                extraction_notes=item.get("extraction_notes"),
                needs_manual_review=True,
                source_message_id=source_message_id,
                source_attachment_id=source_attachment_id,
                staff_id=staff_id,
                run_id=run_id,
            ))
            continue

        if not reviewer_name:
            logger.warning("Skipping extraction with null reviewer_name")
            continue

        entries.append(ReviewEntry(
            reviewer_name=reviewer_name,
            star_rating=item.get("star_rating"),
            review_text=item.get("review_text"),
            platform=_coerce_platform(item.get("platform")),
            has_text=bool(item.get("has_text", False)),
            word_count=int(item.get("word_count", 0)),
            quality_score=int(item.get("quality_score", 0)),
            facility_mentioned=item.get("facility_mentioned"),
            review_date=received_at,
            extraction_confidence=ExtractionConfidence(confidence),
            extraction_notes=item.get("extraction_notes"),
            source_message_id=source_message_id,
            source_attachment_id=source_attachment_id,
            staff_id=staff_id,
            run_id=run_id,
        ))

    return entries
