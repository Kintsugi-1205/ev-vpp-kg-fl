"""
数据贡献评分模块。

贡献分用于把“谁贡献了高价值数据”量化出来，再交给智能合约换算为
调度优先权、收益分成和碳核算服务额度。
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class ContributionInput:
    """单个 VPP 的贡献评分输入。"""

    vpp_id: str
    record_count: int
    data_quality_score: float
    extreme_scene_count: int = 0
    validation_improvement: float = 0.0
    capacity_kw: float = 0.0


@dataclass
class ContributionResult:
    """贡献评分结果。"""

    vpp_id: str
    score: float
    data_volume_score: float
    quality_score: float
    extreme_scene_score: float
    model_gain_score: float
    capacity_score: float


class ContributionScorer:
    """将数据规模、质量、极端场景覆盖、模型收益和可调容量合成为贡献分。"""

    def __init__(
        self,
        volume_weight: float = 0.25,
        quality_weight: float = 0.30,
        extreme_weight: float = 0.15,
        model_gain_weight: float = 0.20,
        capacity_weight: float = 0.10,
    ):
        self.volume_weight = volume_weight
        self.quality_weight = quality_weight
        self.extreme_weight = extreme_weight
        self.model_gain_weight = model_gain_weight
        self.capacity_weight = capacity_weight

    @staticmethod
    def _bounded(value: float) -> float:
        return max(0.0, min(1.0, float(value)))

    def score(self, item: ContributionInput) -> ContributionResult:
        # 数据量采用对数归一化，避免大站点仅靠数据量垄断收益。
        data_volume_score = self._bounded(math.log1p(max(item.record_count, 0)) / math.log1p(100000))
        quality_score = self._bounded(item.data_quality_score)
        extreme_scene_score = self._bounded(math.log1p(max(item.extreme_scene_count, 0)) / math.log1p(5000))
        model_gain_score = self._bounded(item.validation_improvement)
        capacity_score = self._bounded(item.capacity_kw / 1000.0)

        total = (
            self.volume_weight * data_volume_score
            + self.quality_weight * quality_score
            + self.extreme_weight * extreme_scene_score
            + self.model_gain_weight * model_gain_score
            + self.capacity_weight * capacity_score
        )

        return ContributionResult(
            vpp_id=item.vpp_id,
            score=round(self._bounded(total), 4),
            data_volume_score=round(data_volume_score, 4),
            quality_score=round(quality_score, 4),
            extreme_scene_score=round(extreme_scene_score, 4),
            model_gain_score=round(model_gain_score, 4),
            capacity_score=round(capacity_score, 4),
        )
