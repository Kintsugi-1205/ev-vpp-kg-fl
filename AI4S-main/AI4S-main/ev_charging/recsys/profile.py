"""权威用户画像模型 BaseProfile（P1-2）。

这是 recsys 个性化的**单一权威画像**（numeric, 可持久化）。收敛此前两套不一致的简化结构：
- recsys/agents/memory.py 的 UserPreferences（会话级、字符串档位）降级为"显式信号"输入，
  经 `BaseProfile.from_user_preferences` 投影进权威画像；
- recsys/agents/proactive.py 的 UserProfile 改为 `BaseProfile.to_proactive_profile` 的投影视图。

敏感度统一为 [0,1] 浮点（EMA 学习/分群/optimizer 权重注入的前提）。
ExtendedProfile 的 environmental/social/v2g 字段为占位 schema，不在本任务实现采集学习（决策：RL/V2G future）。
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:  # 避免运行时循环依赖
    from ev_charging.recsys.agents.memory import UserPreferences
    from ev_charging.recsys.agents.proactive import UserProfile

_TIER_TO_FLOAT = {"low": 0.2, "medium": 0.5, "high": 0.8}
_NEUTRAL = 0.5


def migrate_tier(tier: str) -> float:
    """字符串档位 low/medium/high → 数值；未知/空回退中性 0.5。"""
    return _TIER_TO_FLOAT.get((tier or "").strip().lower(), _NEUTRAL)


def _clamp01(value: object) -> float:
    """裁剪到 [0,1]；非数值回退中性。"""
    try:
        x = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return _NEUTRAL
    return max(0.0, min(1.0, x))


def _default_static() -> dict:
    return {
        "vehicle_model": None,
        "battery_capacity": None,
        "max_charging_power": None,
        "home_charging": False,
        "work_charging": False,
    }


def _default_dynamic() -> dict:
    return {
        "carbon_sensitivity": _NEUTRAL,
        "cost_sensitivity": _NEUTRAL,
        "time_sensitivity": _NEUTRAL,
        "convenience_sensitivity": _NEUTRAL,
        "v2g_willingness": 0.0,
        "tech_familiarity": _NEUTRAL,
    }


def _default_behavioral() -> dict:
    return {
        "preferred_stations": [],
        "typical_charge_hours": [],
        "typical_target_soc": None,
        "charging_frequency": None,
        "last_charge_at": None,
        "avg_weekly_kwh": 0.0,
        "avg_weekly_carbon_kg": 0.0,
    }


def _default_weights() -> dict:
    return {"carbon": 1 / 3, "cost": 1 / 3, "time": 1 / 3}


def _default_metadata() -> dict:
    return {
        "segment": None,
        "data_confidence": _NEUTRAL,
        "interaction_count": 0,
        "last_updated": None,
        "is_cold_start": False,
    }


def _normalize_weights(weights: dict) -> dict:
    """归一化为和=1；全零/非正回退均匀。"""
    clean = {k: max(0.0, float(v)) for k, v in weights.items()}
    total = sum(clean.values())
    if total <= 0:
        return _default_weights()
    return {k: v / total for k, v in clean.items()}


@dataclass
class BaseProfile:
    """单一权威用户画像（数值化、可持久化）。"""

    user_id: str
    static_features: dict = field(default_factory=_default_static)
    dynamic_features: dict = field(default_factory=_default_dynamic)
    behavioral_patterns: dict = field(default_factory=_default_behavioral)
    preference_weights: dict = field(default_factory=_default_weights)
    metadata: dict = field(default_factory=_default_metadata)

    def __post_init__(self) -> None:
        # 各子 dict 以默认值补全为完整规范结构（保证 round-trip 与下游一致）
        self.static_features = {**_default_static(), **self.static_features}
        merged_dynamic = {**_default_dynamic(), **self.dynamic_features}
        self.dynamic_features = {k: _clamp01(v) for k, v in merged_dynamic.items()}
        self.behavioral_patterns = {**_default_behavioral(), **self.behavioral_patterns}
        self.metadata = {**_default_metadata(), **self.metadata}
        # 偏好权重归一化
        self.preference_weights = _normalize_weights(self.preference_weights)

    # -- 序列化 -----------------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "user_id": self.user_id,
            "static_features": copy.deepcopy(self.static_features),
            "dynamic_features": copy.deepcopy(self.dynamic_features),
            "behavioral_patterns": copy.deepcopy(self.behavioral_patterns),
            "preference_weights": copy.deepcopy(self.preference_weights),
            "metadata": copy.deepcopy(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "BaseProfile":
        """从 dict 重建（缺失键以默认值补全，保证 round-trip 与健壮性）。"""
        return cls(
            user_id=data["user_id"],
            static_features={**_default_static(), **(data.get("static_features") or {})},
            dynamic_features={**_default_dynamic(), **(data.get("dynamic_features") or {})},
            behavioral_patterns={**_default_behavioral(), **(data.get("behavioral_patterns") or {})},
            preference_weights=data.get("preference_weights") or _default_weights(),
            metadata={**_default_metadata(), **(data.get("metadata") or {})},
        )

    # -- 派生 -------------------------------------------------------------
    def derive_weights_from_sensitivities(self) -> dict:
        """由 carbon/cost/time 敏感度派生归一化 optimizer 权重（P3-1 注入来源）。"""
        s = self.dynamic_features
        return _normalize_weights(
            {
                "carbon": s.get("carbon_sensitivity", _NEUTRAL),
                "cost": s.get("cost_sensitivity", _NEUTRAL),
                "time": s.get("time_sensitivity", _NEUTRAL),
            }
        )

    def get_preference_summary(self) -> str:
        top = max(self.preference_weights.items(), key=lambda kv: kv[1])
        return f"用户最重视: {top[0]} (权重 {top[1]:.2f})"

    # -- 收敛投影 ---------------------------------------------------------
    @classmethod
    def from_user_preferences(cls, user_id: str, prefs: "UserPreferences") -> "BaseProfile":
        """收敛 memory：会话级 UserPreferences（字符串档位）→ 权威数值画像。"""
        dynamic = _default_dynamic()
        dynamic["cost_sensitivity"] = migrate_tier(prefs.cost_sensitivity)
        dynamic["carbon_sensitivity"] = migrate_tier(prefs.green_preference)

        behavioral = _default_behavioral()
        behavioral["preferred_stations"] = list(prefs.preferred_stations)
        behavioral["typical_charge_hours"] = list(prefs.preferred_hours)
        if prefs.typical_soc_at_charge is not None:
            behavioral["typical_target_soc"] = prefs.typical_soc_at_charge

        return cls(user_id=user_id, dynamic_features=dynamic, behavioral_patterns=behavioral)

    def to_proactive_profile(self) -> "UserProfile":
        """收敛 proactive：投影为 ProactiveEngine 所需的 UserProfile 视图。"""
        from ev_charging.recsys.agents.proactive import UserProfile

        b = self.behavioral_patterns
        return UserProfile(
            user_id=self.user_id,
            preferred_stations=list(b.get("preferred_stations") or []),
            typical_charge_hours=list(b.get("typical_charge_hours") or []),
            avg_weekly_kwh=b.get("avg_weekly_kwh", 0.0) or 0.0,
            avg_weekly_carbon_kg=b.get("avg_weekly_carbon_kg", 0.0) or 0.0,
            last_charge_at=b.get("last_charge_at"),
        )
