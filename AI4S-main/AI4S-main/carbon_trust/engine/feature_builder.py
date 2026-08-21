"""Feature Engineering for UK Hybrid Carbon Intensity Model.

Builds feature vectors for the statistical correction layer (XGBoost).
Features include:
  - Weather: wind speed, direction, irradiance, temperature, pressure, humidity, cloud
  - Temporal: hour (sin/cos), day_of_week, month, season
  - Physical model outputs: predicted wind/solar gen, predicted CI, green ratio
  - Lag features: CI at t-1, t-2 (autocorrelation capture)
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    """Build feature matrix for statistical correction model.

    Args:
        df: DataFrame with physical model outputs from run_physical_model()

    Returns:
        DataFrame with features and target columns ready for XGBoost training
    """
    feat = pd.DataFrame(index=df.index)

    # ---- Weather Features ----
    weather_map = {
        "WS10M": "wind_speed_10m",
        "WS50M": "wind_speed_50m",
        "ALLSKY_SFC_SW_DWN": "solar_irradiance",
        "T2M": "temperature",
        "RH2M": "humidity",
        "PS": "pressure",
        "CLOUD_AMT": "cloud_cover",
    }
    for src, dst in weather_map.items():
        if src in df.columns:
            feat[dst] = df[src]

    # Wind direction: sin/cos encoding (circular variable)
    if "WD10M" in df.columns:
        wd_rad = np.deg2rad(df["WD10M"])
        feat["wind_dir_sin"] = np.sin(wd_rad)
        feat["wind_dir_cos"] = np.cos(wd_rad)

    # Wind speed ratio (50m / 10m) — indicator of boundary layer stability
    if "WS50M" in df.columns and "WS10M" in df.columns:
        feat["wind_shear_ratio"] = df["WS50M"] / df["WS10M"].replace(0, np.nan)
        feat["wind_shear_ratio"] = feat["wind_shear_ratio"].clip(0.5, 3.0)

    # Clear-sky ratio — indicator of cloud cover impact on solar
    if "CLRSKY_SFC_SW_DWN" in df.columns and "ALLSKY_SFC_SW_DWN" in df.columns:
        denom = df["CLRSKY_SFC_SW_DWN"].replace(0, np.nan)
        ratio = (df["ALLSKY_SFC_SW_DWN"] / denom).clip(0, 1.5)
        feat["clear_sky_ratio"] = ratio.fillna(1.0)

    if "hour" in df.columns:
        hour_rad = 2 * np.pi * df["hour"] / 24.0
        feat["hour_sin"] = np.sin(hour_rad)
        feat["hour_cos"] = np.cos(hour_rad)

    if "day_of_week" in df.columns:
        dow_rad = 2 * np.pi * df["day_of_week"] / 7.0
        feat["dow_sin"] = np.sin(dow_rad)
        feat["dow_cos"] = np.cos(dow_rad)

    if "month" in df.columns:
        month_rad = 2 * np.pi * df["month"] / 12.0
        feat["month_sin"] = np.sin(month_rad)
        feat["month_cos"] = np.cos(month_rad)

    if "season" in df.columns:
        for s in ["winter", "spring", "summer", "autumn"]:
            feat[f"is_{s}"] = (df["season"] == s).astype(int)

    if "wind_gen_mw" in df.columns:
        feat["phys_wind_gen"] = df["wind_gen_mw"]

    if "solar_gen_mw" in df.columns:
        feat["phys_solar_gen"] = df["solar_gen_mw"]

    if "ci_physical" in df.columns:
        feat["phys_ci"] = df["ci_physical"]

    if "wind_gen_mw" in df.columns and "solar_gen_mw" in df.columns:
        total_demand_mw = 33000
        feat["phys_renewable_pct"] = (
            (df["wind_gen_mw"] + df["solar_gen_mw"]) / total_demand_mw * 100
        ).clip(0, 80)

    if "ci_actual" in df.columns:
        feat["ci_lag1"] = df["ci_actual"].shift(1)
        feat["ci_lag2"] = df["ci_actual"].shift(2)
        feat["ci_lag48"] = df["ci_actual"].shift(48)
        feat["ci_rolling_6"] = df["ci_actual"].rolling(6, min_periods=1).mean()
        feat["ci_rolling_24"] = df["ci_actual"].rolling(24, min_periods=1).mean()

    if "ci_actual" in df.columns and "ci_physical" in df.columns:
        feat["target_residual"] = df["ci_actual"] - df["ci_physical"]
        feat["target_direct"] = df["ci_actual"]

    if "renewable_pct" in df.columns:
        feat["actual_renewable_pct"] = df["renewable_pct"]

    if "fossil_pct" in df.columns:
        feat["actual_fossil_pct"] = df["fossil_pct"]

    n_before = len(feat)
    if "target_residual" in feat.columns:
        feat = feat.dropna(subset=["target_residual"])
    n_after = len(feat)
    if n_before != n_after:
        logger.info("Dropped %d rows with NaN target (%d → %d)", n_before - n_after, n_before, n_after)

    logger.info("Feature matrix: %d samples × %d features", len(feat), len(feat.columns))

    return feat


MULTI_POINT_WS10_COLS = ["fcst_WS10M_humber", "fcst_WS10M_highlands", "fcst_WS10M_wales"]
MULTI_POINT_WS100_COLS = ["fcst_WS100M_humber", "fcst_WS100M_highlands", "fcst_WS100M_wales"]


def build_forward_features(
    target_feat: pd.DataFrame,
    ci_actual: pd.Series,
    *,
    target_direct: pd.Series | None = None,
    origin_timestamp: pd.Series | None = None,
    target_timestamp: pd.Series | None = None,
    phys_ci_now: pd.Series | None = None,
) -> pd.DataFrame:
    """Build leakage-safe forward features from target-weather features and T0-known CI state."""
    out = target_feat.copy()
    if "phys_ci" not in out.columns and "ci_physical" in out.columns:
        out["phys_ci"] = out["ci_physical"]
    ci = pd.Series(ci_actual, copy=False).astype(float)

    # Multi-point wind: cheap grid-wide proxy from already-available regional forecast columns.
    present10 = [c for c in MULTI_POINT_WS10_COLS if c in out.columns]
    if present10:
        multi10 = out[present10].astype(float)
        out["wind10_multi_mean"] = multi10.mean(axis=1)
        out["wind10_multi_spread"] = multi10.max(axis=1) - multi10.min(axis=1)

    present100 = [c for c in MULTI_POINT_WS100_COLS if c in out.columns]
    if present100:
        multi100 = out[present100].astype(float)
        out["wind100_multi_mean"] = multi100.mean(axis=1)
        out["wind100_multi_spread"] = multi100.max(axis=1) - multi100.min(axis=1)

    out["ci_now"] = ci
    out["ci_prev_30m"] = ci.shift(1)
    out["ci_prev_1h"] = ci.shift(2)
    out["ci_same_time_yday"] = ci.shift(48)
    out["ci_roll_3h"] = ci.rolling(6, min_periods=1).mean()
    out["ci_roll_12h"] = ci.rolling(24, min_periods=1).mean()

    if phys_ci_now is not None:
        phys_now = pd.Series(phys_ci_now, copy=False).astype(float)
        out["residual_now"] = ci - phys_now
        out["residual_prev_30m"] = out["residual_now"].shift(1)
        out["residual_prev_1h"] = out["residual_now"].shift(2)
        out["residual_roll_3h"] = out["residual_now"].rolling(6, min_periods=1).mean()
    elif "phys_ci" in out.columns:
        out["residual_now"] = ci - out["phys_ci"]
        out["residual_prev_30m"] = out["residual_now"].shift(1)
        out["residual_prev_1h"] = out["residual_now"].shift(2)
        out["residual_roll_3h"] = out["residual_now"].rolling(6, min_periods=1).mean()

    if "phys_ci" in out.columns:
        out["phys_ci_x_ci_now"] = out["phys_ci"] * out["ci_now"]
        out["phys_ci_x_residual_now"] = out["phys_ci"] * out.get("residual_now", 0.0)

    if "wind_speed_10m" in out.columns and "phys_ci" in out.columns:
        out["wind10_x_phys_ci"] = out["wind_speed_10m"] * out["phys_ci"]
    if "solar_irradiance" in out.columns and "phys_ci" in out.columns:
        out["solar_x_phys_ci"] = out["solar_irradiance"] * out["phys_ci"]

    if origin_timestamp is not None:
        out["origin_timestamp"] = pd.Series(origin_timestamp, copy=False)
    if target_timestamp is not None:
        out["target_timestamp"] = pd.Series(target_timestamp, copy=False)
    if target_direct is not None:
        td = pd.Series(target_direct, copy=False).astype(float)
        out["target_direct"] = td
        if "phys_ci" in out.columns:
            out["target_residual"] = td - out["phys_ci"]

    return out
