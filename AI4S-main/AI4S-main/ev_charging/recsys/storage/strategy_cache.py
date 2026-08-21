"""Append-only local recommendation cache for offline fallback."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


class StrategyCache:
    def __init__(self, cache_path: str | Path):
        self._path = Path(cache_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, record: dict) -> None:
        payload = dict(record)
        payload.setdefault("cached_at", datetime.now(timezone.utc).isoformat())
        with open(self._path, "a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")

    def read_all(self) -> list[dict]:
        if not self._path.exists():
            return []
        rows: list[dict] = []
        for raw in self._path.read_text(encoding="utf-8").splitlines():
            raw = raw.strip()
            if not raw:
                continue
            try:
                rows.append(json.loads(raw))
            except json.JSONDecodeError:
                continue
        return rows

    def latest_for(self, user_key: str | None = None, location: tuple[float, float] | None = None) -> Optional[dict]:
        rows = self.read_all()
        for item in reversed(rows):
            if item.get("user_key") != user_key:
                continue
            if location is not None:
                loc = item.get("location") or {}
                if round(float(loc.get("latitude", 0.0)), 3) != round(float(location[0]), 3):
                    continue
                if round(float(loc.get("longitude", 0.0)), 3) != round(float(location[1]), 3):
                    continue
            return item
        return None
