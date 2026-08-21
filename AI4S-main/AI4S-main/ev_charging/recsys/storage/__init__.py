"""recsys 持久化后端（决策 D3：SQLite 画像 + JSONL 反馈）。

Protocol 定义见 recsys/protocols.py（ProfileStore / FeedbackLog）。
"""

from __future__ import annotations

from ev_charging.recsys.storage.ids import anon_hash, deterministic_id
from ev_charging.recsys.storage.jsonl_feedback_log import JsonlFeedbackLog
from ev_charging.recsys.storage.sqlite_profile_store import SqliteProfileStore
from ev_charging.recsys.storage.strategy_cache import StrategyCache

__all__ = [
    "SqliteProfileStore",
    "JsonlFeedbackLog",
    "StrategyCache",
    "anon_hash",
    "deterministic_id",
]
