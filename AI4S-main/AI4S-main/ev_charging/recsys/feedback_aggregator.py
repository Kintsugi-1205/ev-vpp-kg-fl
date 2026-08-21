"""P2-3 反馈归一化 + 三维聚合。

把异构的充电反馈映射为统一信号，并聚合到 optimizer 的三维偏好空间
(carbon / cost / time)，供后续偏好更新使用。

设计要点（KISS）:
- ``FeedbackNormalizer.normalize`` 把单条反馈映射到 [-1, 1]：负=不满意/偏好降低，
  正=满意/偏好提升，0=中性/未知。
- ``FeedbackAggregator.aggregate`` 把一组反馈按其涉及维度累加后取均值，
  输出 ``{"carbon", "cost", "time"}`` 三维（各∈[-1, 1]）。
- 维度归属优先取 ``metadata["aspects"]``；缺省时按 ``feedback_category`` 推断；
  仍无则默认落 ``time``。
- recsys 自包含：仅依赖 ``recsys.feedback``。
"""

from __future__ import annotations

from typing import Dict, List

from ev_charging.recsys.feedback import ChargingFeedback, FeedbackCategory, FeedbackType

# 三维偏好空间（与 optimizer 对齐）
_DIMENSIONS = ("carbon", "cost", "time")
_DEFAULT_DIMENSION = "time"

# 行为类反馈的固定信号值（[-1, 1]）
_BEHAVIOR_SIGNALS: Dict[FeedbackType, float] = {
    FeedbackType.CANCELLATION: -0.5,
    FeedbackType.NO_SHOW: -0.3,
    FeedbackType.EARLY_COMPLETION: 0.3,
}

# 满意度评分线性映射的锚点：rating 3 为中性，跨度 ±2 星映射到 ±1
_RATING_NEUTRAL = 3.0
_RATING_SPAN = 2.0

# 无 aspects 时，按 category 推断维度
_CATEGORY_DIMENSIONS: Dict[FeedbackCategory, List[str]] = {
    FeedbackCategory.PREFERENCE: ["carbon"],
    FeedbackCategory.PERFORMANCE: ["cost", "time"],
}


def _clip(value: float) -> float:
    """把信号夹到 [-1, 1]。"""
    return max(-1.0, min(1.0, value))


class FeedbackNormalizer:
    """将单条反馈归一化为 [-1, 1] 的标量信号。"""

    def normalize(self, feedback: ChargingFeedback) -> float:
        """把反馈映射到 [-1, 1]：正=满意/偏好提升，负=不满意，0=中性/未知。

        - SATISFACTION_RATING：线性 (rating-3)/2（5→+1, 3→0, 1→-1）。
        - CANCELLATION→-0.5；NO_SHOW→-0.3；EARLY_COMPLETION→+0.3。
        - 其它/未知 → 0。
        """
        ftype = feedback.feedback_type

        if ftype == FeedbackType.SATISFACTION_RATING:
            rating = getattr(feedback, "rating", None)
            if rating is None:
                return 0.0
            return _clip((float(rating) - _RATING_NEUTRAL) / _RATING_SPAN)

        return _BEHAVIOR_SIGNALS.get(ftype, 0.0)


class FeedbackAggregator:
    """把一组反馈聚合到 carbon / cost / time 三维（各取均值，∈[-1, 1]）。"""

    def __init__(self, normalizer: FeedbackNormalizer | None = None) -> None:
        """可注入自定义归一化器；缺省用 ``FeedbackNormalizer``。"""
        self._normalizer = normalizer or FeedbackNormalizer()

    def aggregate(
        self, feedbacks: List[ChargingFeedback], min_samples: int = 1
    ) -> Dict[str, float]:
        """聚合为三维信号字典。

        - 样本数 < ``min_samples`` → 返回全 0（中性，证据不足）。
        - 每条反馈：归一化得信号，按其涉及维度累加；最后各维取均值。
        - 维度归属：优先 ``metadata["aspects"]`` → 按 category 推断 → 默认 time。
        """
        result = {dim: 0.0 for dim in _DIMENSIONS}
        if len(feedbacks) < min_samples:
            return result

        sums = {dim: 0.0 for dim in _DIMENSIONS}
        counts = {dim: 0 for dim in _DIMENSIONS}

        for feedback in feedbacks:
            signal = self._normalizer.normalize(feedback)
            for dim in self._resolve_dimensions(feedback):
                sums[dim] += signal
                counts[dim] += 1

        for dim in _DIMENSIONS:
            if counts[dim] > 0:
                result[dim] = _clip(sums[dim] / counts[dim])
        return result

    @staticmethod
    def _resolve_dimensions(feedback: ChargingFeedback) -> List[str]:
        """确定反馈涉及的维度：aspects → category 推断 → 默认 time。"""
        aspects = feedback.metadata.get("aspects") if feedback.metadata else None
        if aspects:
            valid = [dim for dim in aspects if dim in _DIMENSIONS]
            if valid:
                return valid

        inferred = _CATEGORY_DIMENSIONS.get(feedback.feedback_category)
        if inferred:
            return list(inferred)

        return [_DEFAULT_DIMENSION]
