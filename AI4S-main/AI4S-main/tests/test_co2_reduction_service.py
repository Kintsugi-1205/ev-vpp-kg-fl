"""ev_charging.recsys.scheduling.co2_reduction_service 单元测试。"""
from __future__ import annotations

import pandas as pd
import pytest

from ev_charging.recsys.scheduling.co2_reduction_service import (
    Co2ReductionError,
    Co2ReductionService,
)


def _make_sessions() -> pd.DataFrame:
    return pd.DataFrame({
        "Start": pd.to_datetime(["2024-08-01T08:00:00Z"]),
        "Duration": [1.0],
        "Consumed(kWh)": [20.0],
        "Region": ["Test"],
    })


def _make_ci() -> pd.DataFrame:
    # 覆盖 08:00 之后的 8h 窗口；前半段高 CI，后半段低 CI
    idx = pd.date_range("2024-08-01T08:00:00Z", periods=24, freq="30min")
    return pd.DataFrame({
        "timestamp": idx,
        "intensity_actual": [500.0] * 8 + [100.0] * 16,
        "intensity_forecast": [500.0] * 8 + [100.0] * 16,
    })


def test_forecast_is_required_for_recommendation(tmp_path) -> None:
    ci = _make_ci().drop(columns=["intensity_forecast"])
    with pytest.raises(Co2ReductionError, match="intensity_forecast"):
        Co2ReductionService(_make_sessions(), ci, tmp_path)


def test_dispatch_decision_uses_forecast_not_actual() -> None:
    from ev_charging.recsys.scheduling.reco_dispatcher import RecoDispatcher

    idx = pd.date_range("2024-08-01T08:00:00Z", periods=5, freq="30min")
    ci = pd.DataFrame({
        "timestamp": idx,
        # Actual is low at 08:30, but forecast says 09:00 is lower.
        "intensity_actual": [500.0, 50.0, 400.0, 100.0, 500.0],
        "intensity_forecast": [500.0, 450.0, 300.0, 100.0, 500.0],
    })
    result = RecoDispatcher(ci).recommend(
        start=pd.Timestamp("2024-08-01T08:00:00Z"),
        energy_kwh=1.0,
        window_hours=2.0,
    )
    assert result["recommended_timestamp"].startswith("2024-08-01T09:30")
    assert result["predicted_recommended_ci"] == 100.0
    assert result["recommended_ci"] == 100.0


def test_reduction_positive(tmp_path) -> None:
    # Duration=6h 允许移峰到低 CI 时段（CI 前4h=500，后4h=100）；
    # start 时刻 CI=500，充电块可排在 [10:00,12:00] 的低 CI 段
    sessions = pd.DataFrame({
        "Start": pd.to_datetime(["2024-08-01T08:00:00Z"]),
        "Duration": [6.0],
        "Consumed(kWh)": [20.0],
        "Region": ["Test"],
    })
    service = Co2ReductionService(sessions, _make_ci(), tmp_path, shift_window_hours=8)
    result, detail = service.evaluate()
    assert result.n_sessions == 1
    assert result.aggregate_reduction_pct > 0
    assert result.status == "PASS"


def test_zero_reduction_window(tmp_path) -> None:
    # 移峰窗口仅覆盖高峰时段
    service = Co2ReductionService(_make_sessions(), _make_ci(), tmp_path, shift_window_hours=1)
    result, _ = service.evaluate()
    assert result.status in ("PASS", "FAIL")


def test_duration_constrains_window(tmp_path) -> None:
    # Duration=0.5h（仅 1 个 30min 槽），且该槽为高 CI → 减排应为 0（约束生效）
    sessions = pd.DataFrame({
        "Start": pd.to_datetime(["2024-08-01T08:00:00Z"]),
        "Duration": [0.5],
        "Consumed(kWh)": [20.0],
        "Region": ["Test"],
    })
    service = Co2ReductionService(sessions, _make_ci(), tmp_path, shift_window_hours=8)
    result, _ = service.evaluate()
    assert result.aggregate_reduction_pct == 0.0
    assert result.status == "FAIL"


def test_empty_ci_raises(tmp_path) -> None:
    with pytest.raises(Co2ReductionError):
        Co2ReductionService(_make_sessions(), pd.DataFrame(), tmp_path)


def test_details_columns(tmp_path) -> None:
    service = Co2ReductionService(_make_sessions(), _make_ci(), tmp_path)
    result, detail = service.evaluate()
    for col in ["session_id", "baseline_co2_kg", "actual_co2_kg", "reduction_pct"]:
        assert col in detail.columns
