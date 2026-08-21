from __future__ import annotations

import numpy as np
import pandas as pd

from carbon_trust.engine.feature_builder import build_features, build_forward_features
from carbon_trust.engine.uk_physical_models import run_physical_model


HORIZON_STEPS = 2


def _season_from_month(month: pd.Series) -> pd.Series:
    return month.map({12: "winter", 1: "winter", 2: "winter",
                      3: "spring", 4: "spring", 5: "spring",
                      6: "summer", 7: "summer", 8: "summer",
                      9: "autumn", 10: "autumn", 11: "autumn"})


def _build_base_df(n: int = 12) -> pd.DataFrame:
    ts = pd.date_range("2024-01-01", periods=n, freq="30min", tz="UTC")
    df = pd.DataFrame({
        "timestamp": ts,
        "WS10M": np.linspace(4.0, 9.0, n),
        "WS50M": np.linspace(6.0, 12.0, n),
        "ALLSKY_SFC_SW_DWN": np.linspace(0.0, 300.0, n),
        "CLRSKY_SFC_SW_DWN": np.linspace(0.0, 400.0, n),
        "T2M": np.linspace(5.0, 8.0, n),
        "RH2M": np.linspace(70.0, 75.0, n),
        "PS": np.linspace(100.0, 101.0, n),
        "CLOUD_AMT": np.linspace(20.0, 60.0, n),
        "hour": ts.hour,
        "month": ts.month,
        "day_of_week": ts.dayofweek,
        "season": _season_from_month(pd.Series(ts.month)),
        "ci_actual": np.linspace(120.0, 150.0, n),
        "fcst_WS10M": np.linspace(4.5, 9.5, n),
        "fcst_WS80M": np.linspace(7.0, 13.0, n),
        "fcst_ALLSKY_SFC_SW_DWN": np.linspace(10.0, 310.0, n),
        "fcst_T2M": np.linspace(5.5, 8.5, n),
        "fcst_RH2M": np.linspace(69.0, 74.0, n),
        "fcst_PS": np.linspace(100.1, 101.1, n),
        "fcst_CLOUD_AMT": np.linspace(22.0, 62.0, n),
    })
    return df


def _build_forward_frame(df: pd.DataFrame) -> pd.DataFrame:
    future = pd.DataFrame({
        "timestamp": df["timestamp"],
        "WS10M": df["fcst_WS10M"],
        "WS50M": df["fcst_WS80M"] * (50.0 / 80.0) ** 0.14,
        "ALLSKY_SFC_SW_DWN": df["fcst_ALLSKY_SFC_SW_DWN"],
        "CLRSKY_SFC_SW_DWN": df["CLRSKY_SFC_SW_DWN"],
        "T2M": df["fcst_T2M"],
        "RH2M": df["fcst_RH2M"],
        "PS": df["fcst_PS"],
        "CLOUD_AMT": df["fcst_CLOUD_AMT"],
        "hour": df["hour"],
        "month": df["month"],
        "day_of_week": df["day_of_week"],
        "season": df["season"],
    })
    future = run_physical_model(future)
    feat = build_features(future)
    feat["timestamp"] = df["timestamp"].values
    return feat


def _features_at_origin(df: pd.DataFrame, origin_idx: int) -> pd.Series:
    future = _build_forward_frame(df)
    target = future.shift(-HORIZON_STEPS)
    feat = build_forward_features(
        target,
        df["ci_actual"],
        target_direct=df["ci_actual"].shift(-HORIZON_STEPS),
        origin_timestamp=df["timestamp"],
        target_timestamp=df["timestamp"].shift(-HORIZON_STEPS),
        phys_ci_now=future.get("ci_physical"),
    )
    cols = [c for c in feat.columns if c not in {"timestamp", "origin_timestamp", "target_timestamp", "target_direct", "target_residual"}]
    return feat.loc[origin_idx, cols]


def test_forward_features_ignore_post_origin_nonforecast_values():
    df = _build_base_df()
    origin_idx = 5
    real = _features_at_origin(df, origin_idx)

    corrupted = df.copy()
    mask = np.arange(len(df)) > origin_idx
    kill_cols = [
        "WS10M", "WS50M", "ALLSKY_SFC_SW_DWN", "T2M", "RH2M", "PS", "CLOUD_AMT", "ci_actual"
    ]
    for col in kill_cols:
        corrupted.loc[mask, col] = np.nan
    corr = _features_at_origin(corrupted, origin_idx)

    assert np.allclose(real.to_numpy(float), corr.to_numpy(float), equal_nan=True)


def test_forward_features_do_react_to_post_origin_forecast_changes():
    df = _build_base_df()
    origin_idx = 5
    real = _features_at_origin(df, origin_idx)

    corrupted = df.copy()
    mask = np.arange(len(df)) > origin_idx
    for col in [c for c in df.columns if c.startswith("fcst_")]:
        corrupted.loc[mask, col] = corrupted.loc[mask, col] * 1.5
    corr = _features_at_origin(corrupted, origin_idx)

    assert not np.allclose(real.to_numpy(float), corr.to_numpy(float), equal_nan=True)
