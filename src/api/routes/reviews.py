from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException

from src.api.models import ReviewUpdateRequest, OverrideBestReviewRequest

router = APIRouter(prefix="/api", tags=["reviews"])

RUN_CACHE = Path("data/run_cache")


def _load_month_cache(month: str) -> dict | None:
    slug = month.replace(" ", "_")
    path = RUN_CACHE / f"{slug}_latest.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


@router.get("/reviews/{month}")
async def get_reviews(month: str):
    cache = _load_month_cache(month)
    if not cache:
        return {"month": month, "reviews": [], "run_id": None}

    return {
        "month": month,
        "run_id": cache.get("run_id"),
        "dry_run": cache.get("dry_run"),
        "reviews": cache.get("reviews", []),
    }


@router.put("/reviews/{review_id}")
async def update_review(review_id: str, body: ReviewUpdateRequest):
    """
    review_id = "{month_slug}:{index}"
    e.g. "Apr_2026:3"
    """
    if ":" not in review_id:
        raise HTTPException(400, "review_id must be '{month_slug}:{index}'")

    month_slug, idx_str = review_id.rsplit(":", 1)
    try:
        idx = int(idx_str)
    except ValueError:
        raise HTTPException(400, "Invalid review index")

    month = month_slug.replace("_", " ")
    cache = _load_month_cache(month)
    if not cache:
        raise HTTPException(404, f"No run cache for {month}")

    reviews = cache.get("reviews", [])
    if idx < 0 or idx >= len(reviews):
        raise HTTPException(404, "Review index out of range")

    review = reviews[idx]["review"]
    updates = body.model_dump(exclude_none=True)
    for k, v in updates.items():
        if k == "payout":
            review["sub_total_payout"] = v
        else:
            review[k] = v

    slug = month.replace(" ", "_")
    path = RUN_CACHE / f"{slug}_latest.json"
    path.write_text(json.dumps(cache, indent=2, default=str))

    return {"status": "updated", "review": review}


@router.get("/best-review/{month}")
async def get_best_review(month: str):
    cache = _load_month_cache(month)
    if not cache:
        return {"month": month, "winner": None, "candidates": []}

    from src.flows.best_review import _compute_score, _get_eligible
    from src.models import ReviewEntry

    raw_reviews = cache.get("reviews", [])
    all_entries = []
    for item in raw_reviews:
        try:
            entry = ReviewEntry(**item["review"])
            all_entries.append(entry)
        except Exception:
            pass

    # All eligible reviews for the override dropdown
    eligible = _get_eligible(all_entries)
    candidates_out = []
    for rev in eligible:
        score = _compute_score(rev)
        candidates_out.append({
            "staff_id": rev.staff_id,
            "reviewer_name": rev.reviewer_name,
            "platform": rev.platform.value,
            "star_rating": rev.star_rating,
            "review_text": rev.review_text or "",
            "score": round(score * 100),
            "review_date": rev.review_date.isoformat() if rev.review_date else None,
        })

    # Use AI result from cache if available
    br = cache.get("best_review_result")
    if br:
        return {
            "month": month,
            "winner": br.get("winner"),
            "runner_up": br.get("runner_up"),
            "honorable_mentions": br.get("honorable_mentions", []),
            "winner_reason": br.get("winner_reason", ""),
            "score_breakdown": br.get("score_breakdown", {}),
            "selected_by": br.get("selected_by", ""),
            "candidates": candidates_out,
        }

    # Fallback: no AI result in cache — serve math-ranked candidates only
    return {"month": month, "winner": None, "candidates": candidates_out}


@router.post("/best-review/override")
async def override_best_review(body: OverrideBestReviewRequest):
    cache = _load_month_cache(body.month)
    if not cache:
        raise HTTPException(404, f"No run cache for {body.month}")

    # Find the review in cache
    matching = None
    for item in cache.get("reviews", []):
        rev = item["review"]
        if rev.get("staff_id") == body.staff_id and rev.get("reviewer_name") == body.reviewer_name:
            from src.models import ReviewEntry
            matching = (ReviewEntry(**rev), item["staff_name"])
            break

    if not matching:
        raise HTTPException(404, "Review not found in cache")

    winner_entry, staff_name = matching

    try:
        from src.config import load_config
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        import google.auth.exceptions
        from src.clients import gmail_client, sheets_client
        from src.registry.staff_registry import StaffRegistry

        config = load_config()
        creds = Credentials.from_authorized_user_file(str(config.google_credentials_path))
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except google.auth.exceptions.TransportError as exc:
                raise HTTPException(503, f"Token refresh network error: {exc}")
            except google.auth.exceptions.RefreshError as exc:
                raise HTTPException(401, f"Token refresh auth error: {exc}")
        sheets_svc = sheets_client.build_service(creds)
        gmail_svc = gmail_client.build_service(creds)
        registry = StaffRegistry(config.staff_registry_path)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, f"Auth failed: {exc}")

    staff = registry.find_by_name(staff_name)
    sheet_id = staff.individual_sheet_id if staff else ""

    from src.flows.best_review import apply_winner, send_notification_email, BestReviewResult
    apply_winner(sheets_svc, winner_entry, sheet_id, body.month, dry_run=False)

    override_reason = body.reason or "Manual override via dashboard"
    override_result = BestReviewResult(
        winner=winner_entry,
        runner_up=None,
        winner_reason=f"[OVERRIDE] {override_reason}",
        score_breakdown={},
        honorable_mentions=[],
        selected_by="manual-override",
    )
    send_notification_email(
        gmail_svc, override_result, body.month, config,
        total_payout=cache.get("total_payout", 0),
        total_reviews=cache.get("reviews_extracted", 0),
    )

    # Update cache with override result
    cache["best_review_result"] = override_result.to_dict()
    slug = body.month.replace(" ", "_")
    path = RUN_CACHE / f"{slug}_latest.json"
    path.write_text(json.dumps(cache, indent=2, default=str))

    return {"status": "overridden", "winner": body.reviewer_name, "staff": body.staff_id}
