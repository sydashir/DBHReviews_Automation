from __future__ import annotations

import json
from pathlib import Path

from src.models import MessageType

_NOISE_PHRASES = {
    "ok", "okay", "thanks", "thank you", "got it",
    "sounds good", "will do", "sure", "great", "noted",
}


class MessageClassifier:
    def __init__(self, spam_patterns_path: Path) -> None:
        with open(spam_patterns_path) as f:
            patterns = json.load(f)
        self._toll_free: set[str] = set(patterns["toll_free_prefixes"])
        self._known_spam: set[str] = set(patterns["known_spam_numbers"])
        self._spam_keywords: list[str] = [kw.lower() for kw in patterns["body_keywords"]]

    def classify(
        self,
        body: str,
        has_attachments: bool,
        sender_phone: str,
        is_known_sender: bool,
    ) -> MessageType:
        normalized_phone = sender_phone.lstrip("+1").replace("-", "").replace(" ", "").replace("(", "").replace(")", "")

        if self._is_spam(normalized_phone, body):
            return MessageType.SPAM

        if self._is_noise(body, has_attachments):
            return MessageType.NOISE

        if not is_known_sender:
            return MessageType.ONBOARDING

        if has_attachments:
            return MessageType.IMAGE_REVIEW

        return MessageType.TEXT_REVIEW

    def _is_spam(self, normalized_phone: str, body: str) -> bool:
        if normalized_phone in self._known_spam:
            return True
        if len(normalized_phone) >= 3 and normalized_phone[:3] in self._toll_free:
            return True
        body_lower = body.lower()
        return any(kw in body_lower for kw in self._spam_keywords)

    def _is_noise(self, body: str, has_attachments: bool) -> bool:
        if has_attachments:
            return False
        stripped = body.strip().lower()
        if stripped in _NOISE_PHRASES:
            return True
        if len(stripped) < 15 and not any(c.isdigit() for c in stripped):
            return True
        return False
