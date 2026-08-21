"""P2-3 测试：反馈归一化 + 三维聚合（严格 TDD）。

覆盖 DoD：
1. SATISFACTION_RATING 归一化：5→+1, 1→-1, 3→0（线性）。
2. CANCELLATION→-0.5；NO_SHOW→-0.3；EARLY_COMPLETION→+0.3；未知→0。
3. aggregate 按维度求均值正确；min_samples 不足返回全 0。
4. aspects 显式指定维度时聚合到该维；未指定按 category 推断。
5. 输出三维（carbon/cost/time）均∈[-1,1]。
"""

from __future__ import annotations

from ev_charging.recsys.feedback import (
    ChargingFeedback,
    FeedbackCategory,
    FeedbackType,
    SatisfactionFeedback,
)
from ev_charging.recsys.feedback_aggregator import FeedbackAggregator, FeedbackNormalizer


def _make(
    feedback_type: FeedbackType,
    *,
    category: FeedbackCategory = FeedbackCategory.UX,
    aspects=None,
    rating: float | None = None,
) -> ChargingFeedback:
    """构造一条反馈（aspects 写入 metadata）。"""
    metadata = {}
    if aspects is not None:
        metadata["aspects"] = aspects
    if rating is not None:
        return SatisfactionFeedback(
            feedback_id="t",
            user_hash="u",
            feedback_type=FeedbackType.SATISFACTION_RATING,
            feedback_category=category,
            rating=rating,
            metadata=metadata,
        )
    return ChargingFeedback(
        feedback_id="t",
        user_hash="u",
        feedback_type=feedback_type,
        feedback_category=category,
        metadata=metadata,
    )


# ── DoD 1：满意度归一化 ──────────────────────────────────────────────


def test_rating_5_maps_to_plus_one():
    """rating 5 → +1。"""
    norm = FeedbackNormalizer()
    assert norm.normalize(_make(FeedbackType.SATISFACTION_RATING, rating=5)) == 1.0


def test_rating_1_maps_to_minus_one():
    """rating 1 → -1。"""
    norm = FeedbackNormalizer()
    assert norm.normalize(_make(FeedbackType.SATISFACTION_RATING, rating=1)) == -1.0


def test_rating_3_maps_to_zero():
    """rating 3 → 0。"""
    norm = FeedbackNormalizer()
    assert norm.normalize(_make(FeedbackType.SATISFACTION_RATING, rating=3)) == 0.0


def test_rating_4_is_linear_half():
    """rating 4 → +0.5（线性 (4-3)/2）。"""
    norm = FeedbackNormalizer()
    assert norm.normalize(_make(FeedbackType.SATISFACTION_RATING, rating=4)) == 0.5


# ── DoD 2：行为反馈归一化 ────────────────────────────────────────────


def test_cancellation_maps_to_minus_half():
    """CANCELLATION → -0.5。"""
    norm = FeedbackNormalizer()
    assert norm.normalize(_make(FeedbackType.CANCELLATION)) == -0.5


def test_no_show_maps_to_minus_three_tenths():
    """NO_SHOW → -0.3。"""
    norm = FeedbackNormalizer()
    assert norm.normalize(_make(FeedbackType.NO_SHOW)) == -0.3


def test_early_completion_maps_to_plus_three_tenths():
    """EARLY_COMPLETION → +0.3。"""
    norm = FeedbackNormalizer()
    assert norm.normalize(_make(FeedbackType.EARLY_COMPLETION)) == 0.3


def test_unknown_type_maps_to_zero():
    """其它/未知类型 → 0。"""
    norm = FeedbackNormalizer()
    assert norm.normalize(_make(FeedbackType.SUGGESTION)) == 0.0


def test_rating_type_without_rating_attr_maps_to_zero():
    """类型标为 SATISFACTION_RATING 但无 rating 字段（基类）→ 0（防御）。"""
    norm = FeedbackNormalizer()
    base = ChargingFeedback(
        feedback_id="t",
        user_hash="u",
        feedback_type=FeedbackType.SATISFACTION_RATING,
    )
    assert norm.normalize(base) == 0.0


# ── DoD 3：聚合求均值 + min_samples ─────────────────────────────────


def test_aggregate_returns_three_dims():
    """聚合返回 carbon/cost/time 三维。"""
    agg = FeedbackAggregator()
    result = agg.aggregate([_make(FeedbackType.SATISFACTION_RATING, rating=5)])
    assert set(result.keys()) == {"carbon", "cost", "time"}


