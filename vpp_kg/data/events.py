"""Versioned event store used by KG dynamic replay and audits."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import Iterable

from ..config import assert_internal_path
from ..contracts import CanonicalEvent


class TemporalEventStore:
    def __init__(self, path: str | Path | None = None):
        self.path = assert_internal_path(Path(path)) if path else None
        self.events: list[CanonicalEvent] = []
        self.version = 0

    def append(self, events: Iterable[CanonicalEvent]) -> str:
        self.events.extend(events)
        self.events.sort(key=lambda event: (event.event_time, event.event_id))
        self.version += 1
        digest = hashlib.sha256(
            json.dumps([asdict(event) for event in self.events], sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"version": self.version, "hash": digest, "events": [asdict(event) for event in self.events]}, ensure_ascii=False, indent=2), encoding="utf-8")
        return digest

    def replay(self, until: str | None = None) -> list[CanonicalEvent]:
        if until is None:
            return list(self.events)
        return [event for event in self.events if event.event_time <= until]
