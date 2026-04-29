from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

import anthropic
from googleapiclient.discovery import Resource
from loguru import logger

from src.clients import gmail_client
from src.config import Config
from src.models import ReviewEntry
from src.utils.date_utils import format_sheet_date
from src.writers.sheets_writer import mark_best_review_winner, write_winner_summary_row


@dataclass
class BestReviewResult:
    winner: ReviewEntry
    runner_up: ReviewEntry | None
    winner_reason: str
    score_breakdown: dict
    honorable_mentions: list[ReviewEntry]
    selected_by: str

    def to_dict(self) -> dict:
        return {
            "winner": _rev_summary(self.winner),
            "runner_up": _rev_summary(self.runner_up) if self.runner_up else None,
            "winner_reason": self.winner_reason,
            "score_breakdown": self.score_breakdown,
            "honorable_mentions": [_rev_summary(r) for r in self.honorable_mentions],
            "selected_by": self.selected_by,
        }


def _rev_summary(r: ReviewEntry) -> dict:
    return {
        "staff_id": r.staff_id,
        "reviewer_name": r.reviewer_name,
        "platform": r.platform.value,
        "star_rating": r.star_rating,
        "review_text": r.review_text or "",
        "review_date": r.review_date.isoformat() if r.review_date else None,
    }


# ─── Candidate filtering ──────────────────────────────────────────────────────

def _get_eligible(reviews: list[ReviewEntry]) -> list[ReviewEntry]:
    """$25 qualifying reviews only — $5 blank reviews not eligible."""
    return [
        r for r in reviews
        if r.star_rating == 5 and r.has_text and not r.over_monthly_cap and r.sub_total_payout == 25
    ]


def select_candidates(reviews: list[ReviewEntry], top_n: int = 3) -> list[ReviewEntry]:
    """Top N eligible reviews by weighted score — for dashboard display only."""
    eligible = _get_eligible(reviews)
    return sorted(eligible, key=_compute_score, reverse=True)[:top_n]


# ─── AI-based selection ───────────────────────────────────────────────────────

_SYSTEM_PROMPT = """\
You are evaluating Google and Yelp reviews submitted by staff members at District Behavioral Health (DBH), \
a behavioral health and addiction recovery organization. Each month, one staff member receives a $100 bonus \
for having the best patient review.

You must select the single best review based on these criteria in order of importance:

1. AUTHENTICITY & IMPACT — Does the review tell a real story? Does it describe a specific experience or \
transformation? Generic praise ("great place, very helpful") scores low. Personal stories ("my son was \
struggling and [name] helped us through the darkest time") score high.

2. STAFF RECOGNITION — Does the review specifically name or describe what the staff member did? Reviews \
that highlight individual staff contributions are more valuable.

3. EMOTIONAL RESONANCE — Does the review convey genuine emotion? Words like "saved", "changed my life", \
"grateful", "transformed" signal authentic experience.

4. DETAIL & SPECIFICITY — Does the reviewer describe specific treatments, interactions, or outcomes? \
Vague reviews score lower.

5. LENGTH — Longer reviews generally indicate more engagement, but a short powerful review beats a long \
generic one.

You must respond ONLY with valid JSON. No explanation outside JSON.\
"""


