"""P2-1 反馈数据模型测试：ChargingFeedback 及子类 + 确定性 ID。

DoD 覆盖:
1. 字段齐全（含 confidence/source）；枚举受控（非法值不可赋为合法枚举）。
2. SatisfactionFeedback rating 1-5 边界合法、越界（0/6）抛 ValueError。
3. to_dict/from_dict 往返一致（基类 + 两个子类各测）。
4. make_feedback_id 同输入同 ID、不同输入不同 ID。
5. created_at 缺省自动填 ISO 时间戳。
"""

from __future__ import annotations

import datetime as dt

import pytest

from ev_charging.recsys.feedback import (
    AdjustmentFeedback,
    ChargingFeedback,
    FeedbackCategory,
    FeedbackSource,
    FeedbackType,
    SatisfactionFeedback,
    make_feedback_id,
)
from ev_charging.recsys.storage.ids import anon_hash, deterministic_id


# ---------------------------------------------------------------------------
# 枚举受控
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_feedback_type_enum_members():
    # 直接/推断两类成员都应存在
    assert FeedbackType.SATISFACTION_RATING.value == "satisfaction_rating"
    for name in [
        "SATISFACTION_RATING",
        "TEXT_REVIEW",
        "COMPLAINT",
        "SUGGESTION",
        "STRATEGY_ADJUSTMENT",
        "TIME_MODIFICATION",
        "CANCELLATION",
        "EARLY_COMPLETION",
        "NO_SHOW",
        "OVERTIME_CHARGING",
        "ABNORMAL_SOC",
    ]:
        assert hasattr(FeedbackType, name)


@pytest.mark.unit
def test_feedback_category_and_source_enum_members():
    for name in ["PREFERENCE", "PERFORMANCE", "RELIABILITY", "UX"]:
        assert hasattr(FeedbackCategory, name)
    for name in ["USER_DIRECT", "USER_BEHAVIOR", "SYSTEM_DETECTED", "THIRD_PARTY"]:
        assert hasattr(FeedbackSource, name)


@pytest.mark.unit
def test_enum_rejects_illegal_value():
    # 非法字符串不可被解析为合法枚举
    with pytest.raises(ValueError):
        FeedbackType("not_a_real_type")
    with pytest.raises(ValueError):
        FeedbackCategory("nope")
    with pytest.raises(ValueError):
        FeedbackSource("nope")


# ---------------------------------------------------------------------------
# 字段齐全
# ---------------------------------------------------------------------------
def _base_feedback() -> ChargingFeedback:
    return ChargingFeedback(
        feedback_id="FB-test",
        user_hash=anon_hash("alice"),
        strategy_id="STRAT-1",
        session_id="SESS-1",
        feedback_type=FeedbackType.TEXT_REVIEW,
        feedback_category=FeedbackCategory.UX,
        source=FeedbackSource.USER_DIRECT,
        value=None,
        content="界面挺好用",
        confidence=0.9,
        metadata={"lang": "zh"},
    )


@pytest.mark.unit
def test_base_feedback_has_all_fields():
    fb = _base_feedback()
    assert fb.feedback_id == "FB-test"
    assert fb.user_hash == anon_hash("alice")
    assert fb.strategy_id == "STRAT-1"
    assert fb.session_id == "SESS-1"
    assert fb.feedback_type is FeedbackType.TEXT_REVIEW
    assert fb.feedback_category is FeedbackCategory.UX
    assert fb.source is FeedbackSource.USER_DIRECT
    assert fb.value is None
    assert fb.content == "界面挺好用"
    assert fb.confidence == 0.9
    assert fb.metadata == {"lang": "zh"}


@pytest.mark.unit
def test_metadata_default_is_independent():
    # field(default_factory=dict) — 不同实例不共享同一 dict
    a = ChargingFeedback(feedback_id="a", user_hash="h")
    b = ChargingFeedback(feedback_id="b", user_hash="h")
    a.metadata["x"] = 1
    assert b.metadata == {}


@pytest.mark.unit
def test_confidence_defaults_to_one():
    fb = ChargingFeedback(feedback_id="a", user_hash="h")
    assert fb.confidence == 1.0


# ---------------------------------------------------------------------------
# created_at 缺省自动填
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_created_at_autofilled_when_empty():
    fb = ChargingFeedback(feedback_id="a", user_hash="h")
    assert fb.created_at  # 非空
    # 可被 ISO 解析
    parsed = dt.datetime.fromisoformat(fb.created_at)
    assert parsed.tzinfo is not None  # UTC 带时区


