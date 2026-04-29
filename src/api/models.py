from __future__ import annotations

from typing import Optional
from pydantic import BaseModel


class RunRequest(BaseModel):
    month: str
    dry_run: bool = True
    confirm_token: str = ""


class ReviewUpdateRequest(BaseModel):
    reviewer_name: Optional[str] = None
    star_rating: Optional[int] = None
    review_text: Optional[str] = None
    platform: Optional[str] = None
    payout: Optional[float] = None
    note: Optional[str] = None


class StaffCreateRequest(BaseModel):
    name: str
    facility: str
    phone: Optional[str] = None
    sheet_url: Optional[str] = None
    email: Optional[str] = None


class StaffUpdateRequest(BaseModel):
    phone: Optional[str] = None
    sheet_id: Optional[str] = None
    sheet_url: Optional[str] = None
    facility: Optional[str] = None
    status: Optional[str] = None
    email: Optional[str] = None


class ConfirmBestReviewRequest(BaseModel):
    month: str
    staff_id: str
    reviewer_name: str


class OverrideBestReviewRequest(BaseModel):
    month: str
    staff_id: str
    reviewer_name: str
    reason: str = ""


class AssignNumberRequest(BaseModel):
    phone: str
    staff_name: str


class CommitRequest(BaseModel):
    confirm_token: str = ""
