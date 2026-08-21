"""P2-2 反馈采集器测试：显式（评分/文本）+ 隐式（调整/取消）。

严格 TDD：先 RED 后 GREEN。覆盖 DoD 五点 + 正/边界用例。
"""

from __future__ import annotations

import pytest

from ev_charging.recsys.feedback import (
    AdjustmentFeedback,
    ChargingFeedback,
    FeedbackCategory,
    FeedbackSource,
    FeedbackType,
    SatisfactionFeedback,
)
from ev_charging.recsys.feedback_collectors import (
    ExplicitFeedbackCollector,
    ImplicitFeedbackCollector,
)
from ev_charging.recsys.storage.ids import anon_hash


# ---------------------------------------------------------------------------
# ExplicitFeedbackCollector.collect_satisfaction
# ---------------------------------------------------------------------------


def test_collect_satisfaction_builds_correct_feedback():
    """DoD-1: 产出正确 SatisfactionFeedback（rating/source/type/user_hash/id）。"""
    # Arrange
    collector = ExplicitFeedbackCollector()
    user_id = "user-007"
    strategy_id = "STRAT-abc"
    session_id = "SESS-xyz"

    # Act
    fb = collector.collect_satisfaction(
        user_id=user_id,
        strategy_id=strategy_id,
        session_id=session_id,
        rating=4,
    )

    # Assert
    assert isinstance(fb, SatisfactionFeedback)
    assert fb.rating == 4
    assert fb.source == FeedbackSource.USER_DIRECT
    assert fb.feedback_type == FeedbackType.SATISFACTION_RATING
    assert fb.feedback_category == FeedbackCategory.UX
    assert fb.user_hash == anon_hash(user_id)
    assert fb.strategy_id == strategy_id
    assert fb.session_id == session_id
    assert fb.feedback_id  # 非空


def test_collect_satisfaction_user_hash_is_not_plaintext():
    """DoD-5: user_hash 不是明文 user_id。"""
    collector = ExplicitFeedbackCollector()
    user_id = "alice@example.com"

    fb = collector.collect_satisfaction(
        user_id=user_id,
        strategy_id="S1",
        session_id="SE1",
        rating=5,
    )

    assert fb.user_hash != user_id
    assert fb.user_hash == anon_hash(user_id)


def test_collect_satisfaction_passes_aspect_and_recommend():
    """可选字段 aspect_ratings / would_recommend 透传。"""
    collector = ExplicitFeedbackCollector()
    aspects = {"price": 4.0, "speed": 5.0}

    fb = collector.collect_satisfaction(
        user_id="u",
        strategy_id="s",
        session_id="se",
        rating=5,
        aspect_ratings=aspects,
        would_recommend=True,
    )

    assert fb.aspect_ratings == aspects
    assert fb.would_recommend is True


@pytest.mark.parametrize("rating", [1, 5])
def test_collect_satisfaction_boundary_ratings_ok(rating):
    """边界：rating=1 / rating=5 合法。"""
    collector = ExplicitFeedbackCollector()
    fb = collector.collect_satisfaction(
        user_id="u", strategy_id="s", session_id="se", rating=rating
    )
    assert fb.rating == rating


@pytest.mark.parametrize("bad_rating", [0, 6, -1])
def test_collect_satisfaction_out_of_range_raises(bad_rating):
    """DoD-2: rating 越界由 SatisfactionFeedback 抛 ValueError（透传）。"""
    collector = ExplicitFeedbackCollector()
    with pytest.raises(ValueError):
        collector.collect_satisfaction(
            user_id="u", strategy_id="s", session_id="se", rating=bad_rating
        )


# ---------------------------------------------------------------------------
# ExplicitFeedbackCollector.collect_text_review
# ---------------------------------------------------------------------------


def test_collect_text_review_stores_raw_content():
    """文本评价：type=TEXT_REVIEW，content 原文存（不做情感分析）。"""
    collector = ExplicitFeedbackCollector()
    content = "充电很快，但价格偏高 😕"

    fb = collector.collect_text_review(
        user_id="bob",
        strategy_id="S2",
        session_id="SE2",
        content=content,
    )

    assert isinstance(fb, ChargingFeedback)
    assert fb.feedback_type == FeedbackType.TEXT_REVIEW
    assert fb.source == FeedbackSource.USER_DIRECT
    assert fb.content == content  # 原文，未被改写
    assert fb.user_hash == anon_hash("bob")
    assert fb.value is None  # 无情感打分
    assert fb.feedback_id


def test_collect_text_review_empty_content():
    """边界：空字符串 content 仍可采集（不报错）。"""
    collector = ExplicitFeedbackCollector()
    fb = collector.collect_text_review(
        user_id="u", strategy_id="s", session_id="se", content=""
    )
    assert fb.content == ""
    assert fb.feedback_type == FeedbackType.TEXT_REVIEW


# ---------------------------------------------------------------------------
# ImplicitFeedbackCollector.detect_adjustment
# ---------------------------------------------------------------------------


def test_detect_adjustment_builds_adjustment_feedback():
    """DoD-3: 产出 AdjustmentFeedback，含 original/adjusted_strategy_id。"""
    collector = ImplicitFeedbackCollector()

    fb = collector.detect_adjustment(
        user_id="carol",
        original_strategy_id="ORIG-1",
        adjusted_strategy_id="ADJ-2",
        adjustment_type="time_shift",
        reason="想晚点充",
    )

    assert isinstance(fb, AdjustmentFeedback)
    assert fb.feedback_type == FeedbackType.STRATEGY_ADJUSTMENT
    assert fb.source == FeedbackSource.USER_BEHAVIOR
    assert fb.feedback_category == FeedbackCategory.PREFERENCE
    assert fb.original_strategy_id == "ORIG-1"
    assert fb.adjusted_strategy_id == "ADJ-2"
    assert fb.adjustment_type == "time_shift"
    assert fb.adjustment_reason == "想晚点充"
    assert fb.user_hash == anon_hash("carol")
    assert fb.feedback_id


def test_detect_adjustment_reason_optional():
    """边界：reason 缺省时为 None。"""
    collector = ImplicitFeedbackCollector()
    fb = collector.detect_adjustment(
        user_id="u",
        original_strategy_id="O",
        adjusted_strategy_id="A",
        adjustment_type="power_change",
    )
    assert fb.adjustment_reason is None
    assert fb.user_hash != "u"


# ---------------------------------------------------------------------------
# ImplicitFeedbackCollector.detect_cancellation
# ---------------------------------------------------------------------------


def test_detect_cancellation_builds_cancellation_feedback():
    """DoD-4: 产出 type=CANCELLATION，source=USER_BEHAVIOR。"""
    collector = ImplicitFeedbackCollector()

    fb = collector.detect_cancellation(
        user_id="dave",
        strategy_id="S3",
        reason="临时有事",
    )

    assert isinstance(fb, ChargingFeedback)
    assert fb.feedback_type == FeedbackType.CANCELLATION
    assert fb.source == FeedbackSource.USER_BEHAVIOR
    assert fb.strategy_id == "S3"
    assert fb.content == "临时有事"
    assert fb.user_hash == anon_hash("dave")
    assert fb.feedback_id


def test_detect_cancellation_reason_optional():
    """边界：reason 缺省时 content 为 None。"""
    collector = ImplicitFeedbackCollector()
    fb = collector.detect_cancellation(user_id="u", strategy_id="s")
    assert fb.content is None
    assert fb.feedback_type == FeedbackType.CANCELLATION
    assert fb.user_hash != "u"
