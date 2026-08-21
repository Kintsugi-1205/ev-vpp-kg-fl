"""UserProfileManager —— EMA 学习引擎（P1-3）。

个性化"越用越懂"的内核：把每次交互/反馈以增量方式融进权威画像 BaseProfile，
使敏感度随时间收敛到用户真实偏好，并据此派生 optimizer 权重。

设计要点（KISS + 并发安全）：
- 所有写路径（incremental_update / apply_feedback）均经 ProfileStore.atomic_update
  完成 read-modify-write —— 锁+事务内原子执行，消除并发 lost-update。
- transform 在持久化的 dict 层面操作（BaseProfile.to_dict 形态），
  入口/出口各做一次 BaseProfile.from_dict/to_dict，复用其敏感度裁剪与权重归一。
- 自包含：仅依赖 recsys.* 与标准库，绝不 import credit/ 或 trust/。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Dict, Optional

from ev_charging.recsys.profile import BaseProfile
from ev_charging.recsys.protocols import ProfileStore

# 反馈步长：每次 apply_feedback 对命中维度的固定增减量
_FEEDBACK_STEP = 0.05
# 每次更新对 data_confidence 的提升量（封顶 1.0）
_CONFIDENCE_GAIN = 0.05
# 冷启动初始置信度
_COLD_START_CONFIDENCE = 0.3

# observed/signals 的维度键 → dynamic_features 中的敏感度键
_DIM_TO_SENS = {
    "carbon": "carbon_sensitivity",
    "cost": "cost_sensitivity",
    "time": "time_sensitivity",
    "convenience": "convenience_sensitivity",
}


def _utc_now_iso() -> str:
    """当前 UTC 时间的 ISO 字符串（last_updated 用）。"""
    return datetime.now(timezone.utc).isoformat()


class UserProfileManager:
    """权威画像的增量学习管理器（EMA + 显式反馈）。"""

    def __init__(
        self,
        store: ProfileStore,
        segmenter: Optional[Callable[[BaseProfile], str]] = None,
        alpha: float = 0.1,
    ) -> None:
        """
        Args:
            store: 画像持久化后端（ProfileStore Protocol）。
            segmenter: 可选分群器，收 BaseProfile 返回 segment 字符串；提供时每次更新后重算。
            alpha: EMA 平滑系数 ∈(0,1]，越大越偏向最新观测。
        """
        self._store = store
        self._segmenter = segmenter
        self._alpha = alpha

    # -- 读取 / 冷启动 ----------------------------------------------------
    def get_or_create(self, user_id: str) -> BaseProfile:
        """命中 store 则重建；否则创建冷启动默认画像并落库后返回。"""
        data = self._store.load(user_id)
        if data is not None:
            return BaseProfile.from_dict(data)

        profile = BaseProfile(user_id=user_id)
        profile.metadata["is_cold_start"] = True
        profile.metadata["data_confidence"] = _COLD_START_CONFIDENCE
        self._store.save(user_id, profile.to_dict())
        return profile

    # -- 增量学习（EMA） --------------------------------------------------
    def incremental_update(self, user_id: str, observed: Dict[str, float]) -> BaseProfile:
        """对 observed 各维度做 EMA：new = α*obs + (1-α)*old。

        Args:
            observed: 形如 {"carbon": 1.0, "cost": 0.0}，值 ∈[0,1]，键 ∈ _DIM_TO_SENS。
        """

        def transform(current: dict) -> dict:
            profile = self._rehydrate(user_id, current)
            sens = profile.dynamic_features
            for dim, obs in observed.items():
                key = _DIM_TO_SENS.get(dim)
                if key is None:
                    continue
                old = sens.get(key, 0.5)
                sens[key] = self._alpha * float(obs) + (1.0 - self._alpha) * old
            return self._finalize(profile)

        new_data = self._store.atomic_update(user_id, transform)
        return BaseProfile.from_dict(new_data)

    # -- 显式反馈 ---------------------------------------------------------
    def apply_feedback(self, user_id: str, signals: Dict[str, float]) -> BaseProfile:
        """对每个非零信号维度按固定步长增减敏感度，越界裁剪到 [0,1]。

        Args:
            signals: 形如 {"carbon": 1.0, "cost": -1.0}，值 ∈[-1,1]；0 表示该维不动。
        """

        def transform(current: dict) -> dict:
            profile = self._rehydrate(user_id, current)
            sens = profile.dynamic_features
            for dim, signal in signals.items():
                key = _DIM_TO_SENS.get(dim)
                if key is None or signal == 0:
                    continue
                delta = _FEEDBACK_STEP if signal > 0 else -_FEEDBACK_STEP
                # 裁剪交由 BaseProfile.__post_init__（_finalize 触发）统一处理
                sens[key] = sens.get(key, 0.5) + delta
            return self._finalize(profile)

        new_data = self._store.atomic_update(user_id, transform)
        return BaseProfile.from_dict(new_data)

    # -- 内部 -------------------------------------------------------------
    def _rehydrate(self, user_id: str, current: dict) -> BaseProfile:
        """把 atomic_update 传入的当前 dict 重建为 BaseProfile。

        若画像尚未落库（current 为空），seed 一个冷启动默认画像作兜底。
        """
        if current:
            return BaseProfile.from_dict(current)
        profile = BaseProfile(user_id=user_id)
        profile.metadata["is_cold_start"] = True
        profile.metadata["data_confidence"] = _COLD_START_CONFIDENCE
        return profile

    def _finalize(self, profile: BaseProfile) -> dict:
        """更新后的统一收尾：重算权重/计数/置信度/时间戳/分群，返回可持久化 dict。

        经 BaseProfile.from_dict 重建以触发 __post_init__ 的敏感度裁剪与权重归一，
        再叠加派生权重与元数据。
        """
        # 触发 __post_init__：敏感度裁剪 [0,1]、补全默认键
        profile = BaseProfile.from_dict(profile.to_dict())

        meta = profile.metadata
        profile.preference_weights = profile.derive_weights_from_sensitivities()
        meta["interaction_count"] = int(meta.get("interaction_count", 0)) + 1
        meta["data_confidence"] = min(
            1.0, float(meta.get("data_confidence", 0.0)) + _CONFIDENCE_GAIN
        )
        meta["last_updated"] = _utc_now_iso()
        meta["is_cold_start"] = False
        if self._segmenter is not None:
            meta["segment"] = self._segmenter(profile)
        return profile.to_dict()
