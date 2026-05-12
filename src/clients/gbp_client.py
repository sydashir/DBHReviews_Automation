from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterator

import requests
from loguru import logger

_PLACES_BASE = "https://maps.googleapis.com/maps/api/place"


def find_place_id(api_key: str, name: str, address: str = "") -> str | None:
    """Look up a Google Places place_id by business name + address."""
    query = f"{name} {address}".strip() if address else name
    resp = requests.get(
        f"{_PLACES_BASE}/findplacefromtext/json",
        params={
            "input": query,
            "inputtype": "textquery",
            "fields": "place_id,name",
            "key": api_key,
        },
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("status") != "OK":
        logger.debug(f"find_place_id: '{query}' -> {data.get('status')} {data.get('error_message', '')}")
        return None
    candidates = data.get("candidates", [])
    return candidates[0]["place_id"] if candidates else None


def get_reviews(api_key: str, place_id: str) -> list[dict]:
    """Fetch up to 5 most-recent reviews for a place_id via Places Details API."""
    resp = requests.get(
        f"{_PLACES_BASE}/details/json",
        params={
            "place_id": place_id,
            "fields": "name,rating,user_ratings_total,reviews",
            "reviews_sort": "newest",
            "key": api_key,
        },
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("status") != "OK":
        logger.warning(f"get_reviews({place_id}): {data.get('status')} {data.get('error_message', '')}")
        return []

    result = data.get("result", {})
    reviews: list[dict] = []
    for rv in result.get("reviews", []):
        ts = rv.get("time", 0)
        try:
            review_dt = datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None)
        except (ValueError, OSError):
            continue
        reviews.append({
            "reviewer_name": rv.get("author_name", "Unknown"),
            "star_rating": int(rv.get("rating", 0)) or None,
            "review_text": (rv.get("text", "") or "").strip() or None,
            "review_date": review_dt,
            "place_id": place_id,
            # synthetic name so scanner can reference it in source_message_id
            "gbp_review_name": f"{place_id}/{ts}",
        })
    return reviews


def iter_reviews_for_profile(
    api_key: str,
    profile: dict,
    start_dt: datetime,
    end_dt: datetime,
) -> Iterator[dict]:
    """Yield reviews for a single GBP profile dict within [start_dt, end_dt).

    profile dict keys used: name, address (optional).
    Yields same dict shape as get_reviews() with an extra 'location_display' key.
    """
    name = profile.get("name", "")
    address = profile.get("address", "")
    place_id = find_place_id(api_key, name, address)
    if not place_id:
        logger.warning(f"GBP scan: could not find place_id for '{name}' — skipping")
        return

    logger.info(f"GBP scan: found place_id={place_id} for '{name}'")
    reviews = get_reviews(api_key, place_id)
    for rv in reviews:
        rv_dt = rv["review_date"]
        if rv_dt < start_dt or rv_dt >= end_dt:
            continue
        rv["location_display"] = name
        yield rv