@pytest.mark.unit
def test_created_at_preserved_when_provided():
    ts = "2026-06-14T00:00:00+00:00"
    fb = ChargingFeedback(feedback_id="a", user_hash="h", created_at=ts)
    assert fb.created_at == ts


# ---------------------------------------------------------------------------
# to_dict / from_dict 往返一致
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_base_to_from_dict_roundtrip():
    fb = _base_feedback()
    d = fb.to_dict()
    # 枚举转 .value
    assert d["feedback_type"] == "text_review"
    assert d["feedback_category"] == "ux"
    assert d["source"] == "user_direct"
    restored = ChargingFeedback.from_dict(d)
    assert restored == fb


@pytest.mark.unit
def test_satisfaction_to_from_dict_roundtrip():
    fb = SatisfactionFeedback(
        feedback_id="FB-s",
        user_hash=anon_hash("bob"),
        feedback_type=FeedbackType.SATISFACTION_RATING,
        feedback_category=FeedbackCategory.PERFORMANCE,
        source=FeedbackSource.USER_DIRECT,
        rating=4.0,
        aspect_ratings={"price": 5.0, "speed": 3.0},
        would_recommend=True,
    )
    d = fb.to_dict()
    assert d["rating"] == 4.0
    assert d["aspect_ratings"] == {"price": 5.0, "speed": 3.0}
    assert d["would_recommend"] is True
    restored = SatisfactionFeedback.from_dict(d)
    assert restored == fb


@pytest.mark.unit
def test_adjustment_to_from_dict_roundtrip():
    fb = AdjustmentFeedback(
        feedback_id="FB-adj",
        user_hash=anon_hash("carol"),
        feedback_type=FeedbackType.STRATEGY_ADJUSTMENT,
        feedback_category=FeedbackCategory.PREFERENCE,
        source=FeedbackSource.USER_DIRECT,
        original_strategy_id="STRAT-A",
        adjusted_strategy_id="STRAT-B",
        adjustment_type="time_shift",
        adjustment_reason="想晚点充",
    )
    d = fb.to_dict()
    assert d["original_strategy_id"] == "STRAT-A"
    assert d["adjusted_strategy_id"] == "STRAT-B"
    assert d["adjustment_type"] == "time_shift"
    assert d["adjustment_reason"] == "想晚点充"
    restored = AdjustmentFeedback.from_dict(d)
    assert restored == fb


# ---------------------------------------------------------------------------
# SatisfactionFeedback rating 边界
# ---------------------------------------------------------------------------
@pytest.mark.unit
@pytest.mark.parametrize("rating", [1.0, 3.0, 5.0])
def test_satisfaction_rating_valid_boundaries(rating):
    fb = SatisfactionFeedback(feedback_id="a", user_hash="h", rating=rating)
    assert fb.rating == rating


@pytest.mark.unit
@pytest.mark.parametrize("rating", [0.0, 0.5, 5.5, 6.0, -1.0])
def test_satisfaction_rating_out_of_range_raises(rating):
    with pytest.raises(ValueError):
        SatisfactionFeedback(feedback_id="a", user_hash="h", rating=rating)


# ---------------------------------------------------------------------------
# make_feedback_id 确定性
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_make_feedback_id_deterministic():
    args = (anon_hash("alice"), "STRAT-1", FeedbackType.SATISFACTION_RATING, "2026-06-14T00:00:00+00:00")
    id1 = make_feedback_id(*args)
    id2 = make_feedback_id(*args)
    assert id1 == id2
    assert id1.startswith("FB-")
    # 与底层 deterministic_id 约定一致
    assert id1 == deterministic_id(
        "FB", anon_hash("alice"), "STRAT-1", FeedbackType.SATISFACTION_RATING.value, "2026-06-14T00:00:00+00:00"
    )


@pytest.mark.unit
def test_make_feedback_id_distinct_for_distinct_input():
    base = (anon_hash("alice"), "STRAT-1", FeedbackType.SATISFACTION_RATING, "2026-06-14T00:00:00+00:00")
    other_user = (anon_hash("bob"), "STRAT-1", FeedbackType.SATISFACTION_RATING, "2026-06-14T00:00:00+00:00")
    other_time = (anon_hash("alice"), "STRAT-1", FeedbackType.SATISFACTION_RATING, "2026-06-14T01:00:00+00:00")
    other_type = (anon_hash("alice"), "STRAT-1", FeedbackType.COMPLAINT, "2026-06-14T00:00:00+00:00")
    ids = {
        make_feedback_id(*base),
        make_feedback_id(*other_user),
        make_feedback_id(*other_time),
        make_feedback_id(*other_type),
    }
    assert len(ids) == 4  # 全部互异
