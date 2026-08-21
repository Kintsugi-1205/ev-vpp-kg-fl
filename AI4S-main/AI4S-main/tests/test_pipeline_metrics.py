"""carbon_trust.engine.pipeline_metrics 单元测试。"""
from __future__ import annotations

import pytest

from carbon_trust.engine.pipeline_metrics import (
    MetricError,
    cost_metrics,
    regression_metrics,
    scheduling_metrics,
)


def test_regression_metrics_perfect_predictions() -> None:
    actual = [100.0, 200.0, 300.0]
    metrics = regression_metrics(actual, actual)
    assert metrics["mae"] == 0.0
    assert metrics["rmse"] == 0.0
    assert metrics["mape_pct"] == 0.0
    assert metrics["r2"] == 1.0
    assert metrics["n"] == 3


def test_regression_metrics_known_error() -> None:
    actual = [100.0, 200.0]
    predicted = [110.0, 190.0]
    metrics = regression_metrics(actual, predicted)
    # MAE = 10, RMSE = 10, MAPE = (10/100 + 10/200)/2 = 7.5%
    assert metrics["mae"] == pytest.approx(10.0)
    assert metrics["rmse"] == pytest.approx(10.0)
    assert metrics["mape_pct"] == pytest.approx(7.5)


def test_regression_metrics_raises_on_shape_mismatch() -> None:
    with pytest.raises(MetricError):
        regression_metrics([1.0, 2.0], [1.0])


def test_scheduling_metrics() -> None:
    metrics = scheduling_metrics(
        energy_kwh=[10.0, 10.0],
        baseline_ci=[500.0, 500.0],
        optimized_ci=[250.0, 250.0],
    )
    assert metrics["n_sessions"] == 2
    assert metrics["baseline_co2_kg"] == pytest.approx(10.0)
    assert metrics["aggregate_reduction_pct"] == pytest.approx(50.0)
    assert metrics["mean_session_reduction_pct"] == pytest.approx(50.0)


def test_cost_metrics() -> None:
    metrics = cost_metrics([100.0, 200.0], [80.0, 160.0])
    assert metrics["savings_pct"] == pytest.approx(20.0)


def test_cost_metrics_raises_on_zero_baseline() -> None:
    with pytest.raises(MetricError):
        cost_metrics([0.0, 0.0], [0.0, 0.0])
