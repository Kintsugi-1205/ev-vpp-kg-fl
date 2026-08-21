"""RL 策略适配器 — 在确定性 optimizer 之上的可选增强（Phase 23D, T4-3）。

决策 E4：RL 为增强而非阻塞。策略不可用或置信度不足时，**确定性兜底**：
- 有画像 → 回退 ProfileBasedStrategyAdjuster（与非 RL 路径结果一致，可追溯）；
- 无画像 → 均匀权重。

Policy 接口（duck-typed，便于离线训练产物注入）：
    predict(state) -> {"weights": {carbon,cost,distance,availability,time,satisfaction}, "confidence": float}
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional, Protocol, runtime_checkable

import numpy as np

from ev_charging.recsys.profile import BaseProfile
from ev_charging.recsys.strategy_adjuster import ProfileBasedStrategyAdjuster

_DIMS = ("carbon", "cost", "distance", "availability", "time", "satisfaction")
_UNIFORM = {d: 1.0 / len(_DIMS) for d in _DIMS}


@runtime_checkable
class Policy(Protocol):
    """RL 策略接口（离线训练产物实现）。"""

    def predict(self, state) -> dict:
        """返回 {"weights": {6-dim}, "confidence": float}。"""
        ...


def _normalize(weights: dict) -> dict:
    clean = {d: max(0.0, float(weights.get(d, 0.0))) for d in _DIMS}
    total = sum(clean.values())
    if total <= 0:
        return dict(_UNIFORM)
    return {d: v / total for d, v in clean.items()}


def _load_policy_from_path(policy_path: str) -> Policy:
    data = json.loads(Path(policy_path).read_text(encoding="utf-8"))
    policy_type = data.get("type", "linear_softmax")
    if policy_type == "sac_compat":
        from ev_charging.recsys.rl.sac_compat import SoftActorCriticCompatPolicy

        return SoftActorCriticCompatPolicy(
            actor_W=data["actor_W"],
            actor_b=data.get("actor_b", [0.0] * len(_DIMS)),
            alpha=data.get("alpha", 0.2),
        )
    if policy_type == "linear_softmax":
        from ev_charging.recsys.rl.train_policy import LinearPolicy

        return LinearPolicy(data["W"])
    raise ValueError(f"Unsupported policy type: {policy_type}")


def context_to_state(context: dict) -> np.ndarray:
    """把推荐上下文映射为 6-dim 策略输入状态向量。"""
    soc = float(context.get("soc", 0.5))
    ci_norm = float(context.get("ci", 500.0)) / 1000.0
    tariff_norm = min(float(context.get("tariff", 0.6)) / 2.0, 1.0)
    hours_left = min(float(context.get("hours_left", 12)) / 24.0, 1.0)
    distance_norm = min(float(context.get("distance", 5.0)) / 20.0, 1.0)
    availability = float(context.get("availability", 0.5))
    return np.array([
        soc, ci_norm, tariff_norm, hours_left,
        distance_norm, 1.0 - availability,
    ], dtype=np.float64)


class RLStrategy:
    """RL 权重推荐（6-dim），带确定性兜底。"""

    def __init__(
        self,
        policy: Optional[Policy] = None,
        policy_path: Optional[str] = None,
        confidence_threshold: float = 0.5,
        adjuster: Optional[ProfileBasedStrategyAdjuster] = None,
    ):
        if policy is None and policy_path is not None:
            try:
                policy = _load_policy_from_path(policy_path)
            except Exception:
                policy = None
        self._policy = policy
        self._threshold = confidence_threshold
        self._adjuster = adjuster or ProfileBasedStrategyAdjuster()

    def recommend_weights(
        self,
        context: dict,
        profile: Optional[BaseProfile] = None,
    ) -> dict:
        """推荐 6-dim {carbon, cost, distance, availability, time, satisfaction}（归一）。"""
        if self._policy is not None:
            state = context_to_state(context or {})
            out = self._policy.predict(state)
            if out and out.get("confidence", 0.0) >= self._threshold:
                return _normalize(out.get("weights", {}))
        return self._fallback(profile)

    def _fallback(self, profile: Optional[BaseProfile]) -> dict:
        if profile is not None:
            params = self._adjuster.adjust_optimizer_params(profile)
            return _normalize({
                "carbon": params.get("carbon_weight", 1 / 6),
                "cost": params.get("cost_weight", 1 / 6),
                "distance": 1.0 / 6,
                "availability": 1.0 / 6,
                "time": params.get("time_weight", 1 / 6),
                "satisfaction": 1.0 / 6,
            })
        return dict(_UNIFORM)
