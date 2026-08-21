"""carbon_trust.engine.lca_accuracy_service 单元测试。"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from carbon_trust.engine.lca_accuracy_service import LcaAccuracyError, LcaAccuracyService


def _make_unified(n: int = 20) -> pd.DataFrame:
    idx = pd.date_range("2024-08-01", periods=n, freq="30min", tz="UTC")
    rng = np.random.default_rng(1)
    return pd.DataFrame({
        "timestamp": idx,
        "intensity_actual": rng.uniform(100, 300, n),
        "intensity_forecast": rng.uniform(100, 300, n),
        "green_ratio": rng.uniform(0, 0.5, n),
    })


def test_evaluate_perfect_match(tmp_path) -> None:
    # 当日前预测=实测、green_ratio=0 时，LCA 输出应接近基准（仅含线损）
    unified = pd.DataFrame({
        "timestamp": pd.date_range("2024-08-01", periods=5, freq="1h", tz="UTC"),
        "intensity_actual": [200.0] * 5,
        "intensity_forecast": [200.0] * 5,
        "green_ratio": [0.0] * 5,
    })
    service = LcaAccuracyService(unified, tmp_path)
    result = service.evaluate()
    assert result.status == "PASS"
    assert result.accuracy_pct > 90.0


def test_evaluate_reports_metrics(tmp_path) -> None:
    service = LcaAccuracyService(_make_unified(), tmp_path)
    result = service.evaluate()
    assert result.n_samples > 0
    assert result.mae >= 0
    assert result.rmse >= 0
    assert 0 <= result.mape_pct < 100
    assert result.status in ("PASS", "FAIL")


def test_empty_raises(tmp_path) -> None:
    with pytest.raises(LcaAccuracyError):
        LcaAccuracyService(pd.DataFrame({"timestamp": []}), tmp_path)


def test_missing_forecast_raises(tmp_path) -> None:
    # 缺失日前预测列应报错（不得回退到实测值当输入）
    unified = pd.DataFrame({
        "timestamp": pd.date_range("2024-08-01", periods=5, freq="1h", tz="UTC"),
        "intensity_actual": [200.0] * 5,
        "green_ratio": [0.0] * 5,
    })
    with pytest.raises(LcaAccuracyError):
        LcaAccuracyService(unified, tmp_path)


def test_lca_compute() -> None:
    # 用 calibrate_trans_loss=False 回退到物理经验值（5% 线损），便于断言
    unified = pd.DataFrame({
        "timestamp": pd.date_range("2024-08-01", periods=1, freq="1h", tz="UTC"),
        "intensity_actual": [200.0],
        "intensity_forecast": [200.0],
        "green_ratio": [0.0],
    })
    service = LcaAccuracyService(unified, tmp_path := __import__("tempfile").mkdtemp(), calibrate_trans_loss=False)
    row = pd.Series({"intensity_forecast": 200.0, "green_ratio": 0.0})
    result = service.lca_compute(row)
    assert result["gen_ci"] == 200.0
    assert result["trans_ci"] == 10.0  # 5%线损
    assert result["total_lca_ci"] == 210.0


def test_mape() -> None:
    actual = np.array([100.0, 200.0])
    predicted = np.array([110.0, 190.0])
    # (10/100 + 10/200)/2 = 7.5%
    assert LcaAccuracyService.mape(actual, predicted) == pytest.approx(7.5)
