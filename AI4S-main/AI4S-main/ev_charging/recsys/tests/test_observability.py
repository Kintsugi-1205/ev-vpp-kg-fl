"""P6-1 observability 模块测试：分段计时 / JSONL 事件日志 / 纯函数 KPI 聚合。

TDD RED → 测试先行，实现尚未编写，预期全部 FAIL。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# LatencyTimer
# ---------------------------------------------------------------------------


class TestLatencyTimer:
    """LatencyTimer 分段计时。"""

    def test_timer_records_segments(self) -> None:
        from ev_charging.recsys.observability import LatencyTimer

        timer = LatencyTimer()
        timer.start_segment("fetch")
        time.sleep(0.01)
        fetch_ms = timer.end_segment("fetch")

        timer.start_segment("rank")
        time.sleep(0.01)
        rank_ms = timer.end_segment("rank")

        segments = timer.get_segments()
        assert "fetch" in segments
        assert "rank" in segments
        assert fetch_ms >= 0
        assert rank_ms >= 0
        assert segments["fetch"] >= 0
        assert segments["rank"] >= 0

    def test_timer_total_ge_segments_sum(self) -> None:
        from ev_charging.recsys.observability import LatencyTimer

        timer = LatencyTimer()
        timer.start_segment("a")
        time.sleep(0.005)
        timer.end_segment("a")

        timer.start_segment("b")
        time.sleep(0.005)
        timer.end_segment("b")

        total = timer.total_ms()
        seg_sum = sum(timer.get_segments().values())
        assert total >= seg_sum


# ---------------------------------------------------------------------------
# EventLog (JSONL)
# ---------------------------------------------------------------------------


class TestEventLog:
    """EventLog JSONL 事件写入/读取。"""

    def test_event_log_append_and_read(self, tmp_path: Path) -> None:
        from ev_charging.recsys.observability import EventLog

        log = EventLog(log_dir=tmp_path)
        event_a = {"action": "recommend", "latency_ms": 42.0, "timestamp": "2025-06-14T10:00:00Z"}
        event_b = {"action": "feedback", "rating": 5, "timestamp": "2025-06-14T10:01:00Z"}

        log.log_event(event_a)
        log.log_event(event_b)

        events = log.read_events()
        assert len(events) == 2
        assert events[0]["action"] == "recommend"
        assert events[0]["latency_ms"] == 42.0
        assert events[1]["action"] == "feedback"
        assert events[1]["rating"] == 5

    def test_event_log_corrupt_line_skipped(self, tmp_path: Path) -> None:
        from ev_charging.recsys.observability import EventLog

        log = EventLog(log_dir=tmp_path)
        log.log_event({"action": "ok", "timestamp": "2025-06-14T10:00:00Z"})

        # 手动追加一行损坏数据
        jsonl_files = list(tmp_path.glob("*.jsonl"))
        assert len(jsonl_files) >= 1
        with open(jsonl_files[0], "a", encoding="utf-8") as f:
            f.write("THIS IS NOT JSON\n")

        log.log_event({"action": "also_ok", "timestamp": "2025-06-14T10:02:00Z"})

        events = log.read_events()
        assert len(events) == 2
        assert events[0]["action"] == "ok"
        assert events[1]["action"] == "also_ok"


# ---------------------------------------------------------------------------
# 纯函数聚合
# ---------------------------------------------------------------------------


class TestAggregateLatency:
    """aggregate_latency 纯函数。"""

    def test_aggregate_latency_p50_p95(self) -> None:
        from ev_charging.recsys.observability import aggregate_latency

        # 100 个事件，latency_ms 从 10 到 109
        events = [{"latency_ms": 10 + i} for i in range(100)]
        result = aggregate_latency(events)

        assert "p50" in result
        assert "p95" in result
        assert "mean" in result
        # p50 应在中位附近（~59-60）
        assert 50 <= result["p50"] <= 70
        # p95 应在高位（~104-105）
        assert 95 <= result["p95"] <= 110
        # mean = 59.5
        assert 55 <= result["mean"] <= 65

    def test_aggregate_empty_returns_zero(self) -> None:
        from ev_charging.recsys.observability import aggregate_latency

        result = aggregate_latency([])
        assert result["p50"] == 0
        assert result["p95"] == 0
        assert result["mean"] == 0


class TestAggregateSatisfaction:
    """aggregate_satisfaction 纯函数。"""

    def test_aggregate_satisfaction_mean(self) -> None:
        from ev_charging.recsys.observability import aggregate_satisfaction

        events = [
            {"satisfaction": 4},
            {"satisfaction": 5},
            {"satisfaction": 3},
        ]
        result = aggregate_satisfaction(events)
        assert result["mean"] == pytest.approx(4.0)
        assert result["count"] == 3

    def test_aggregate_empty_returns_zero(self) -> None:
        from ev_charging.recsys.observability import aggregate_satisfaction

        result = aggregate_satisfaction([])
        assert result["mean"] == 0
        assert result["count"] == 0


# ---------------------------------------------------------------------------
# Health Score
# ---------------------------------------------------------------------------


class TestComputeHealthScore:
    """compute_health_score 纯函数。"""

    def test_compute_health_score_range(self) -> None:
        from ev_charging.recsys.observability import compute_health_score

        # 良好事件：低延迟 + 高满意度
        good_events = [
            {"latency_ms": 50, "satisfaction": 5} for _ in range(20)
        ]
        score_good = compute_health_score(good_events)
        assert 0 <= score_good <= 100

        # 差事件：高延迟 + 低满意度
        bad_events = [
            {"latency_ms": 5000, "satisfaction": 1} for _ in range(20)
        ]
        score_bad = compute_health_score(bad_events)
        assert 0 <= score_bad <= 100

        # 好的分数应高于差的分数
        assert score_good > score_bad

    def test_compute_health_score_empty(self) -> None:
        from ev_charging.recsys.observability import compute_health_score

        assert compute_health_score([]) == 0


# ---------------------------------------------------------------------------
# E2E 性能
# ---------------------------------------------------------------------------


class TestE2EPerformance:
    """端到端流程性能验证。"""

    def test_e2e_under_500ms(self, tmp_path: Path) -> None:
        from ev_charging.recsys.observability import (
            EventLog,
            LatencyTimer,
            aggregate_latency,
            aggregate_satisfaction,
            compute_health_score,
        )

        t0 = time.perf_counter()

        # 1. 计时
        timer = LatencyTimer()
        timer.start_segment("fetch")
        # 模拟少量工作
        _ = sum(range(1000))
        timer.end_segment("fetch")

        timer.start_segment("rank")
        _ = sum(range(1000))
        timer.end_segment("rank")

        # 2. 记录事件
        log = EventLog(log_dir=tmp_path)
        for i in range(50):
            log.log_event({
                "action": "recommend",
                "latency_ms": 20 + i,
                "satisfaction": 3 + (i % 3),
                "timestamp": f"2025-06-14T10:{i:02d}:00Z",
                "segments": timer.get_segments(),
            })

        # 3. 聚合
        events = log.read_events()
        lat = aggregate_latency(events)
        sat = aggregate_satisfaction(events)
        health = compute_health_score(events)

        elapsed_ms = (time.perf_counter() - t0) * 1000

        assert elapsed_ms < 500, f"E2E took {elapsed_ms:.1f}ms, expected < 500ms"
        assert lat["p50"] > 0
        assert sat["count"] == 50
        assert 0 <= health <= 100
