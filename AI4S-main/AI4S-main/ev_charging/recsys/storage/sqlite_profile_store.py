"""单文件 SQLite 用户画像存储（决策 D3：画像用 SQLite；D4：WAL + 写串行）。

画像以 JSON blob 存于 user_profiles 单表（对应文档 JSONB schema 的轻量替代）。
SQLite 画像可视为 JSONL 反馈事件流的物化视图（对齐 trust/ 可重放哲学）。

并发模型（D4）：
- WAL 模式 + busy_timeout + 每操作短连接（用 contextmanager 显式 close，不靠 GC）。
- update() 的 read-modify-write 用进程内 threading.Lock + 单连接事务串行化，
  消除 TOCTOU lost-update。学术 demo 建议单 uvicorn worker；跨进程并发更新
  需额外 DB 级锁（超出本交付范围）。
"""

from __future__ import annotations

import copy
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator, Optional


def _deep_merge(base: dict, patch: dict) -> dict:
    """递归合并 patch 进 base，返回全新 dict（深拷贝，与 base/patch 均无引用共享）。

    嵌套 dict 递归合并，其余键深拷贝覆盖 —— 保证部分更新不丢未触及字段，
    且返回值可安全 mutate 而不污染入参（不可变原则）。
    """
    out = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


_UPSERT_SQL = """
    INSERT INTO user_profiles (user_id, profile_json, updated_at)
    VALUES (?, ?, ?)
    ON CONFLICT(user_id) DO UPDATE SET
        profile_json = excluded.profile_json,
        updated_at   = excluded.updated_at
"""


class SqliteProfileStore:
    """ProfileStore 的单文件 SQLite 实现。"""

    def __init__(self, db_path: str | Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()  # 串行化 read-modify-write（防 TOCTOU）
        self._ensure_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        """每操作短连接：成功 commit / 异常 rollback / 始终 close（不靠 GC）。"""
        conn = sqlite3.connect(self._path, timeout=30.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=30000")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _ensure_schema(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_profiles (
                    user_id      TEXT PRIMARY KEY,
                    profile_json TEXT NOT NULL,
                    updated_at   TEXT NOT NULL
                )
                """
            )

    def save(self, user_id: str, profile: dict) -> None:
        payload = json.dumps(profile, ensure_ascii=False, sort_keys=True)
        with self._lock, self._conn() as conn:
            conn.execute(_UPSERT_SQL, (user_id, payload, _utc_now_iso()))

    def load(self, user_id: str) -> Optional[dict]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT profile_json FROM user_profiles WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def update(self, user_id: str, partial: dict) -> dict:
        """原子部分更新：深合并 partial 进当前画像（防 lost update）。"""
        return self.atomic_update(user_id, lambda current: _deep_merge(current, partial))

    def atomic_update(self, user_id: str, transform: Callable[[dict], dict]) -> dict:
        """锁 + 单连接事务内 read-modify-write：读当前画像→应用 transform→写回。

        用于新值依赖旧值的原子更新（EMA 等），消除 TOCTOU lost-update。
        transform 收到当前画像的深拷贝（缺省 {}），返回新画像。
        """
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT profile_json FROM user_profiles WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            current = json.loads(row[0]) if row else {}
            new_profile = transform(copy.deepcopy(current))
            payload = json.dumps(new_profile, ensure_ascii=False, sort_keys=True)
            conn.execute(_UPSERT_SQL, (user_id, payload, _utc_now_iso()))
        return new_profile

    def exists(self, user_id: str) -> bool:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT 1 FROM user_profiles WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        return row is not None