def test_aggregate_below_min_samples_returns_all_zero():
    """样本数 < min_samples → 全 0。"""
    agg = FeedbackAggregator()
    result = agg.aggregate(
        [_make(FeedbackType.SATISFACTION_RATING, rating=5)], min_samples=3
    )
    assert result == {"carbon": 0.0, "cost": 0.0, "time": 0.0}


def test_aggregate_empty_returns_all_zero():
    """空反馈列表 → 全 0。"""
    agg = FeedbackAggregator()
    assert agg.aggregate([]) == {"carbon": 0.0, "cost": 0.0, "time": 0.0}


def test_aggregate_means_over_same_dim():
    """同一维度多条反馈取均值：rating5(+1) 与 rating1(-1) 均落 time → 均值 0。"""
    agg = FeedbackAggregator()
    feedbacks = [
        _make(FeedbackType.SATISFACTION_RATING, rating=5, aspects=["time"]),
        _make(FeedbackType.SATISFACTION_RATING, rating=1, aspects=["time"]),
    ]
    result = agg.aggregate(feedbacks)
    assert result["time"] == 0.0
    assert result["carbon"] == 0.0
    assert result["cost"] == 0.0


# ── DoD 4：aspects 显式 vs category 推断 ────────────────────────────


def test_explicit_aspects_route_to_named_dims():
    """aspects 显式指定 → 信号聚合到该维。"""
    agg = FeedbackAggregator()
    result = agg.aggregate(
        [_make(FeedbackType.SATISFACTION_RATING, rating=5, aspects=["carbon"])]
    )
    assert result["carbon"] == 1.0
    assert result["cost"] == 0.0
    assert result["time"] == 0.0


def test_preference_category_infers_carbon():
    """无 aspects 时 PREFERENCE → carbon。"""
    agg = FeedbackAggregator()
    result = agg.aggregate(
        [
            _make(
                FeedbackType.SATISFACTION_RATING,
                rating=5,
                category=FeedbackCategory.PREFERENCE,
            )
        ]
    )
    assert result["carbon"] == 1.0
    assert result["cost"] == 0.0
    assert result["time"] == 0.0


def test_performance_category_infers_cost_and_time():
    """无 aspects 时 PERFORMANCE → [cost, time]。"""
    agg = FeedbackAggregator()
    result = agg.aggregate(
        [
            _make(
                FeedbackType.SATISFACTION_RATING,
                rating=5,
                category=FeedbackCategory.PERFORMANCE,
            )
        ]
    )
    assert result["cost"] == 1.0
    assert result["time"] == 1.0
    assert result["carbon"] == 0.0


def test_default_dim_is_time_when_no_aspects_and_other_category():
    """无 aspects 且 category 无映射（如 UX）→ 默认 time。"""
    agg = FeedbackAggregator()
    result = agg.aggregate(
        [
            _make(
                FeedbackType.SATISFACTION_RATING,
                rating=5,
                category=FeedbackCategory.UX,
            )
        ]
    )
    assert result["time"] == 1.0
    assert result["carbon"] == 0.0
    assert result["cost"] == 0.0


def test_multi_aspect_routes_to_each_dim():
    """aspects 含多维 → 同一信号落入每个指定维。"""
    agg = FeedbackAggregator()
    result = agg.aggregate(
        [
            _make(
                FeedbackType.SATISFACTION_RATING,
                rating=1,
                aspects=["carbon", "cost"],
            )
        ]
    )
    assert result["carbon"] == -1.0
    assert result["cost"] == -1.0
    assert result["time"] == 0.0


# ── DoD 5：输出范围 ─────────────────────────────────────────────────


def test_output_dims_within_range():
    """输出各维严格落在 [-1, 1]。"""
    agg = FeedbackAggregator()
    feedbacks = [
        _make(FeedbackType.SATISFACTION_RATING, rating=5, aspects=["carbon"]),
        _make(FeedbackType.SATISFACTION_RATING, rating=1, aspects=["cost"]),
        _make(FeedbackType.CANCELLATION, aspects=["time"]),
        _make(FeedbackType.EARLY_COMPLETION, aspects=["time"]),
    ]
    result = agg.aggregate(feedbacks)
    for dim, value in result.items():
        assert -1.0 <= value <= 1.0, f"{dim}={value} 越界"
