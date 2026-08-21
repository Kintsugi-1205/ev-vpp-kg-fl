"""P1-4 轻量特征提取器：显式关键词 + 反馈事件 → [0,1] 敏感度。

设计要点（KISS）:
- 不照搬多 indicator 大类，仅一个确定性融合：关键词命中把对应维度提到 0.8，
  未命中保持中性 0.5；可选反馈信号在该基线上叠加 ``+0.2*signal`` 并裁剪到 [0,1]。
- 纯函数风格、零副作用、确定性输出；同输入同输出。
- recsys 自包含，仅依赖标准库，绝不 import credit/ 或 trust/。

返回三维敏感度 ``{"carbon", "cost", "time"}``，均 ∈ [0,1]。
"""

from __future__ import annotations

from typing import Dict, List, Optional

# 三个敏感度维度
_DIMENSIONS = ("carbon", "cost", "time")

# 中性基线 / 关键词命中后的提升值
_NEUTRAL = 0.5
_HIT = 0.8

# 单个反馈信号对基线的叠加权重
_FEEDBACK_WEIGHT = 0.2

# 中文关键词 → 维度（子串匹配）
_KEYWORD_MAP: Dict[str, List[str]] = {
    "cost": ["便宜", "省钱", "价格", "划算", "低价"],
    "carbon": ["绿电", "低碳", "环保", "碳", "清洁"],
    "time": ["快", "急", "赶时间", "尽快", "快充"],
}


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    """把数值裁剪到 [low, high]。"""
    return max(low, min(high, value))


class SensitivityExtractor:
    """轻量敏感度提取器：把显式关键词与反馈信号融合为三维敏感度。"""

    def extract(
        self,
        keywords: Optional[List[str]] = None,
        feedback_signals: Optional[Dict[str, float]] = None,
    ) -> Dict[str, float]:
        """提取三维敏感度 ``{"carbon", "cost", "time"}``，均 ∈ [0,1]。

        参数:
            keywords: 显式关键词（中文）；任一关键词命中某维度的同义词集合
                （子串匹配）即把该维度基线提到 0.8，否则保持中性 0.5。
            feedback_signals: 可选反馈信号，键为维度名、值 ∈ [-1,1]；在关键词
                基线上叠加 ``+0.2*signal`` 后裁剪到 [0,1]。

        返回:
            三维敏感度字典，所有值落在 [0,1]。
        """
        scores = self._baseline_from_keywords(keywords)
        scores = self._apply_feedback(scores, feedback_signals)
        return scores

    def _baseline_from_keywords(
        self, keywords: Optional[List[str]]
    ) -> Dict[str, float]:
        """关键词命中 → 0.8，未命中 → 中性 0.5。"""
        scores = {dim: _NEUTRAL for dim in _DIMENSIONS}
        if not keywords:
            return scores
        for dim, synonyms in _KEYWORD_MAP.items():
            if any(syn in kw for kw in keywords for syn in synonyms):
                scores[dim] = _HIT
        return scores

    def _apply_feedback(
        self,
        scores: Dict[str, float],
        feedback_signals: Optional[Dict[str, float]],
    ) -> Dict[str, float]:
        """在基线上叠加 ``+0.2*signal`` 并裁剪到 [0,1]（返回新字典）。"""
        if not feedback_signals:
            return scores
        adjusted = dict(scores)
        for dim, signal in feedback_signals.items():
            if dim in adjusted:
                adjusted[dim] = _clip(adjusted[dim] + _FEEDBACK_WEIGHT * signal)
        return adjusted


def extract_sensitivities(
    keywords: Optional[List[str]] = None,
    feedback_signals: Optional[Dict[str, float]] = None,
) -> Dict[str, float]:
    """模块级便捷函数：等价于 ``SensitivityExtractor().extract(...)``。"""
    return SensitivityExtractor().extract(
        keywords=keywords, feedback_signals=feedback_signals
    )
