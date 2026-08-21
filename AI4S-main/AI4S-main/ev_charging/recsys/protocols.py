"""recsys 持久化与依赖注入 Protocol（v7 解耦范式，对齐 recsys/ci_forecast.CIProvider）。

定义存储接口而非实现，使编排层/优化器依赖抽象而非具体后端，
便于测试注入与后端替换。实现见 recsys/storage/。
"""

from __future__ import annotations

from typing import Callable, Optional, Protocol, runtime_checkable


@runtime_checkable
class ProfileStore(Protocol):
    """用户画像持久化接口（默认实现：单文件 SQLite）。"""

    def save(self, user_id: str, profile: dict) -> None:
        """整体写入（upsert）user_id 的画像。"""
        ...

    def load(self, user_id: str) -> Optional[dict]:
        """读取画像；不存在返回 None。"""
        ...

    def update(self, user_id: str, partial: dict) -> dict:
        """部分更新（深合并，不丢未更新字段），返回合并后画像。原子。"""
        ...

    def atomic_update(self, user_id: str, transform: Callable[[dict], dict]) -> dict:
        """在锁+事务内对当前画像应用 transform 并写回，返回新画像。

        用于新值依赖旧值的原子 read-modify-write（如 EMA 增量学习），
        消除并发 lost-update。transform 接收当前画像的副本，返回新画像。
        """
        ...

    def exists(self, user_id: str) -> bool:
        """画像是否存在。"""
        ...


@runtime_checkable
class FeedbackLog(Protocol):
    """反馈事件持久化接口（默认实现：append-only JSONL，对齐 trust/credit_registry）。"""

    def append(self, event: dict) -> None:
        """追加一条反馈事件（不可改写历史）。"""
        ...

    def read_all(self) -> list[dict]:
        """读取全部事件（按时间/文件顺序）；损坏行跳过。"""
        ...

    def read_for_user(self, user_key: str) -> list[dict]:
        """读取某 user（user_hash 或 user_id）的事件。"""
        ...
