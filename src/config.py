from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)


def _require(key: str) -> str:
    val = os.getenv(key)
    if not val:
        raise EnvironmentError(f"Required env var not set: {key}")
    return val


def _optional(key: str, default: str = "") -> str:
    return os.getenv(key, default)


@dataclass(frozen=True)
class Config:
    anthropic_api_key: str
    anthropic_model_primary: str
    anthropic_model_fallback: str

    google_voice_email: str
    google_credentials_path: Path

    jake_email: str
    operator_email: str
    best_review_email: str
    best_review_model: str

    master_sheet_id: str
    sandbox_sheet_id: str
    template_sheet_id: str
    audit_log_sheet_id: str

    google_maps_api_key: str

    log_level: str
    dry_run: bool

    max_attachments_per_message: int
    vision_confidence_threshold: str
    temp_attachment_dir: Path

    project_root: Path = field(default_factory=lambda: Path(__file__).parent.parent)

    @property
    def staff_registry_path(self) -> Path:
        return self.project_root / "config" / "staff_registry.json"

    @property
    def facility_codes_path(self) -> Path:
        return self.project_root / "config" / "facility_codes.json"

    @property
    def spam_patterns_path(self) -> Path:
        return self.project_root / "config" / "spam_patterns.json"

    @property
    def prompts_dir(self) -> Path:
        return self.project_root / "config" / "prompts"

    def load_prompt(self, name: str) -> str:
        return (self.prompts_dir / f"{name}.txt").read_text()


def load_config() -> Config:
    temp_dir = Path(_optional("TEMP_ATTACHMENT_DIR", "/tmp/dbh_attachments"))
    temp_dir.mkdir(parents=True, exist_ok=True)

    return Config(
        anthropic_api_key=_require("ANTHROPIC_API_KEY"),
        anthropic_model_primary=_optional("ANTHROPIC_MODEL_PRIMARY", "claude-sonnet-4-6"),
        anthropic_model_fallback=_optional("ANTHROPIC_MODEL_FALLBACK", "claude-haiku-4-5-20251001"),
        google_voice_email=_optional("GOOGLE_VOICE_EMAIL", "integrations@districtbehavioralhealth.com"),
        google_credentials_path=Path(_require("GOOGLE_CREDENTIALS_PATH")),
        jake_email=_optional("JAKE_EMAIL"),
        operator_email=_optional("OPERATOR_EMAIL"),
        best_review_email=_optional("BEST_REVIEW_EMAIL"),
        best_review_model=_optional("BEST_REVIEW_MODEL", "claude-sonnet-4-6"),
        master_sheet_id=_require("MASTER_SHEET_ID"),
        sandbox_sheet_id=_optional("SANDBOX_SHEET_ID", ""),
        template_sheet_id=_optional("TEMPLATE_SHEET_ID"),
        audit_log_sheet_id=_optional("AUDIT_LOG_SHEET_ID"),
        google_maps_api_key=_optional("GOOGLE_MAPS_API_KEY", ""),
        log_level=_optional("LOG_LEVEL", "INFO"),
        dry_run=_optional("DRY_RUN", "true").lower() == "true",
        max_attachments_per_message=int(_optional("MAX_ATTACHMENTS_PER_MESSAGE", "10")),
        vision_confidence_threshold=_optional("VISION_CONFIDENCE_THRESHOLD", "medium"),
        temp_attachment_dir=temp_dir,
    )
