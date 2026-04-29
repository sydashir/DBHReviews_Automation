from __future__ import annotations

from src.models import ReviewEntry

MONTHLY_CAP = 15
PAYOUT_FULL = 25.00
PAYOUT_MINIMAL = 5.00
PAYOUT_NONE = 0.00


def calculate_payout(star_rating: int | None, has_text: bool) -> float:
    """Compute sub-total payout from star rating and text presence.

    Payout rules:
      4 or 5 stars + has_text  → $25
      4 or 5 stars + no text   → $5
      1-3 stars                → $0
      star_rating unknown + has_text → $25 (flagged for manual verify)
      star_rating unknown + no text  → $5  (flagged for manual verify)

    Never returns $0 purely because stars could not be read — that penalises
    staff for a vision limitation. The note column carries the warning instead.
    """
    if star_rating is None:
        return PAYOUT_FULL if has_text else PAYOUT_MINIMAL
    if star_rating >= 4 and has_text:
        return PAYOUT_FULL
    if star_rating >= 4 and not has_text:
        return PAYOUT_MINIMAL
    return PAYOUT_NONE  # 1-3 stars


def qualify(review: ReviewEntry, existing_count: int) -> ReviewEntry:
    payout = calculate_payout(review.star_rating, review.has_text)
    over_cap = existing_count >= MONTHLY_CAP

    notes: list[str] = []
    if review.note:
        notes.append(review.note)
    if over_cap:
        notes.append(f"Over {MONTHLY_CAP}-review monthly cap (count={existing_count})")
    if review.star_rating is None:
        notes.append("Star rating unclear — verify screenshot before paying")
    if review.needs_manual_review:
        notes.append("Low confidence extraction — verify before paying")

    return review.model_copy(update={
        "sub_total_payout": payout if not over_cap else PAYOUT_NONE,
        "over_monthly_cap": over_cap,
        "note": " | ".join(notes) if notes else None,
    })