def select_best_review_with_ai(
    reviews: list[ReviewEntry],
    client: anthropic.Anthropic,
    model: str = "claude-sonnet-4-6",
) -> BestReviewResult | None:
    eligible = _get_eligible(reviews)

    if not eligible:
        logger.info("No qualified reviews for best review this month")
        return None

    if len(eligible) == 1:
        logger.info(f"Only one qualified review — auto-selecting {eligible[0].staff_id}")
        return BestReviewResult(
            winner=eligible[0],
            runner_up=None,
            winner_reason="Only qualified review this month",
            score_breakdown={},
            honorable_mentions=[],
            selected_by="auto-only-one",
        )

    formatted_parts = []
    for i, r in enumerate(eligible, 1):
        text = r.review_text or "(no text)"
        wc = len((r.review_text or "").split())
        formatted_parts.append(
            f"---\n"
            f"Review #{i} — Staff: {r.staff_id}\n"
            f"Reviewer: {r.reviewer_name}\n"
            f"Platform: {r.platform.value}\n"
            f"Stars: {r.star_rating}\n"
            f'Text: "{text}"\n'
            f"Word count: {wc}\n"
            f"---"
        )

    reviews_text = "\n".join(formatted_parts)
    n = len(eligible)

    user_prompt = (
        f"Here are all {n} reviews submitted this month. Select the best one.\n\n"
        f"{reviews_text}\n\n"
        "Respond with this exact JSON structure:\n"
        "{\n"
        '  "winner_index": 1,\n'
        '  "winner_staff": "Staff Name",\n'
        '  "winner_reviewer": "Reviewer Name",\n'
        '  "winner_reason": "2-3 sentence explanation of why this review was selected over others. Be specific about what made it stand out.",\n'
        '  "runner_up_index": 2,\n'
        '  "runner_up_staff": "Staff Name",\n'
        '  "score_breakdown": {\n'
        '    "authenticity": 9,\n'
        '    "staff_recognition": 8,\n'
        '    "emotional_resonance": 9,\n'
        '    "specificity": 7,\n'
        '    "length_bonus": 6\n'
        "  },\n"
        '  "honorable_mentions": [3, 5]\n'
        "}"
    )

    try:
        response = client.messages.create(
            model=model,
            max_tokens=1024,
            system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_prompt}],
        )
        raw = response.content[0].text.strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        data = json.loads(raw)

        winner_idx = int(data["winner_index"]) - 1
        if not (0 <= winner_idx < n):
            raise ValueError(f"winner_index {winner_idx + 1} out of range (n={n})")

        runner_up_raw = data.get("runner_up_index")
        runner_up_idx = int(runner_up_raw) - 1 if runner_up_raw else None
        runner_up = (
            eligible[runner_up_idx]
            if runner_up_idx is not None and 0 <= runner_up_idx < n and runner_up_idx != winner_idx
            else None
        )

        mentions_raw = data.get("honorable_mentions", [])
        honorable_mentions = [
            eligible[int(i) - 1]
            for i in mentions_raw
            if 1 <= int(i) <= n and int(i) - 1 != winner_idx
        ]

        logger.info(
            f"Claude AI selected best review: {eligible[winner_idx].staff_id} "
            f"(reviewer: {eligible[winner_idx].reviewer_name}) model={model}"
        )
        return BestReviewResult(
            winner=eligible[winner_idx],
            runner_up=runner_up,
            winner_reason=data.get("winner_reason", ""),
            score_breakdown=data.get("score_breakdown", {}),
            honorable_mentions=honorable_mentions,
            selected_by=model,
        )

    except Exception as exc:
        logger.warning(f"Claude AI best review selection failed ({exc}) — falling back to math scoring")
        return _fallback_select(eligible)


def _fallback_select(eligible: list[ReviewEntry]) -> BestReviewResult:
    scored = sorted(eligible, key=_compute_score, reverse=True)
    return BestReviewResult(
        winner=scored[0],
        runner_up=scored[1] if len(scored) > 1 else None,
        winner_reason="Selected by weighted scoring (AI unavailable)",
        score_breakdown={},
        honorable_mentions=scored[2:],
        selected_by="fallback-math",
    )


# ─── Weighted scoring (fallback) ──────────────────────────────────────────────

def _compute_score(review: ReviewEntry) -> float:
    text = (review.review_text or "").lower()
    words = text.split()

    word_score = min(len(words) / 100.0, 1.0) * 0.25
    quality_score = ((review.quality_score or 0) / 10.0) * 0.35

    specificity = 0.0
    staff_parts = [p.lower() for p in review.staff_id.split() if len(p) > 2]
    if any(p in text for p in staff_parts):
        specificity += 1 / 3
    _TREATMENT_WORDS = {
        "treatment", "therapy", "program", "detox", "recovery",
        "rehab", "sobriety", "sober", "rehabilitation", "counseling",
    }
    if any(w in text for w in _TREATMENT_WORDS):
        specificity += 1 / 3
    if review.facility_mentioned and review.facility_mentioned.lower() in text:
        specificity += 1 / 3
    specificity_score = specificity * 0.20

    _EMOTIONAL_WORDS = {
        "saved", "changed", "grateful", "life", "amazing", "incredible",
        "blessed", "miracle", "hope", "transform", "transformed", "healing",
        "healed", "compassion", "caring", "dedicated", "forever", "life-changing",
    }
    emotional_hits = sum(1 for w in _EMOTIONAL_WORDS if w in text)
    emotional_score = min(emotional_hits / 3.0, 1.0) * 0.20

    return round(word_score + quality_score + specificity_score + emotional_score, 4)


