from __future__ import annotations

from src.models import ReviewEntry

MONTHLY_CAP = 15
PAYOUT_FULL = 25.00
PAYOUT_MINIMAL = 5.00
PAYOUT_NONE = 0.00


def calculate_payout(star_rating: int | None, has_text: bool) -> float:
    if star_rating is None:
        return PAYOUT_NONE
    if star_rating == 5 and has_text:
        return PAYOUT_FULL
    if star_rating in (4, 5) and not has_text:
        return PAYOUT_MINIMAL
    return PAYOUT_NONE


def qualify(review: ReviewEntry, existing_count: int) -> ReviewEntry:
    if review.needs_manual_review:
        notes = [review.note] if review.note else []
        notes.append("⚠️ Low confidence — verify before paying")
        return review.model_copy(update={
            "sub_total_payout": PAYOUT_NONE,
            "note": " | ".join(notes),
        })

    payout = calculate_payout(review.star_rating, review.has_text)
    over_cap = existing_count >= MONTHLY_CAP

    notes: list[str] = []
    if review.note:
        notes.append(review.note)
    if over_cap:
        notes.append(f"Over {MONTHLY_CAP}-review monthly cap (count={existing_count})")
    if review.star_rating is None:
        notes.append("Star rating unknown — manual review required")

    return review.model_copy(update={
        "sub_total_payout": payout if not over_cap else PAYOUT_NONE,
        "over_monthly_cap": over_cap,
        "note": " | ".join(notes) if notes else None,
    })
