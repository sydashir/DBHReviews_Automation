from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter
from pydantic import BaseModel
from typing import Optional

router = APIRouter(prefix="/api", tags=["settings"])

SETTINGS_PATH = Path("config/settings.json")

_DEFAULTS = {
    "payout_25": 25,
    "payout_5": 5,
    "payout_bonus": 100,
    "max_reviews_per_month": 15,
    "best_review_email": os.getenv("BEST_REVIEW_EMAIL", "mirzadev03@gmail.com"),
    "master_sheet_id": os.getenv("MASTER_SHEET_ID", "1Uci-g26Pv9KwGuAIH9XUKHGSjhnupMCslCAoRPoRYjA"),
    "sandbox_sheet_id": "1C_Idpu9_bPuJN4rMk8y6zZ5XJF3vOWVwOqRjT_hMTpA",
    "sandbox_mode": True,
}


def _load() -> dict:
    if SETTINGS_PATH.exists():
        try:
            stored = json.loads(SETTINGS_PATH.read_text())
            return {**_DEFAULTS, **stored}
        except Exception:
            pass
    return dict(_DEFAULTS)


def _save(data: dict) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(data, indent=2))


class SettingsUpdateRequest(BaseModel):
    payout_25: Optional[float] = None
    payout_5: Optional[float] = None
    payout_bonus: Optional[float] = None
    max_reviews_per_month: Optional[int] = None
    best_review_email: Optional[str] = None
    sandbox_mode: Optional[bool] = None


@router.get("/settings")
async def get_settings():
    from dotenv import load_dotenv
    load_dotenv()
    settings = _load()
    # Calculate next run (1st of next month)
    now = datetime.utcnow()
    if now.month == 12:
        next_run = datetime(now.year + 1, 1, 1)
    else:
        next_run = datetime(now.year, now.month + 1, 1)
    settings["next_scheduled_run"] = next_run.strftime("%B 1, %Y")
    return settings


@router.put("/settings")
async def update_settings(body: SettingsUpdateRequest):
    current = _load()
    updates = body.model_dump(exclude_none=True)
    current.update(updates)
    _save(current)
    return {"status": "saved", "settings": current}
