from __future__ import annotations

import json
from pathlib import Path

from rapidfuzz import fuzz, process
from loguru import logger

from src.models import StaffMember

FUZZY_THRESHOLD = 85


class StaffRegistry:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._staff: list[StaffMember] = []
        self._phone_index: dict[str, StaffMember] = {}
        self._load()

    def _load(self) -> None:
        with open(self._path) as f:
            raw = json.load(f)
        self._staff = [StaffMember(**item) for item in raw]
        self._rebuild_index()

    def _rebuild_index(self) -> None:
        self._phone_index = {}
        for member in self._staff:
            for phone in member.phone_numbers:
                normalized = _normalize_phone(phone)
                self._phone_index[normalized] = member

    def find_by_phone(self, phone: str) -> StaffMember | None:
        return self._phone_index.get(_normalize_phone(phone))

    def find_by_name(self, name: str) -> StaffMember | None:
        names = [s.name for s in self._staff]
        result = process.extractOne(name, names, scorer=fuzz.token_sort_ratio)
        if result and result[1] >= FUZZY_THRESHOLD:
            matched_name = result[0]
            return next(s for s in self._staff if s.name == matched_name)
        names_master = [s.display_name_master for s in self._staff]
        result = process.extractOne(name, names_master, scorer=fuzz.token_sort_ratio)
        if result and result[1] >= FUZZY_THRESHOLD:
            matched = result[0]
            return next(s for s in self._staff if s.display_name_master == matched)
        return None

    def is_known_phone(self, phone: str) -> bool:
        return _normalize_phone(phone) in self._phone_index

    def add(self, member: StaffMember) -> None:
        self._staff.append(member)
        self._rebuild_index()

    def update_phone(self, name: str, phone: str) -> bool:
        for member in self._staff:
            if member.name == name:
                if _normalize_phone(phone) not in [_normalize_phone(p) for p in member.phone_numbers]:
                    member.phone_numbers.append(phone)
                self._rebuild_index()
                return True
        return False

    def all_active(self) -> list[StaffMember]:
        return [s for s in self._staff if s.status == "active"]

    def save(self) -> None:
        data = [json.loads(s.model_dump_json()) for s in self._staff]
        with open(self._path, "w") as f:
            json.dump(data, f, indent=2, default=str)
        logger.info(f"Staff registry saved ({len(self._staff)} members)")

    def __len__(self) -> int:
        return len(self._staff)


def _normalize_phone(phone: str) -> str:
    digits = "".join(c for c in phone if c.isdigit())
    if len(digits) == 11 and digits.startswith("1"):
        return digits[1:]
    return digits