# ─── Sheet write ──────────────────────────────────────────────────────────────

def apply_winner(
    sheets_svc: Resource,
    winner: ReviewEntry,
    staff_sheet_id: str,
    month: str,
    dry_run: bool = True,
) -> None:
    date_str = format_sheet_date(winner.review_date)

    if dry_run:
        logger.info(
            f"[DRY RUN] Would mark {winner.reviewer_name} (staff: {winner.staff_id}) "
            f"as $100 winner in '{month}' tab"
        )
        return

    if not staff_sheet_id:
        logger.warning(f"No sheet ID for {winner.staff_id} — cannot write $100 award")
        return

    marked = mark_best_review_winner(
        sheets_svc, staff_sheet_id, month, winner.reviewer_name, date_str
    )
    if marked:
        write_winner_summary_row(
            sheets_svc, staff_sheet_id, month, winner.staff_id, winner.reviewer_name
        )
    logger.info(f"Best review winner applied: {winner.reviewer_name} for {month}")


# ─── Notification email ───────────────────────────────────────────────────────

def send_notification_email(
    gmail_svc: Resource,
    result: BestReviewResult,
    month: str,
    config: Config,
    total_payout: float = 0.0,
    total_reviews: int = 0,
) -> None:
    if not config.best_review_email:
        logger.warning("BEST_REVIEW_EMAIL not configured — skipping notification email")
        return

    winner = result.winner
    month_year = _format_month_year(month)
    sb = result.score_breakdown

    def _score_line(label: str, key: str) -> str:
        v = sb.get(key)
        val_str = f"{v}/10" if isinstance(v, int) else "—"
        return f"  • {label:<28} {val_str}"

    body_lines = [
        f"🏆 Best Review Winner — {month_year}\n",
        f"Winner:    {winner.staff_id}",
        f"Reviewer:  {winner.reviewer_name}",
        f"Platform:  {winner.platform.value}",
        f"Stars:     {winner.star_rating}/5\n",
        "Review Text:",
        f'  "{winner.review_text or "(no text)"}"\n',
        "Why Claude selected this review:",
        f"  {result.winner_reason}\n",
    ]

    if sb:
        body_lines += [
            "Score Breakdown:",
            _score_line("Authenticity & Impact:", "authenticity"),
            _score_line("Staff Recognition:", "staff_recognition"),
            _score_line("Emotional Resonance:", "emotional_resonance"),
            _score_line("Detail & Specificity:", "specificity"),
            _score_line("Length Bonus:", "length_bonus"),
            "",
        ]

    if result.runner_up:
        ru = result.runner_up
        preview = (ru.review_text or "")[:100]
        if len(ru.review_text or "") > 100:
            preview += "..."
        body_lines.append(f'Runner-up: {ru.staff_id} — "{preview}"\n')

    if result.honorable_mentions:
        names = ", ".join(r.staff_id for r in result.honorable_mentions)
        body_lines.append(f"Honorable Mentions: {names}\n")

    body_lines += [
        f"$100 has been automatically written to {winner.staff_id}'s payout sheet for {month_year}.\n",
        "─" * 60,
        f"Total reviews processed: {total_reviews}",
        f"Total payout this month: ${total_payout:.2f}",
        "─" * 60,
        f"This selection was made automatically by {result.selected_by}.",
        'To override: open the dashboard Best Review tab and click "Override Winner".',
    ]

    send_result = gmail_client.send_email(
        gmail_svc,
        to=config.best_review_email,
        subject=f"DBH Best Review Award — {month_year} — {winner.staff_id}",
        body="\n".join(body_lines),
    )
    msg_id = send_result.get("id") if send_result else None
    logger.info(f"Best review notification sent to {config.best_review_email} (msg_id={msg_id})")


def _format_month_year(month: str) -> str:
    try:
        return datetime.strptime(month, "%b %Y").strftime("%B %Y")
    except ValueError:
        return month
