"""append-only JSONL 反馈事件日志（决策 D3：反馈用 JSONL）。

对齐 trust/credit_registry：按日期命名 ``YYYY-MM-DD.jsonl``，一行一 JSON 对象，
只追加不改写。作为反馈的 source-of-truth，画像 SQLite 可由其重放重建。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _date_of(event: dict) -> str:
    """取事件日期（用于分文件）；优先 issued_at/created_at，校验为合法 YYYY-MM-DD，
    否则回退当下 UTC（避免畸形时间戳产出垃圾命名文件）。"""
    ts = event.get("issued_at") or event.get("created_at")
    if isinstance(ts, str) and _DATE_RE.match(ts[:10]):
        return ts[:10]
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class JsonlFeedbackLog:
    """FeedbackLog 的 append-only JSONL 实现。"""

    def __init__(self, log_dir: str | Path) -> None:
        self._dir = Path(log_dir)
        self._dir.mkdir(parents=True, exist_ok=True)

    def _file_for(self, event: dict) -> Path:
        return self._dir / f"{_date_of(event)}.jsonl"

    def append(self, event: dict) -> None:
        line = json.dumps(event, ensure_ascii=False, sort_keys=True)
        path = self._file_for(event)
        # 单次 "a" 写入（O_APPEND）：小行追加在 POSIX 下原子，避免并发交错。
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def read_all(self) -> list[dict]:
        events: list[dict] = []
        for path in sorted(self._dir.glob("*.jsonl")):
            for raw in path.read_text(encoding="utf-8").splitlines():
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    events.append(json.loads(raw))
                except json.JSONDecodeError:
                    # 损坏行跳过，不崩（容错）
                    continue
        return events

    def read_for_user(self, user_key: str) -> list[dict]:
        return [
            e
            for e in self.read_all()
            if e.get("user_hash") == user_key or e.get("user_id") == user_key
        ]
