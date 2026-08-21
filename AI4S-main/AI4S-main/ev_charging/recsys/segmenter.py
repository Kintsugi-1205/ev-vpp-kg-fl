"""P1-5 用户分群：UserSegment 六类枚举 + UserSegmenter 表驱动分群器。

将权威画像 BaseProfile 映射为六类用户分群之一，供下游差异化推荐 / 文案策略使用。
算法纯函数、确定性、表驱动；所有阈值来自 recsys.yaml 的 segmentation 段（决策 D1，
禁 magic number），读不到时回退与配置一致的默认值。

recsys 自包含：仅 import recsys 内部 + 标准库 + pyyaml，绝不依赖 credit/ 或 trust/。
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Optional

import yaml

from ev_charging.recsys.profile import BaseProfile

# 默认配置路径：recsys/config/recsys.yaml（相对本文件定位，避免 cwd 依赖）
_DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "config" / "recsys.yaml"

# 与 recsys.yaml segmentation 段一致的默认阈值（读不到 config 时回退）
_DEFAULT_THRESHOLDS = {
    "dominant_threshold": 0.7,
    "passive_interaction_max": 5,
    "passive_sensitivity_max": 0.4,
    "tech_familiarity_threshold": 0.7,
}

# 偏好权重维度 → 主导型分群（preference_weights 键 → UserSegment）
_DIM_TO_SEGMENT = {
    "carbon": "carbon_conscious",
    "cost": "cost_sensitive",
    "time": "time_urgent",
}


class UserSegment(str, Enum):
    """六类用户分群（str 枚举，.value 可直接 JSON 序列化）。"""

    CARBON_CONSCIOUS = "carbon_conscious"  # 碳敏感主导
    COST_SENSITIVE = "cost_sensitive"      # 费用敏感主导
    TIME_URGENT = "time_urgent"            # 时间紧迫主导
    BALANCED = "balanced"                  # 均衡 / 无主导（兜底）
    TECH_SAVVY = "tech_savvy"              # 技术熟练（优先级最高）
    PASSIVE = "passive"                    # 被动型（低交互 + 各项低敏感）


class UserSegmenter:
    """表驱动用户分群器：BaseProfile → UserSegment.value。"""

    def __init__(self, config_path: Optional[Path] = None) -> None:
        """从 recsys.yaml 的 segmentation 段加载阈值；缺省路径或读不到则用默认值。

        Args:
            config_path: 自定义配置文件路径；None 时用默认 recsys.yaml 路径。
        """
        self._thresholds = self._load_thresholds(config_path or _DEFAULT_CONFIG_PATH)

    @staticmethod
    def _load_thresholds(config_path: Path) -> dict:
        """读取 segmentation 段，缺失键以默认值补全；文件/段不存在则全用默认。"""
        thresholds = dict(_DEFAULT_THRESHOLDS)
        try:
            raw = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return thresholds
        seg = raw.get("segmentation") or {}
        for key in thresholds:
            if key in seg and seg[key] is not None:
                thresholds[key] = seg[key]
        return thresholds

    def segment(self, profile: BaseProfile) -> str:
        """将画像映射为分群（返回 UserSegment.value）。

        算法（按优先级短路）：
        1. tech_familiarity > tech_familiarity_threshold → TECH_SAVVY。
        2. interaction_count < passive_interaction_max 且 carbon/cost/time
           敏感度均 < passive_sensitivity_max → PASSIVE。
        3. 取 preference_weights 最大维度，若其 <dim>_sensitivity >= dominant_threshold
           → 对应主导型（carbon/cost/time）。
        4. 都不满足 → BALANCED 兜底。
        """
        t = self._thresholds
        dyn = profile.dynamic_features

        carbon = dyn.get("carbon_sensitivity", 0.0)
        cost = dyn.get("cost_sensitivity", 0.0)
        time = dyn.get("time_sensitivity", 0.0)

        # 1. 技术熟练优先
        if dyn.get("tech_familiarity", 0.0) > t["tech_familiarity_threshold"]:
            return UserSegment.TECH_SAVVY.value

        # 2. 被动型：低交互 + 三项敏感度均低
        interaction_count = profile.metadata.get("interaction_count", 0) or 0
        sensitivity_max = t["passive_sensitivity_max"]
        if interaction_count < t["passive_interaction_max"] and all(
            s < sensitivity_max for s in (carbon, cost, time)
        ):
            return UserSegment.PASSIVE.value

        # 3. 主导型：最大偏好权重维度且其敏感度 >= 阈值
        sensitivity_by_dim = {"carbon": carbon, "cost": cost, "time": time}
        dominant_dim = max(
            _DIM_TO_SEGMENT, key=lambda dim: profile.preference_weights.get(dim, 0.0)
        )
        if sensitivity_by_dim[dominant_dim] >= t["dominant_threshold"]:
            return _DIM_TO_SEGMENT[dominant_dim]

        # 4. 兜底
        return UserSegment.BALANCED.value
