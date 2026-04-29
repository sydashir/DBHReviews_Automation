from __future__ import annotations

from dataclasses import dataclass

from rapidfuzz import fuzz

MATCH_THRESHOLD = 75


@dataclass
class FacilityValidation:
    match: bool
    note: str | None = None


def validate(review_facility_mentioned: str | None, staff_facility: str) -> FacilityValidation:
    if not review_facility_mentioned:
        return FacilityValidation(match=True)

    score = fuzz.partial_ratio(
        review_facility_mentioned.lower(),
        staff_facility.lower(),
    )

    if score >= MATCH_THRESHOLD:
        return FacilityValidation(match=True)

    return FacilityValidation(
        match=False,
        note=(
            f"Review mentions '{review_facility_mentioned}' "
            f"but staff is assigned to '{staff_facility}' "
            f"(similarity={score}%)"
        ),
    )
