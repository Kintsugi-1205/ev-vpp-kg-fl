"""P6-2 FeedbackQualityMonitor 测试：JSONL 纯函数聚合健康分（替代 Prometheus）。

DoD 覆盖:
1. 三阈值（collection/negative/processing）各 1 个跨越用例触发扣分且 issues 含对应项。
2. health_score 恒 ∈ [0,100]（健康场景接近 100，恶化场景显著降低）。
3. sentiment_distribution 三类比例之和 ≈ 1。
4. 空反馈不崩（collection_rate=0，health 低，issues 非空）。
5. 用 JsonlFeedbackLog + tmp_path 构造真实数据聚合（集成式）。
"""

from __future__ import annotations

import pytest

from ev_charging.recsys.feedback_monitor import (
    _COLLECTION_MIN,
    _NEGATIVE_MAX,
    _PROCESSING_MIN,
    FeedbackQualityMonitor,
)
from ev_charging.recsys.storage import JsonlFeedbackLog


# ---------------------------------------------------------------------------
# 测试替身：内存 FeedbackLog（满足 read_all / read_for_user）
# ---------------------------------------------------------------------------
class FakeFeedbackLog:
    """不落盘的 FeedbackLog 替身，供单元测试直接喂事件。"""

    def __init__(self, events: list[dict] | None = None) -> None:
        self._events = list(events or [])

    def append(self, event: dict) -> None:
        self._events.append(event)

    def read_all(self) -> list[dict]:
        return list(self._events)

    def read_for_user(self, user_key: str) -> list[dict]:
        return [
            e
            for e in self._events
            if e.get("user_hash") == user_key or e.get("user_id") == user_key
        ]


def _rating_event(rating: float, processed: bool = True) -> dict:
    return {"feedback_type": "satisfaction_rating", "rating": rating, "processed": processed}


# ---------------------------------------------------------------------------
# 阈值常量存在且为预期值
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_threshold_constants_values():
    assert _COLLECTION_MIN == 0.3
    assert _NEGATIVE_MAX == 0.4
    assert _PROCESSING_MIN == 0.8


