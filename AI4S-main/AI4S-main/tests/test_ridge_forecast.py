"""carbon_trust.engine.ridge_forecast 单元测试。"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from carbon_trust.engine.ridge_forecast import (
    ModelError,
    NumpyRidgeModel,
    select_features,
    train_and_evaluate,
)


def _make_unified(n: int = 50) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    idx = pd.date_range("2024-08-01", periods=n, freq="30min", tz="UTC")
    renewable_pct = rng.uniform(10, 60, n)
    hour_sin = np.sin(2 * np.pi * np.arange(n) / 48)
    actual = 200 + 100 * np.sin(hour_sin * 3) - renewable_pct * 1.5 + rng.normal(0, 5, n)
    return pd.DataFrame({
        "timestamp": idx,
        "intensity_actual": actual,
        "intensity_forecast": actual + rng.normal(0, 8, n),
        "hour_sin": hour_sin,
        "hour_cos": np.cos(hour_sin),
        "dow_sin": np.sin(np.arange(n)),
        "dow_cos": np.cos(np.arange(n)),
        "T2M": rng.normal(15, 5, n),
        "WS10M": rng.uniform(0, 10, n),
        "ALLSKY_SFC_SW_DWN": rng.uniform(0, 800, n),
        "RH2M": rng.uniform(30, 90, n),
        "PS": rng.uniform(990, 1030, n),
        "CLOUD_AMT": rng.uniform(0, 100, n),
        "renewable_pct": renewable_pct,
    })


def test_fit_predict_roundtrip(tmp_path) -> None:
    unified = _make_unified()
    model = NumpyRidgeModel(alpha=1.0)
    columns = select_features(unified)
    model.fit(unified, unified["intensity_actual"], columns)
    preds = model.predict(unified)
    assert preds.shape == (len(unified),)
    assert np.isfinite(preds).all()


def test_save_load_roundtrip(tmp_path) -> None:
    unified = _make_unified()
    model, _ = train_and_evaluate(unified)
    path = tmp_path / "model.pkl"
    model.save(path)
    loaded = NumpyRidgeModel.load(path)
    preds_before = model.predict(unified)
    preds_after = loaded.predict(unified)
    np.testing.assert_allclose(preds_before, preds_after)


def test_train_and_evaluate_reports_metrics() -> None:
    unified = _make_unified()
    model, metrics = train_and_evaluate(unified)
    assert metrics["n"] > 0
    assert "mae" in metrics and "rmse" in metrics and "r2" in metrics
    assert metrics["train_rows"] > 0 and metrics["test_rows"] > 0


def test_predict_before_fit_raises() -> None:
    model = NumpyRidgeModel()
    with pytest.raises(ModelError):
        model.predict(_make_unified())


def test_fit_empty_columns_raises() -> None:
    model = NumpyRidgeModel()
    with pytest.raises(ModelError):
        model.fit(_make_unified(), pd.Series([1.0]), [])
