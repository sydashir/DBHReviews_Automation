from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from rapidfuzz import fuzz
from loguru import logger

from src.clients import gbp_client
from src.models import ExtractionConfidence, Platform, ReviewEntry, StaffMember
from src.registry.staff_registry import StaffRegistry
from src.utils.date_utils import parse_month_range

_NAME_MATCH_THRESHOLD = 82


def scan(
    api_key: str,
    registry: StaffRegistry,
    month: str,
    run_id: str,
    profiles_path: Path,
) -> list[tuple[ReviewEntry, StaffMember]]:
    """Scan all active GBP profiles for reviews in the month via Places API.

    Returns (ReviewEntry, StaffMember) pairs ready to merge into the monthly pipeline.
    """
    if not api_key:
        logger.warning("GBP scan: GOOGLE_MAPS_API_KEY not set — skipping GBP scan")
        return []

    profiles = _load_profiles(profiles_path)
    active = [p for p in profiles if p.get("active") and p.get("facility_key")]
    if not active:
        logger.info("GBP scan: no active profiles configured, skipping")
        return []

    start_dt, end_dt = parse_month_range(month)
    start_naive = datetime(start_dt.year, start_dt.month, start_dt.day)
    end_naive = datetime(end_dt.year, end_dt.month, end_dt.day)

    results: list[tuple[ReviewEntry, StaffMember]] = []

    for profile in active:
        facility_key = profile["facility_key"]
        profile_name = profile.get("name", "")

        staff_at_facility = [
            s for s in registry.all_active()
            if s.facility.lower() == facility_key.lower()
        ]
        if not staff_at_facility:
            logger.debug(f"GBP scan: no staff registered for facility '{facility_key}', skipping '{profile_name}'")
            continue

        logger.info(f"GBP scan: scanning '{profile_name}' → facility='{facility_key}'")
        try:
            for review in gbp_client.iter_reviews_for_profile(api_key, profile, start_naive, end_naive):
                review_text = review.get("review_text") or ""
                staff = _find_staff_in_review(review_text, staff_at_facility)
                if not staff:
                    logger.info(
                        f"GBP scan: unattributed review from '{review['reviewer_name']}' "
                        f"at '{profile_name}' — no staff name found in text"
                    )
                    continue

                loc_display = review.get("location_display", profile_name)
                has_text = bool(review_text)
                entry = ReviewEntry(
                    reviewer_name=review["reviewer_name"],
                    star_rating=review["star_rating"],
                    review_text=review["review_text"],
                    platform=Platform.GOOGLE,
                    has_text=has_text,
                    word_count=len(review_text.split()),
                    quality_score=0,
                    facility_mentioned=loc_display,
                    review_date=review["review_date"],
                    extraction_confidence=ExtractionConfidence.HIGH,
                    extraction_notes=f"Auto-pulled from GBP profile: {loc_display}",
                    source_message_id=f"gbp:{review['gbp_review_name']}",
                    staff_id=staff.name,
                    run_id=run_id,
                )
                results.append((entry, staff))
                logger.info(
                    f"GBP scan: matched review '{review['reviewer_name']}' → {staff.name} "
                    f"at '{loc_display}'"
                )
        except Exception as exc:
            logger.warning(f"GBP scan: error reading reviews for '{profile_name}': {exc}")
            continue

    logger.info(f"GBP scan complete: {len(results)} attributed reviews found across {len(active)} active profiles")
    return results


def _load_profiles(path: Path) -> list[dict]:
    with open(path) as f:
        return json.load(f)


def _find_staff_in_review(review_text: str, staff_list: list[StaffMember]) -> StaffMember | None:
    if not review_text:
        return None

    text_lower = review_text.lower()
    best_score = 0
    best_staff: StaffMember | None = None

    for staff in staff_list:
        parts = staff.name.split()
        candidates = [staff.name] + [p for p in parts if len(p) > 2]
        for candidate in candidates:
            score = fuzz.partial_ratio(candidate.lower(), text_lower)
            if score > best_score:
                best_score = score
                best_staff = staff

    if best_score >= _NAME_MATCH_THRESHOLD:
        return best_staff
    return None
