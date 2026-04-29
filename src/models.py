from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


class MessageType(str, Enum):
    IMAGE_REVIEW = "image_review"
    TEXT_REVIEW = "text_review"
    ONBOARDING = "onboarding"
    NOISE = "noise"
    SPAM = "spam"


class Platform(str, Enum):
    GOOGLE = "Google"
    YELP = "Yelp"
    OTHER = "Other"
    UNKNOWN = "Unknown"


class ExtractionConfidence(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ReviewEntry(BaseModel):
    reviewer_name: str
    star_rating: Optional[int] = Field(None, ge=1, le=5)
    review_text: Optional[str] = None
    platform: Platform = Platform.UNKNOWN
    has_text: bool = False
    word_count: int = 0
    quality_score: int = Field(0, ge=0, le=10)
    facility_mentioned: Optional[str] = None

    sub_total_payout: float = 0.0
    is_best_contender: bool = False
    facility_match: bool = True
    over_monthly_cap: bool = False
    needs_manual_review: bool = False

    review_date: datetime
    processed_at: datetime = Field(default_factory=datetime.utcnow)

    extraction_confidence: ExtractionConfidence = ExtractionConfidence.HIGH
    extraction_notes: Optional[str] = None

    source_message_id: str
    source_attachment_id: Optional[str] = None
    staff_id: str
    run_id: str

    sheet_row_written: Optional[int] = None
    note: Optional[str] = None


class StaffMember(BaseModel):
    name: str
    display_name_master: str
    facility: str
    facility_code: str
    phone_numbers: list[str]
    individual_sheet_id: str
    individual_sheet_url: str
    master_sheet_row: int
    status: Literal["active", "inactive"] = "active"
    onboarded_date: Optional[datetime] = None
    review_link: Optional[str] = None
    email: Optional[str] = None


class ProcessedMessage(BaseModel):
    gmail_message_id: str
    sender_phone: str
    received_at: datetime
    message_type: MessageType
    staff_member: Optional[StaffMember] = None
    reviews_extracted: list[ReviewEntry] = []
    raw_text: Optional[str] = None
    attachment_paths: list[str] = []
    error: Optional[str] = None


class AuditLogEntry(BaseModel):
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    run_id: str
    action: str
    staff_name: Optional[str] = None
    detail: dict = {}
    source_message_id: Optional[str] = None
    confidence: Optional[str] = None
    error: Optional[str] = None
    status: Literal["success", "warning", "error"] = "success"


class MonthlyRunReport(BaseModel):
    run_id: str
    month: str
    started_at: datetime
    completed_at: Optional[datetime] = None
    total_messages_fetched: int = 0
    total_messages_processed: int = 0
    total_spam_filtered: int = 0
    total_noise_filtered: int = 0
    total_reviews_extracted: int = 0
    total_qualifying_reviews: int = 0
    total_payout_amount: float = 0.0
    new_staff_count: int = 0
    new_staff_names: list[str] = []
    errors: list[dict] = []
    warnings: list[dict] = []
    best_review_candidates: list[ReviewEntry] = []
    best_review_winner: Optional[ReviewEntry] = None
    best_review_result: Optional[dict] = None
    staff_with_reviews: list[str] = []
    all_reviews: list[ReviewEntry] = []
    unmatched_senders: list[dict] = []