# ---------------------------------------------------------------------------
# DoD-2: health_score 健康场景接近 100
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_healthy_scenario_high_score():
    # 8 条全好评、全已处理；total_sessions=10 → collection_rate=0.8
    events = [_rating_event(5.0) for _ in range(8)]
    mon = FeedbackQualityMonitor(FakeFeedbackLog(events))
    report = mon.health_report(total_sessions=10)

    assert report["collection_rate"] == pytest.approx(0.8)
    assert report["processing_rate"] == pytest.approx(1.0)
    assert report["health_score"] == 100
    assert report["issues"] == []
    # 全正面
    assert report["sentiment_distribution"]["positive"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# DoD-1a: collection_rate 跨越阈值（0.2 < 0.3）触发扣分
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_low_collection_rate_triggers_penalty():
    # 2 条反馈、total_sessions=10 → collection_rate=0.2 < 0.3
    events = [_rating_event(5.0) for _ in range(2)]
    mon = FeedbackQualityMonitor(FakeFeedbackLog(events))
    report = mon.health_report(total_sessions=10)

    assert report["collection_rate"] == pytest.approx(0.2)
    assert report["health_score"] < 100
    assert any("collection" in s.lower() for s in report["issues"])


# ---------------------------------------------------------------------------
# DoD-1b: negative 比例跨越阈值（>0.4）触发扣分
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_high_negative_ratio_triggers_penalty():
    # 6 差评 + 4 好评 → negative=0.6 > 0.4；collection_rate=1.0、processing=1.0
    events = [_rating_event(1.0) for _ in range(6)] + [_rating_event(5.0) for _ in range(4)]
    mon = FeedbackQualityMonitor(FakeFeedbackLog(events))
    report = mon.health_report(total_sessions=10)

    assert report["sentiment_distribution"]["negative"] == pytest.approx(0.6)
    assert report["health_score"] < 100
    assert any("negative" in s.lower() for s in report["issues"])


# ---------------------------------------------------------------------------
# DoD-1c: processing_rate 跨越阈值（<0.8）触发扣分
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_low_processing_rate_triggers_penalty():
    # 10 条中仅 5 条 processed → processing_rate=0.5 < 0.8
    events = [_rating_event(5.0, processed=True) for _ in range(5)] + [
        _rating_event(5.0, processed=False) for _ in range(5)
    ]
    mon = FeedbackQualityMonitor(FakeFeedbackLog(events))
    report = mon.health_report(total_sessions=10)

    assert report["processing_rate"] == pytest.approx(0.5)
    assert report["health_score"] < 100
    assert any("processing" in s.lower() for s in report["issues"])


# ---------------------------------------------------------------------------
# DoD-2: 恶化场景显著降低（三项全触发）且仍 ∈ [0,100]
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_degraded_scenario_low_but_bounded():
    # collection_rate=0.2、negative=1.0、processing=0.0 全部触发
    events = [_rating_event(1.0, processed=False) for _ in range(2)]
    mon = FeedbackQualityMonitor(FakeFeedbackLog(events))
    report = mon.health_report(total_sessions=10)

    assert 0 <= report["health_score"] <= 100
    assert report["health_score"] < 50  # 显著降低
    assert len(report["issues"]) >= 3


# ---------------------------------------------------------------------------
# DoD-3: sentiment 三类比例之和 ≈ 1
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_sentiment_distribution_sums_to_one():
    events = [_rating_event(5.0), _rating_event(3.0), _rating_event(1.0)]
    mon = FeedbackQualityMonitor(FakeFeedbackLog(events))
    dist = mon.health_report(total_sessions=3)["sentiment_distribution"]

    assert dist["positive"] == pytest.approx(1 / 3)
    assert dist["neutral"] == pytest.approx(1 / 3)
    assert dist["negative"] == pytest.approx(1 / 3)
    assert dist["positive"] + dist["neutral"] + dist["negative"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# sentiment 也可由 value 符号判定（无 rating 时）
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_sentiment_falls_back_to_value_sign():
    events = [
        {"feedback_type": "x", "value": 0.8},   # 正
        {"feedback_type": "x", "value": -0.5},  # 负
        {"feedback_type": "x", "value": 0.0},   # 中
    ]
    mon = FeedbackQualityMonitor(FakeFeedbackLog(events))
    dist = mon.health_report(total_sessions=3)["sentiment_distribution"]

    assert dist["positive"] == pytest.approx(1 / 3)
    assert dist["negative"] == pytest.approx(1 / 3)
    assert dist["neutral"] == pytest.approx(1 / 3)


@pytest.mark.unit
def test_sentiment_neutral_when_no_signal():
    # 既无 rating 也无 value（或非数值）→ 归为 neutral，不偏向好/坏
    events = [{"feedback_type": "x"}, {"feedback_type": "x", "value": "bad"}]
    mon = FeedbackQualityMonitor(FakeFeedbackLog(events))
    dist = mon.health_report(total_sessions=2)["sentiment_distribution"]
    assert dist["neutral"] == pytest.approx(1.0)
    assert dist["positive"] == 0.0
    assert dist["negative"] == 0.0


# ---------------------------------------------------------------------------
# DoD-4: 空反馈不崩
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_empty_feedback_does_not_crash():
    mon = FeedbackQualityMonitor(FakeFeedbackLog([]))
    report = mon.health_report(total_sessions=100)

    assert report["collection_rate"] == 0.0
    assert 0 <= report["health_score"] <= 100
    assert report["health_score"] < 100  # 低分
    assert report["issues"]  # 非空
    # 空分布三类均为 0（和为 0，约定不报 sum=1）
    dist = report["sentiment_distribution"]
    assert dist["positive"] == 0.0
    assert dist["neutral"] == 0.0
    assert dist["negative"] == 0.0


@pytest.mark.unit
def test_zero_total_sessions_does_not_divide_by_zero():
    # collection_rate = 反馈数 / max(1, total) — total=0 不应除零
    events = [_rating_event(5.0)]
    mon = FeedbackQualityMonitor(FakeFeedbackLog(events))
    report = mon.health_report(total_sessions=0)
    assert report["collection_rate"] == pytest.approx(1.0)  # 1 / max(1,0)


# ---------------------------------------------------------------------------
# DoD-5: 集成式 —— 真实 JsonlFeedbackLog + tmp_path
# ---------------------------------------------------------------------------
@pytest.mark.integration
def test_integration_with_jsonl_feedback_log(tmp_path):
    log = JsonlFeedbackLog(tmp_path / "fb")
    # 追加跨日期事件：好评、中评、差评，部分未处理
    log.append({"created_at": "2026-06-10T08:00:00+00:00", "rating": 5.0, "processed": True})
    log.append({"created_at": "2026-06-11T08:00:00+00:00", "rating": 4.0, "processed": True})
    log.append({"created_at": "2026-06-12T08:00:00+00:00", "rating": 2.0, "processed": False})

    mon = FeedbackQualityMonitor(log)
    report = mon.health_report(total_sessions=4)

    assert report["collection_rate"] == pytest.approx(0.75)  # 3 / 4
    assert report["processing_rate"] == pytest.approx(2 / 3)
    dist = report["sentiment_distribution"]
    assert dist["positive"] == pytest.approx(2 / 3)
    assert dist["negative"] == pytest.approx(1 / 3)
    assert dist["positive"] + dist["neutral"] + dist["negative"] == pytest.approx(1.0)
    assert 0 <= report["health_score"] <= 100
    # processing_rate=0.667 < 0.8 → 应有 processing 问题
    assert any("processing" in s.lower() for s in report["issues"])
