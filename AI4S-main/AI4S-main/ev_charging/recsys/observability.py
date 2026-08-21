"""P6-1 可观测性：分段计时 / JSONL 事件日志 / 纯函数 KPI 聚合。

设计要点：
- 不引入 Prometheus 等外部依赖，纯 Python + numpy 分位数。
- recsys 自包含：不 import credit/ 或 trust/。
- LatencyTimer：基于 ``time.perf_counter`` 的分段计时器。
- EventLog：append-only JSONL，对齐 ``recsys.storage.jsonl_feedback_log`` 模式。
- 纯函数聚合：``aggregate_latency`` / ``aggregate_satisfaction`` / ``compute_health_score``，
  无副作用，便于测试断言。
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import numpy as np

# ---------------------------------------------------------------------------
# 健康分阈值（模块常量，便于测试与调参）
# ---------------------------------------------------------------------------

# 延迟阈值（ms）
_LATENCY_GOOD_MS = 100.0  # <= 此值 → 满分
_LATENCY_BAD_MS = 5000.0  # >= 此值 → 零分

# 满意度范围
_SAT_MIN = 1.0
_SAT_MAX = 5.0

# 分值权重
_SCORE_LATENCY_WEIGHT = 50.0
_SCORE_SATISFACTION_WEIGHT = 50.0

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _date_of(event: dict) -> str:
    """取事件日期（用于 JSONL 文件命名）。

    优先 ``timestamp`` 字段的 YYYY-MM-DD 前缀；
    缺失或格式异常则回退当下 UTC。
    """
    ts = event.get("timestamp")
    if isinstance(ts, str) and _DATE_RE.match(ts[:10]):
        return ts[:10]
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# LatencyTimer — 分段计时器
# ---------------------------------------------------------------------------


class LatencyTimer:
    """基于 ``time.perf_counter`` 的轻量分段计时器。

    用法::

        timer = LatencyTimer()
        timer.start_segment("fetch")
        ...  # 被计时的工作
        fetch_ms = timer.end_segment("fetch")

        timer.start_segment("rank")
        ...
        rank_ms = timer.end_segment("rank")

        timer.get_segments()  # {"fetch": 12.3, "rank": 5.7}
        timer.total_ms()      # 从实例化到当前的总耗时
    """

    def __init__(self) -> None:
        self._origin: float = time.perf_counter()
        self._starts: Dict[str, float] = {}
        self._segments: Dict[str, float] = {}

    def start_segment(self, name: str) -> None:
        """标记某段计时起点。"""
        self._starts[name] = time.perf_counter()

    def end_segment(self, name: str) -> float:
        """结束某段计时，返回该段耗时（ms）。

        若该段未被 ``start_segment`` 标记，返回 0.0。
        """
        start = self._starts.pop(name, None)
        if start is None:
            return 0.0
        elapsed_ms = (time.perf_counter() - start) * 1000
        self._segments[name] = elapsed_ms
        return elapsed_ms

    def get_segments(self) -> Dict[str, float]:
        """返回所有已完成分段的耗时字典（ms）。"""
        return dict(self._segments)

    def total_ms(self) -> float:
        """返回从实例化到当前的总耗时（ms）。"""
        return (time.perf_counter() - self._origin) * 1000


# ---------------------------------------------------------------------------
# EventLog — append-only JSONL 事件日志
# ---------------------------------------------------------------------------


class EventLog:
    """append-only JSONL 事件日志（对齐 ``JsonlFeedbackLog`` 模式）。

    按事件日期分文件（``YYYY-MM-DD.jsonl``），一行一 JSON 对象，
    只追加不改写。损坏行读取时静默跳过。
    """

    def __init__(self, log_dir: str | Path) -> None:
        self._dir = Path(log_dir)
        self._dir.mkdir(parents=True, exist_ok=True)

    def _file_for(self, event: dict) -> Path:
        return self._dir / f"{_date_of(event)}.jsonl"

    def log_event(self, event: dict) -> None:
        """追加一条事件到 JSONL 文件。"""
        line = json.dumps(event, ensure_ascii=False, sort_keys=True)
        path = self._file_for(event)
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def read_events(self) -> List[dict]:
        """读取全部事件（按文件名排序 → 行序）；损坏行跳过。"""
        events: List[dict] = []
        for path in sorted(self._dir.glob("*.jsonl")):
            for raw in path.read_text(encoding="utf-8").splitlines():
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    events.append(json.loads(raw))
                except json.JSONDecodeError:
                    continue
        return events


# ---------------------------------------------------------------------------
# 纯函数 KPI 聚合
# ---------------------------------------------------------------------------


def aggregate_latency(events: List[dict]) -> dict:
    """聚合事件延迟分位数（纯函数）。

    读取每条事件的 ``latency_ms`` 字段，返回::

        {"p50": float, "p95": float, "mean": float}

    无事件时三项均为 0。
    """
    values = [
        e["latency_ms"]
        for e in events
        if isinstance(e.get("latency_ms"), (int, float))
    ]
    if not values:
        return {"p50": 0, "p95": 0, "mean": 0}

    arr = np.array(values, dtype=float)
    return {
        "p50": float(np.percentile(arr, 50)),
        "p95": float(np.percentile(arr, 95)),
        "mean": float(np.mean(arr)),
    }


def aggregate_satisfaction(events: List[dict]) -> dict:
    """聚合满意度均值（纯函数）。

    读取每条事件的 ``satisfaction`` 字段，返回::

        {"mean": float, "count": int}

    无事件时 mean=0, count=0。
    """
    values = [
        e["satisfaction"]
        for e in events
        if isinstance(e.get("satisfaction"), (int, float))
    ]
    if not values:
        return {"mean": 0, "count": 0}

    return {
        "mean": float(np.mean(values)),
        "count": len(values),
    }


def compute_health_score(events: List[dict]) -> float:
    """计算综合健康分（纯函数），恒 ∈ [0, 100]。

    公式：
    - 延迟分（50 分权重）：latency_ms <= 100 → 满分，>= 5000 → 零分，线性插值。
    - 满意度分（50 分权重）：satisfaction 归一化到 [1, 5] → [0, 1]。
    - 无事件时返回 0。
    """
    if not events:
        return 0

    # --- 延迟子分 ---
    latencies = [
        e["latency_ms"]
        for e in events
        if isinstance(e.get("latency_ms"), (int, float))
    ]
    if latencies:
        mean_lat = float(np.mean(latencies))
        # 线性映射: [_LATENCY_GOOD_MS, _LATENCY_BAD_MS] → [1, 0]
        lat_ratio = np.clip(
            (_LATENCY_BAD_MS - mean_lat) / (_LATENCY_BAD_MS - _LATENCY_GOOD_MS),
            0.0,
            1.0,
        )
        latency_score = float(lat_ratio) * _SCORE_LATENCY_WEIGHT
    else:
        latency_score = 0.0

    # --- 满意度子分 ---
    sats = [
        e["satisfaction"]
        for e in events
        if isinstance(e.get("satisfaction"), (int, float))
    ]
    if sats:
        mean_sat = float(np.mean(sats))
        # 线性映射: [_SAT_MIN, _SAT_MAX] → [0, 1]
        sat_ratio = np.clip(
            (mean_sat - _SAT_MIN) / (_SAT_MAX - _SAT_MIN),
            0.0,
            1.0,
        )
        satisfaction_score = float(sat_ratio) * _SCORE_SATISFACTION_WEIGHT
    else:
        satisfaction_score = 0.0

    return round(latency_score + satisfaction_score, 2)
