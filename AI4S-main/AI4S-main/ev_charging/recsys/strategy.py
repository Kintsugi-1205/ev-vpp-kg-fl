"""策略端点 + 状态机（P4-4）。

策略（Strategy）是推荐系统的输出物：画像/反馈/上下文 → 策略参数 → optimizer 消费。
本模块负责策略的生命周期管理，不涉及具体优化逻辑（那是 optimizer + adjuster 的职责）。

状态机（四个状态，三条转移边）：
    pending  ──activate──▶  active  ──cancel──▶   cancelled (终态)
                                │
                                └──complete──▶  completed  (终态)

adjust 不修改原策略，而是派生新策略（derived_from=原ID），原策略状态不变。
cancelled / completed 为终态，任何修改操作均抛 ValueError。

持久化：SQLite WAL（与 SqliteProfileStore 同构，决策 D3/D4），
单文件、每操作短连接、进程内 Lock 保护 read-modify-write。

ID 约定：STG-<sha256[:24]>（对齐 recsys/storage/ids.py 的 deterministic_id），
组件为 (user_id, params_json, utc_now)，使同输入确定性复现。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Iterator, Optional

from ev_charging.recsys.storage.ids import deterministic_id


# ---------------------------------------------------------------------------
# 枚举 / 数据类
# ---------------------------------------------------------------------------


class StrategyState(str, Enum):
    """策略生命周期状态。"""

    pending = "pending"
    active = "active"
    cancelled = "cancelled"
    completed = "completed"


_TERMINAL_STATES = frozenset({StrategyState.cancelled, StrategyState.completed})


@dataclass(frozen=True)
class Strategy:
    """不可变策略记录。

    frozen=True 保证创建后不可就地修改，所有状态转移须由 StrategyStore
    写入新行或更新 DB 后重新构造返回（与不可变原则一致）。
    """

    strategy_id: str
    user_id: str
    state: StrategyState
    params: dict
    created_at: str
    updated_at: str
    derived_from: Optional[str] = None

    def to_dict(self) -> dict:
        """序列化用（不含内部字段的公开视图）。"""
        return asdict(self)


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------


def _utc_now_iso() -> str:
    """UTC ISO-8601 时间戳（patchable for tests）。"""
    return datetime.now(timezone.utc).isoformat()


def _make_strategy_id(user_id: str, params: dict, timestamp: str) -> str:
    """由 (user_id, params_json, timestamp) 确定性派生 STG- ID。"""
    params_json = json.dumps(params, ensure_ascii=False, sort_keys=True)
    return deterministic_id("STG", user_id, params_json, timestamp)


# ---------------------------------------------------------------------------
# StrategyStore
# ---------------------------------------------------------------------------


class StrategyStore:
    """SQLite WAL 策略存储。

    并发模型与 SqliteProfileStore 一致（决策 D4）：
    WAL + busy_timeout + 进程内 Lock 保护 read-modify-write。
    """

    def __init__(self, db_path: str | Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._ensure_schema()

    # ------------------------------------------------------------------
    # 连接管理
    # ------------------------------------------------------------------

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        """每操作短连接：成功 commit / 异常 rollback / 始终 close。"""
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
                CREATE TABLE IF NOT EXISTS strategies (
                    strategy_id  TEXT PRIMARY KEY,
                    user_id      TEXT NOT NULL,
                    state        TEXT NOT NULL,
                    params_json  TEXT NOT NULL,
                    derived_from TEXT,
                    created_at   TEXT NOT NULL,
                    updated_at   TEXT NOT NULL
                )
                """
            )

    # ------------------------------------------------------------------
    # 行 → 数据类
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_strategy(row: sqlite3.Row | tuple) -> Strategy:
        """将数据库行解包为 Strategy 数据类。"""
        return Strategy(
            strategy_id=row[0],
            user_id=row[1],
            state=StrategyState(row[2]),
            params=json.loads(row[3]),
            created_at=row[5],
            updated_at=row[6],
            derived_from=row[4],  # derived_from 在第 5 列
        )

    _SELECT_ALL_COLS = (
        "strategy_id, user_id, state, params_json, derived_from, created_at, updated_at"
    )

    # ------------------------------------------------------------------
    # 公共 API
    # ------------------------------------------------------------------

    def create(self, user_id: str, params: dict) -> Strategy:
        """创建新策略（初始状态 pending）。

        ID 由 (user_id, params_json, timestamp) 确定性派生；
        同输入重复调用返回同一 strategy_id（幂等写入，UPSERT 语义）。
        """
        now = _utc_now_iso()
        sid = _make_strategy_id(user_id, params, now)
        params_json = json.dumps(params, ensure_ascii=False, sort_keys=True)

        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO strategies
                    (strategy_id, user_id, state, params_json, derived_from, created_at, updated_at)
                VALUES (?, ?, ?, ?, NULL, ?, ?)
                ON CONFLICT(strategy_id) DO NOTHING
                """,
                (sid, user_id, StrategyState.pending.value, params_json, now, now),
            )

        return Strategy(
            strategy_id=sid,
            user_id=user_id,
            state=StrategyState.pending,
            params=dict(params),
            created_at=now,
            updated_at=now,
            derived_from=None,
        )

    def get(self, strategy_id: str) -> Optional[Strategy]:
        """按 ID 读取策略；不存在返回 None。"""
        with self._conn() as conn:
            row = conn.execute(
                f"SELECT {self._SELECT_ALL_COLS} FROM strategies WHERE strategy_id = ?",
                (strategy_id,),
            ).fetchone()
        return self._row_to_strategy(row) if row else None

    # ------------------------------------------------------------------
    # 状态转移
    # ------------------------------------------------------------------

    def _transition(
        self,
        strategy_id: str,
        allowed_from: frozenset[StrategyState],
        target: StrategyState,
    ) -> Strategy:
        """通用状态转移：校验当前状态 → 更新 DB → 返回新 Strategy。"""
        with self._lock, self._conn() as conn:
            row = conn.execute(
                f"SELECT {self._SELECT_ALL_COLS} FROM strategies WHERE strategy_id = ?",
                (strategy_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"strategy_id={strategy_id!r} not found")

            current = StrategyState(row[2])
            if current not in allowed_from:
                raise ValueError(
                    f"cannot transition from {current.value!r} to {target.value!r}: "
                    f"{'terminal state' if current in _TERMINAL_STATES else 'invalid transition'}"
                )

            now = _utc_now_iso()
            conn.execute(
                "UPDATE strategies SET state = ?, updated_at = ? WHERE strategy_id = ?",
                (target.value, now, strategy_id),
            )

        # 重新构造（不可变数据类）
        return self._row_to_strategy(
            (row[0], row[1], target.value, row[3], row[4], row[5], now)
        )

    def activate(self, strategy_id: str) -> Strategy:
        """pending → active。非 pending 抛 ValueError。"""
        return self._transition(
            strategy_id,
            allowed_from=frozenset({StrategyState.pending}),
            target=StrategyState.active,
        )

    def cancel(self, strategy_id: str) -> Strategy:
        """active → cancelled。cancelled/completed（终态）抛 ValueError。"""
        return self._transition(
            strategy_id,
            allowed_from=frozenset({StrategyState.active}),
            target=StrategyState.cancelled,
        )

    def complete(self, strategy_id: str) -> Strategy:
        """active → completed。cancelled/completed（终态）抛 ValueError。"""
        return self._transition(
            strategy_id,
            allowed_from=frozenset({StrategyState.active}),
            target=StrategyState.completed,
        )

    def adjust(self, strategy_id: str, new_params: dict) -> Strategy:
        """派生新策略（新 ID，derived_from=原ID）。原策略不变。

        终态（cancelled/completed）不允许 adjust，抛 ValueError。
        """
        # 先校验原策略存在且非终态（读操作，不需要锁）
        with self._conn() as conn:
            row = conn.execute(
                f"SELECT {self._SELECT_ALL_COLS} FROM strategies WHERE strategy_id = ?",
                (strategy_id,),
            ).fetchone()

        if row is None:
            raise ValueError(f"strategy_id={strategy_id!r} not found")

        original_state = StrategyState(row[2])
        if original_state in _TERMINAL_STATES:
            raise ValueError(
                f"cannot adjust: strategy {strategy_id!r} is in terminal state "
                f"{original_state.value!r}"
            )

        # 派生新策略（新 ID、新生命周期）
        now = _utc_now_iso()
        new_sid = _make_strategy_id(row[1], new_params, now)
        new_params_json = json.dumps(new_params, ensure_ascii=False, sort_keys=True)

        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO strategies
                    (strategy_id, user_id, state, params_json, derived_from, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(strategy_id) DO NOTHING
                """,
                (
                    new_sid,
                    row[1],  # user_id 继承
                    StrategyState.pending.value,
                    new_params_json,
                    strategy_id,  # derived_from = 原策略 ID
                    now,
                    now,
                ),
            )

        return Strategy(
            strategy_id=new_sid,
            user_id=row[1],
            state=StrategyState.pending,
            params=dict(new_params),
            created_at=now,
            updated_at=now,
            derived_from=strategy_id,
        )
