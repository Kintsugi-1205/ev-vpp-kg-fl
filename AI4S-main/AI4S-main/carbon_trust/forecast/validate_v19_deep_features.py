#!/usr/bin/env python3
"""v19: Deep feature engineering from existing data.

Key new feature groups:
  1. CI multi-scale rolling stats (1h/6h/12h/24h/48h mean/std/min/max)
  2. CI velocity & acceleration (rate of change at multiple scales)
  3. CI regime features (z-score vs 7d normal, percentile)
  4. NESO forecast skill (lagged forecast error)
  5. Grid demand dynamics (total_mw trends, fossil_share change rate)
  6. Extended same-hour patterns (1d/2d/3d/5d/7d)
  7. Grid regime features (fossil share vs 7d average)

All features use proper h_steps lag to prevent data leakage.
Walk-forward validation across 3 windows.
"""

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import lightgbm as lgb
import catboost as cb
import xgboost as xgb
from sklearn.linear_model import Ridge
from sklearn.model_selection import TimeSeriesSplit

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from carbon_trust.forecast.validate_24h import metrics
from carbon_trust.forecast.validate_v11_production import (
    build_wind_bias_map,
    apply_wind_bias_correction,
)
from carbon_trust.engine.uk_physical_models import (
    extrapolate_wind_speed,
    wind_power_curve,
    estimate_solar_generation_mw,
    NESO_DIRECT_CEF,
    UK_WIND_CAPACITY_MW,
    UK_SOLAR_CAPACITY_MW,
)

HORIZONS = [
    ("1h", 2), ("6h", 12), ("12h", 24), ("24h", 48),
    ("2d", 96), ("3d", 144), ("5d", 240), ("7d", 336),
]

WF_WINDOWS = [
    ("2023-spring", "2022-06-01", "2023-05-31", "2023-06-01", "2023-06-30"),
    ("2023-summer", "2023-01-01", "2023-07-31", "2023-08-01", "2023-08-31"),
    ("2024-winter", "2023-06-01", "2024-05-31", "2024-06-01", "2024-06-30"),
]

UK_TYPICAL_DEMAND_GW = 30.0
UK_TIDAL_CAPACITY_MW = 30.0
M2_TIDAL_PERIOD_HOURS = 12.42
REGION_WEIGHTS = {"humber": 0.40, "highlands": 0.35, "wales": 0.25}
WEATHER_OFFSETS = {"m3h": 6, "m6h": 12, "m12h": 24, "p3h": -6, "p6h": -12}
RESIDUAL_FUEL_MIX = {
    "gas": 0.50, "nuclear": 0.22, "biomass": 0.07,
    "hydro": 0.03, "imports": 0.06, "coal": 0.03, "other": 0.09,
}

GRID_MW_COLS = [
    "grid_gas_mw", "grid_coal_mw", "grid_nuclear_mw",
    "grid_wind_mw", "grid_solar_mw", "grid_hydro_mw",
    "grid_imports_mw", "grid_biomass_mw", "grid_total_mw",
    "grid_storage_mw",
]
GRID_AGG_COLS = [
    "grid_low_carbon_mw", "grid_zero_carbon_mw", "grid_fossil_mw",
    "grid_low_carbon_pct", "grid_zero_carbon_pct",
]
GRID_ALL_COLS = GRID_MW_COLS + GRID_AGG_COLS

SHORT_H = 24
MEDIUM_H = 96


# ---------------------------------------------------------------------------
# Physical models
# ---------------------------------------------------------------------------
def compute_tidal_signal(timestamps):
    ts = pd.DatetimeIndex(timestamps)
    hours = ts.astype(np.int64) / 1e9 / 3600.0
    phase = 2 * np.pi * hours / M2_TIDAL_PERIOD_HOURS
    tidal = 0.5 * (1 + np.cos(phase))
    phase_s2 = 2 * np.pi * hours / 12.0
    tidal = 0.7 * tidal + 0.3 * 0.5 * (1 + np.cos(phase_s2))
    return np.clip(tidal, 0, 1)


def estimate_demand_mw(temperature, hour):
    temp = np.asarray(temperature, dtype=np.float64)
    hr = np.asarray(hour, dtype=np.float64)
    base = (0.70 + 0.15 * np.sin(2 * np.pi * (hr - 5) / 24)
            + 0.10 * np.sin(2 * np.pi * (hr - 5) / 12))
    base_mw = base * UK_TYPICAL_DEMAND_GW * 1000.0
    heating = np.where(temp < 15.0, (15.0 - temp) * 300.0, 0.0)
    cooling = np.where(temp > 22.0, (temp - 22.0) * 200.0, 0.0)
    return base_mw + heating + cooling


# ---------------------------------------------------------------------------
# Feature engineering (v19: deep temporal features)
# ---------------------------------------------------------------------------
def build_all_features(df, h_steps):
    dff = df.copy()
    all_cols = []
    groups = {
        "physical": [], "weather": [], "mp_weather": [],
        "calendar": [], "ci_obs": [], "fuel": [], "grid": [],
        "grid_pattern": [], "grid_recent": [], "interaction": [],
        "ci_rolling": [], "ci_velocity": [], "ci_regime": [],
        "neso_skill": [], "grid_dynamics": [],
    }
    ci = dff["ci_actual"].values.astype(float)
    n = len(dff)

    fcst_ws100m = dff["fcst_WS100M"].values.astype(float) if "fcst_WS100M" in dff.columns else np.full(n, np.nan)
    fcst_ws10m = dff["fcst_WS10M"].values.astype(float) if "fcst_WS10M" in dff.columns else np.full(n, np.nan)
    fcst_t2m = dff["fcst_T2M"].values.astype(float) if "fcst_T2M" in dff.columns else np.full(n, 10.0)
    fcst_irr = dff["fcst_ALLSKY_SFC_SW_DWN"].values.astype(float) if "fcst_ALLSKY_SFC_SW_DWN" in dff.columns else np.zeros(n)
    ws_hub = np.where(np.isfinite(fcst_ws100m), fcst_ws100m,
                      extrapolate_wind_speed(np.nan_to_num(fcst_ws10m, nan=5.0)))

    # --- Physical models (same as v18) ---
    dff["phys_wind_gen_mw"] = wind_power_curve(ws_hub) * UK_WIND_CAPACITY_MW * 0.93
    all_cols.append("phys_wind_gen_mw"); groups["physical"].append("phys_wind_gen_mw")

    for region, weight in REGION_WEIGHTS.items():
        ws_col = f"fcst_WS100M_{region}"
        if ws_col in dff.columns:
            ws = dff[ws_col].values.astype(float)
            cf = np.where(np.isfinite(ws), wind_power_curve(ws), np.nan)
            dff[f"phys_wind_{region}_mw"] = cf * UK_WIND_CAPACITY_MW * weight * 0.93
            all_cols.append(f"phys_wind_{region}_mw")
            groups["physical"].append(f"phys_wind_{region}_mw")

    all_weights = {"edinburgh": 0.15, "humber": 0.40, "highlands": 0.30, "wales": 0.15}
    ws_regions = {"edinburgh": ws_hub}
    for region in REGION_WEIGHTS:
        col = f"fcst_WS100M_{region}"
        if col in dff.columns:
            ws_regions[region] = dff[col].values.astype(float)
    ws_w = np.zeros(n)
    w_sum = 0.0
    for rname, w in all_weights.items():
        if rname in ws_regions:
            v = np.isfinite(ws_regions[rname])
            ws_w[v] += w * ws_regions[rname][v]
            w_sum += w
    if w_sum > 0:
        dff["phys_ws_uk"] = ws_w / w_sum
        dff["phys_wind_uk_mw"] = wind_power_curve(ws_w / w_sum) * UK_WIND_CAPACITY_MW * 0.93
        all_cols += ["phys_ws_uk", "phys_wind_uk_mw"]
        groups["physical"] += ["phys_ws_uk", "phys_wind_uk_mw"]

    dff["phys_solar_mw"] = estimate_solar_generation_mw(
        np.nan_to_num(fcst_irr, nan=0.0), np.nan_to_num(fcst_t2m, nan=10.0))
    all_cols.append("phys_solar_mw"); groups["physical"].append("phys_solar_mw")

    pv_eff = np.clip(1.0 + (-0.004) * (np.nan_to_num(fcst_t2m, nan=10.0) - 25.0), 0.5, 1.1)
    dff["phys_pv_eff"] = pv_eff
    all_cols.append("phys_pv_eff"); groups["physical"].append("phys_pv_eff")

    total_ren = dff["phys_wind_gen_mw"].values + dff["phys_solar_mw"].values
    dff["phys_tidal_mw"] = compute_tidal_signal(dff["timestamp"].values) * UK_TIDAL_CAPACITY_MW
    total_ren += dff["phys_tidal_mw"].values
    all_cols.append("phys_tidal_mw"); groups["physical"].append("phys_tidal_mw")

    hour = dff["hour"].values if "hour" in dff.columns else np.zeros(n)
    dff["phys_demand_mw"] = estimate_demand_mw(np.nan_to_num(fcst_t2m, nan=10.0), hour)
    all_cols.append("phys_demand_mw"); groups["physical"].append("phys_demand_mw")

    demand = np.maximum(dff["phys_demand_mw"].values, 1000.0)
    dff["phys_renew_share"] = np.clip(total_ren / demand * 100, 0, 80)
    dff["phys_net_demand"] = np.maximum(demand - total_ren, 0)
    all_cols += ["phys_renew_share", "phys_net_demand"]
    groups["physical"] += ["phys_renew_share", "phys_net_demand"]

    residual_pct = 100.0 - dff["phys_renew_share"].values
    ci_phys = np.zeros(n)
    for fuel, share in RESIDUAL_FUEL_MIX.items():
        ci_phys += residual_pct * share * NESO_DIRECT_CEF.get(fuel, 0.0) / 100.0
    dff["ci_physical"] = np.clip(ci_phys, 0, 800)
    all_cols.append("ci_physical"); groups["physical"].append("ci_physical")

    # --- Interaction features ---
    dff["ix_wind_solar"] = dff["phys_wind_gen_mw"].values * dff["phys_solar_mw"].values / 1e6
    dff["ix_net_demand_ratio"] = dff["phys_net_demand"].values / demand
    dff["ix_wind_demand"] = dff["phys_wind_gen_mw"].values / demand
    irr_clean = np.nan_to_num(fcst_irr, nan=0.0)
    dff["ix_solar_potential"] = irr_clean * pv_eff
    ws_clean = np.nan_to_num(ws_hub, nan=5.0)
    dff["ix_ws_cubed"] = ws_clean ** 3 / 1000.0
    all_cols += ["ix_wind_solar", "ix_net_demand_ratio", "ix_wind_demand",
                 "ix_solar_potential", "ix_ws_cubed"]
    groups["interaction"] += ["ix_wind_solar", "ix_net_demand_ratio", "ix_wind_demand",
                              "ix_solar_potential", "ix_ws_cubed"]

    # --- Raw weather ---
    weather_cols = ["fcst_T2M", "fcst_RH2M", "fcst_PS", "fcst_WS10M", "fcst_WS80M",
                    "fcst_WS100M", "fcst_CLOUD_AMT", "fcst_ALLSKY_SFC_SW_DWN", "fcst_DIRECT_RAD"]
    for c in weather_cols:
        if c in dff.columns:
            all_cols.append(c); groups["weather"].append(c)

    # --- Multi-point temporal weather ---
    mp_vars = ["fcst_WS100M", "fcst_ALLSKY_SFC_SW_DWN", "fcst_T2M", "fcst_CLOUD_AMT"]
    for var in mp_vars:
        if var not in dff.columns:
            continue
        vals = dff[var].values.astype(float)
        for oname, orows in WEATHER_OFFSETS.items():
            col = f"{var}_{oname}"
            shifted = np.roll(vals, orows)
            if orows > 0: shifted[:orows] = np.nan
            else: shifted[orows:] = np.nan
            dff[col] = shifted
            all_cols.append(col); groups["mp_weather"].append(col)

        if var == "fcst_WS100M":
            v6 = np.roll(vals, 12); v6[:12] = np.nan
            v12 = np.roll(vals, 24); v12[:24] = np.nan
            dff["ws_trend_6h"] = np.where(np.isfinite(vals) & np.isfinite(v6), vals - v6, 0.0)
            dff["ws_trend_12h"] = np.where(np.isfinite(vals) & np.isfinite(v12), vals - v12, 0.0)
            all_cols += ["ws_trend_6h", "ws_trend_12h"]
            groups["mp_weather"] += ["ws_trend_6h", "ws_trend_12h"]
        elif var == "fcst_ALLSKY_SFC_SW_DWN":
            v3 = np.roll(vals, 6); v3[:6] = np.nan
            dff["irr_trend_3h"] = np.where(np.isfinite(vals) & np.isfinite(v3), vals - v3, 0.0)
            all_cols.append("irr_trend_3h"); groups["mp_weather"].append("irr_trend_3h")
        elif var == "fcst_T2M":
            v6 = np.roll(vals, 12); v6[:12] = np.nan
            dff["temp_trend_6h"] = np.where(np.isfinite(vals) & np.isfinite(v6), vals - v6, 0.0)
            all_cols.append("temp_trend_6h"); groups["mp_weather"].append("temp_trend_6h")

    # --- Calendar ---
    for col in ["hour", "month", "day_of_week"]:
        if col in dff.columns:
            all_cols.append(col); groups["calendar"].append(col)
    dff["hour_sin"] = np.sin(2 * np.pi * hour / 24)
    dff["hour_cos"] = np.cos(2 * np.pi * hour / 24)
    month = dff["month"].values if "month" in dff.columns else np.zeros(n)
    dff["month_sin"] = np.sin(2 * np.pi * month / 12)
    dff["month_cos"] = np.cos(2 * np.pi * month / 12)
    all_cols += ["hour_sin", "hour_cos", "month_sin", "month_cos"]
    groups["calendar"] += ["hour_sin", "hour_cos", "month_sin", "month_cos"]
    if "day_of_week" in dff.columns:
        dff["is_weekend"] = (dff["day_of_week"].values >= 5).astype(float)
        all_cols.append("is_weekend"); groups["calendar"].append("is_weekend")

    # --- CI observation stream ---
    for lag in [1, 2, 4, 8, 24, 48]:
        col = f"ci_lag{lag}"
        shift = lag + h_steps
        vals = np.empty(n, dtype=float)
        vals[:shift] = np.nan
        if shift < n: vals[shift:] = ci[:-shift]
        dff[col] = vals
        all_cols.append(col); groups["ci_obs"].append(col)

    for window in [12, 48]:
        col = f"ci_rmean{window}"
        rolled = pd.Series(ci).rolling(window, min_periods=1).mean().values
        shifted = np.empty(n, dtype=float)
        shifted[:h_steps] = np.nan
        if h_steps < n: shifted[h_steps:] = rolled[:-h_steps]
        dff[col] = shifted
        all_cols.append(col); groups["ci_obs"].append(col)

    # Extended same-hour patterns (1d/2d/3d/5d/7d)
    for period_name, period_steps in [("1d", 48), ("2d", 96), ("3d", 144), ("5d", 240), ("7d", 336)]:
        col = f"ci_same_hour_{period_name}"
        total_shift = period_steps + h_steps
        vals = np.empty(n, dtype=float)
        vals[:] = np.nan
        if total_shift < n: vals[total_shift:] = ci[:-total_shift]
        dff[col] = vals
        all_cols.append(col); groups["ci_obs"].append(col)

    # ===== v19 NEW: CI multi-scale rolling stats =====
    ci_series = pd.Series(ci)
    for win_name, win_steps in [("1h", 2), ("6h", 12), ("12h", 24), ("24h", 48), ("48h", 96)]:
        rolled = ci_series.rolling(win_steps, min_periods=max(1, win_steps // 2))
        rmean = rolled.mean().values
        rstd = rolled.std().values
        rmin = rolled.min().values
        rmax = rolled.max().values

        # Shift by h_steps to avoid leakage
        for stat_name, stat_vals in [("mean", rmean), ("std", rstd), ("min", rmin), ("max", rmax)]:
            col = f"ci_r{stat_name}_{win_name}"
            shifted = np.empty(n, dtype=float)
            shifted[:h_steps] = np.nan
            if h_steps < n: shifted[h_steps:] = stat_vals[:-h_steps]
            dff[col] = shifted
            all_cols.append(col); groups["ci_rolling"].append(col)

    # ===== v19 NEW: CI velocity (rate of change) =====
    for delta_name, delta_steps in [("1h", 2), ("6h", 12), ("12h", 24), ("24h", 48)]:
        col = f"ci_vel_{delta_name}"
        total_shift = delta_steps + h_steps
        vel = np.empty(n, dtype=float)
        vel[:] = np.nan
        if total_shift < n:
            vel[total_shift:] = ci[:-total_shift] - ci[:n - total_shift] if total_shift <= n else np.nan
            # ci at T vs ci at T-delta, both known at prediction time
            # Actually: ci[total_shift:] = ci at (i-delta-h_steps), ci[:n-total_shift] = ci at (i-h_steps)
            # velocity = ci(T-h_steps) - ci(T-h_steps-delta) — both available at T
            pass
        # Simpler: velocity = ci_lag1 - ci_lag{delta+1}
        ci_at_T = np.empty(n, dtype=float)
        ci_at_T[:h_steps] = np.nan
        if h_steps < n: ci_at_T[h_steps:] = ci[:-h_steps]

        ci_at_T_delta = np.empty(n, dtype=float)
        total = delta_steps + h_steps
        ci_at_T_delta[:] = np.nan
        if total < n: ci_at_T_delta[total:] = ci[:-total]

        dff[col] = np.where(np.isfinite(ci_at_T) & np.isfinite(ci_at_T_delta),
                           ci_at_T - ci_at_T_delta, np.nan)
        all_cols.append(col); groups["ci_velocity"].append(col)

    # ===== v19 NEW: CI regime (z-score vs 7d window) =====
    ci_rmean_7d = ci_series.rolling(336, min_periods=48).mean().values
    ci_rstd_7d = ci_series.rolling(336, min_periods=48).std().values
    # Shift by h_steps
    rmean_shifted = np.empty(n, dtype=float)
    rstd_shifted = np.empty(n, dtype=float)
    rmean_shifted[:h_steps] = np.nan
    rstd_shifted[:h_steps] = np.nan
    if h_steps < n:
        rmean_shifted[h_steps:] = ci_rmean_7d[:-h_steps]
        rstd_shifted[h_steps:] = ci_rstd_7d[:-h_steps]

    ci_at_T = np.empty(n, dtype=float)
    ci_at_T[:h_steps] = np.nan
    if h_steps < n: ci_at_T[h_steps:] = ci[:-h_steps]

    dff["ci_zscore_7d"] = np.where(
        (np.isfinite(ci_at_T)) & (np.isfinite(rmean_shifted)) & (rstd_shifted > 1),
        (ci_at_T - rmean_shifted) / rstd_shifted, np.nan)
    all_cols.append("ci_zscore_7d"); groups["ci_regime"].append("ci_zscore_7d")

    # CI percentile in 7d window (0-1 scale, where is current CI in recent range)
    ci_rmin_7d = ci_series.rolling(336, min_periods=48).min().values
    ci_rmax_7d = ci_series.rolling(336, min_periods=48).max().values
    rmin_shifted = np.empty(n, dtype=float)
    rmax_shifted = np.empty(n, dtype=float)
    rmin_shifted[:h_steps] = np.nan
    rmax_shifted[:h_steps] = np.nan
    if h_steps < n:
        rmin_shifted[h_steps:] = ci_rmin_7d[:-h_steps]
        rmax_shifted[h_steps:] = ci_rmax_7d[:-h_steps]

    dff["ci_pct_7d"] = np.where(
        (np.isfinite(ci_at_T)) & (np.isfinite(rmin_shifted)) & (np.isfinite(rmax_shifted))
        & ((rmax_shifted - rmin_shifted) > 1),
        (ci_at_T - rmin_shifted) / (rmax_shifted - rmin_shifted), np.nan)
    all_cols.append("ci_pct_7d"); groups["ci_regime"].append("ci_pct_7d")

    # ===== v19 NEW: NESO forecast skill (lagged error) =====
    if "intensity_forecast" in dff.columns:
        neso_fcst = dff["intensity_forecast"].values.astype(float)
        neso_error = np.where(np.isfinite(neso_fcst) & np.isfinite(ci), neso_fcst - ci, np.nan)
        neso_error_series = pd.Series(neso_error)

        # NESO error at T (known because both forecast and actual are known at T)
        for lag_name, lag_steps in [("1h", 2), ("6h", 12), ("24h", 48)]:
            col = f"neso_err_lag_{lag_name}"
            total_shift = lag_steps + h_steps
            vals = np.empty(n, dtype=float)
            vals[:] = np.nan
            if total_shift < n: vals[total_shift:] = neso_error[:-total_shift]
            dff[col] = vals
            all_cols.append(col); groups["neso_skill"].append(col)

        # Rolling mean NESO error (how biased has NESO been recently)
        for win in [12, 48]:
            col = f"neso_err_rmean_{win}"
            rolled = neso_error_series.rolling(win, min_periods=6).mean().values
            shifted = np.empty(n, dtype=float)
            shifted[:h_steps] = np.nan
            if h_steps < n: shifted[h_steps:] = rolled[:-h_steps]
            dff[col] = shifted
            all_cols.append(col); groups["neso_skill"].append(col)

    # --- Fuel mix lagged ---
    for col in ["fuel_gas", "fuel_wind", "fuel_solar", "renewable_pct", "fossil_pct"]:
        if col in dff.columns:
            dff[f"{col}_lag"] = dff[col].shift(h_steps)
            all_cols.append(f"{col}_lag")
            groups["fuel"].append(f"{col}_lag")

    # --- Grid dispatch features ---
    for col in GRID_ALL_COLS:
        if col not in df.columns:
            continue
        vals = df[col].values.astype(float)
        shifted = np.full(n, np.nan)
        if h_steps < n: shifted[h_steps:] = vals[:-h_steps]
        dff[f"{col}_hlag"] = shifted
        all_cols.append(f"{col}_hlag")
        groups["grid"].append(f"{col}_hlag")

    for col in ["grid_fossil_mw", "grid_gas_mw", "grid_zero_carbon_pct",
                "grid_wind_mw", "grid_solar_mw", "grid_total_mw"]:
        if col not in df.columns:
            continue
        vals = df[col].values.astype(float)
        total_shift = 48 + h_steps
        shifted = np.full(n, np.nan)
        if total_shift < n: shifted[total_shift:] = vals[:-total_shift]
        dff[f"{col}_1d"] = shifted
        all_cols.append(f"{col}_1d")
        groups["grid_pattern"].append(f"{col}_1d")

    for col in ["grid_fossil_mw", "grid_zero_carbon_pct", "grid_total_mw"]:
        if col not in df.columns:
            continue
        vals = df[col].values.astype(float)
        total_shift = 336 + h_steps
        shifted = np.full(n, np.nan)
        if total_shift < n: shifted[total_shift:] = vals[:-total_shift]
        dff[f"{col}_7d"] = shifted
        all_cols.append(f"{col}_7d")
        groups["grid_pattern"].append(f"{col}_7d")

    for col in ["grid_fossil_mw", "grid_gas_mw", "grid_zero_carbon_pct", "grid_total_mw"]:
        if col not in df.columns:
            continue
        vals = pd.Series(df[col].values.astype(float))
        dff[f"{col}_rmean24h"] = vals.rolling(48, min_periods=24).mean().shift(h_steps).values
        dff[f"{col}_rstd24h"] = vals.rolling(48, min_periods=24).std().shift(h_steps).values
        all_cols += [f"{col}_rmean24h", f"{col}_rstd24h"]
        groups["grid_recent"] += [f"{col}_rmean24h", f"{col}_rstd24h"]

    if "grid_wind_mw" in df.columns:
        gw = pd.Series(df["grid_wind_mw"].values.astype(float)).shift(h_steps).values
        pw = dff["phys_wind_gen_mw"].values
        with np.errstate(divide="ignore", invalid="ignore"):
            dff["grid_wind_vs_phys"] = np.where((np.isfinite(gw)) & (pw > 100), gw / pw, np.nan)
        all_cols.append("grid_wind_vs_phys"); groups["grid_recent"].append("grid_wind_vs_phys")

    if "grid_fossil_mw" in df.columns and "grid_total_mw" in df.columns:
        fossil = pd.Series(df["grid_fossil_mw"].values.astype(float)).shift(h_steps).values
        total = pd.Series(df["grid_total_mw"].values.astype(float)).shift(h_steps).values
        with np.errstate(divide="ignore", invalid="ignore"):
            dff["grid_fossil_share"] = np.where(
                (np.isfinite(fossil)) & (np.isfinite(total)) & (total > 0),
                fossil / total * 100, np.nan)
        all_cols.append("grid_fossil_share"); groups["grid_recent"].append("grid_fossil_share")

    # ===== v19 NEW: Grid dynamics (change rates) =====
    if "grid_total_mw" in df.columns:
        total_mw = df["grid_total_mw"].values.astype(float)
        total_series = pd.Series(total_mw)
        # Total demand change rate (6h)
        total_rmean6h = total_series.rolling(12, min_periods=6).mean().shift(h_steps).values
        total_rmean24h = total_series.rolling(48, min_periods=24).mean().shift(h_steps).values
        dff["grid_total_rmean6h"] = total_rmean6h
        dff["grid_total_rmean24h"] = total_rmean24h
        all_cols += ["grid_total_rmean6h", "grid_total_rmean24h"]
        groups["grid_dynamics"] += ["grid_total_rmean6h", "grid_total_rmean24h"]

    if "grid_zero_carbon_pct" in df.columns:
        zcp = df["grid_zero_carbon_pct"].values.astype(float)
        zcp_series = pd.Series(zcp)
        # Zero carbon trend (24h change in rolling mean)
        zcp_rmean = zcp_series.rolling(48, min_periods=24).mean().values
        zcp_rmean_shifted = np.empty(n, dtype=float)
        zcp_rmean_shifted[:h_steps] = np.nan
        if h_steps < n: zcp_rmean_shifted[h_steps:] = zcp_rmean[:-h_steps]

        zcp_rmean_1d_ago = np.empty(n, dtype=float)
        total_shift = 48 + h_steps
        zcp_rmean_1d_ago[:] = np.nan
        if total_shift < n: zcp_rmean_1d_ago[total_shift:] = zcp_rmean[:-total_shift]

        dff["grid_zcp_trend_1d"] = np.where(
            np.isfinite(zcp_rmean_shifted) & np.isfinite(zcp_rmean_1d_ago),
            zcp_rmean_shifted - zcp_rmean_1d_ago, np.nan)
        all_cols.append("grid_zcp_trend_1d"); groups["grid_dynamics"].append("grid_zcp_trend_1d")

        # Grid regime: current fossil share vs 7d average
        zcp_rmean_7d = zcp_series.rolling(336, min_periods=48).mean().values
        zcp_rmean_7d_shifted = np.empty(n, dtype=float)
        zcp_rmean_7d_shifted[:h_steps] = np.nan
        if h_steps < n: zcp_rmean_7d_shifted[h_steps:] = zcp_rmean_7d[:-h_steps]

        dff["grid_zcp_vs_7d"] = np.where(
            np.isfinite(zcp_rmean_shifted) & np.isfinite(zcp_rmean_7d_shifted),
            zcp_rmean_shifted - zcp_rmean_7d_shifted, np.nan)
        all_cols.append("grid_zcp_vs_7d"); groups["grid_dynamics"].append("grid_zcp_vs_7d")

    # Defragment DataFrame — prevents O(n²) column access from block splitting
    dff = dff.copy()

    return dff, all_cols, groups


def select_features(all_cols, groups, h_steps):
    selected = []
    selected += groups["physical"]
    selected += groups["calendar"]
    selected += groups["interaction"]
    selected += groups["weather"]

    if h_steps <= 96:
        selected += groups["mp_weather"]
    else:
        for c in groups["mp_weather"]:
            if "trend" in c:
                selected.append(c)

    # CI features - horizon dependent
    selected += [c for c in groups["ci_obs"] if "same_hour" in c]

    if h_steps <= SHORT_H:
        selected += groups["ci_obs"]
        selected += groups["ci_rolling"]
        selected += groups["ci_velocity"]
        selected += groups["ci_regime"]
        selected += groups["neso_skill"]
    elif h_steps <= MEDIUM_H:
        # Medium: keep rolling stats and regime, skip short lags
        selected += [c for c in groups["ci_obs"] if "lag" not in c or
                     any(f"lag{l}" in c for l in [24, 48])]
        selected += [c for c in groups["ci_obs"] if "rmean" in c]
        selected += groups["ci_rolling"]
        selected += groups["ci_regime"]
        selected += groups["neso_skill"]
    else:
        # Long: only same-hour patterns and regime
        selected += groups["ci_regime"]

    if SHORT_H < h_steps <= MEDIUM_H:
        selected += groups["fuel"]
    elif h_steps <= SHORT_H:
        for c in groups["fuel"]:
            if "renewable" in c or "fossil" in c:
                selected.append(c)

    if h_steps <= SHORT_H:
        selected += groups["grid"]
        selected += groups["grid_recent"]
        selected += groups["grid_dynamics"]
    elif h_steps <= MEDIUM_H:
        selected += groups["grid_pattern"]
        for c in groups["grid"]:
            if any(x in c for x in ["fossil", "zero_carbon", "total"]):
                selected.append(c)
        selected += groups["grid_dynamics"]
    else:
        selected += groups["grid_pattern"]

    seen = set()
    unique = []
    for c in selected:
        if c not in seen:
            seen.add(c)
            unique.append(c)
    return unique


def online_ema_no_leak(y_pred, y_actual, h_steps, alpha=0.50, pre_warm_bias=0.0):
    corrected = y_pred.copy()
    bias = pre_warm_bias
    for i in range(len(y_pred)):
        if np.isnan(y_pred[i]) or np.isnan(y_actual[i]):
            continue
        corrected[i] -= bias
        if i >= h_steps:
            j = i - h_steps
            if not np.isnan(y_pred[j]) and not np.isnan(y_actual[j]):
                bias = alpha * (y_pred[j] - y_actual[j]) + (1 - alpha) * bias
    return corrected


# ---------------------------------------------------------------------------
# Run single window
# ---------------------------------------------------------------------------
def run_window(df, train_mask, test_mask, window_name):
    train_idx = np.where(train_mask)[0]
    test_idx = np.where(test_mask)[0]
    tr = np.zeros(len(df), dtype=bool); tr[train_idx] = True
    te = np.zeros(len(df), dtype=bool); te[test_idx] = True

    bias_map = build_wind_bias_map(df, train_mask)
    df = apply_wind_bias_correction(df, bias_map)

    results = []

    for h_name, h_steps in HORIZONS:
        print(f"    [{h_name:>3s}] ", end="", flush=True)

        dff, all_cols, groups = build_all_features(df.copy(), h_steps)
        ml_cols = select_features(all_cols, groups, h_steps)
        ml_cols = [c for c in ml_cols if c in dff.columns]

        y_raw = dff["ci_actual"].values.astype(float)
        y_full = np.where(np.isfinite(y_raw), y_raw, np.nanmean(y_raw[np.isfinite(y_raw)]))

        X = dff[ml_cols].values.astype(float)
        X_tr, X_te = X[tr], X[te]
        y_tr, y_te = y_full[tr], y_full[test_idx]

        m_tr = ~np.isnan(X_tr).any(axis=1) & np.isfinite(y_tr)
        m_te = ~np.isnan(X_te).any(axis=1) & np.isfinite(y_te)

        if m_tr.sum() < 100:
            print(f"SKIP ({m_tr.sum()})"); continue

        X_tr_v, y_tr_v = X_tr[m_tr], y_tr[m_tr]

        # Train 3 base models
        lgb_p = {"objective": "regression", "metric": "mae", "learning_rate": 0.05,
                 "num_leaves": 63, "max_depth": 7, "min_child_samples": 30,
                 "subsample": 0.8, "colsample_bytree": 0.8, "verbose": -1}
        lgb_model = lgb.train(lgb_p, lgb.Dataset(X_tr_v, y_tr_v), num_boost_round=500)

        cb_model = cb.CatBoostRegressor(
            iterations=500, learning_rate=0.05, depth=7, l2_leaf_reg=3,
            verbose=0, random_seed=42)
        cb_model.fit(X_tr_v, y_tr_v)

        xgb_model = xgb.XGBRegressor(
            max_depth=7, learning_rate=0.05, n_estimators=500,
            subsample=0.8, colsample_bytree=0.8, reg_lambda=3,
            verbosity=0, random_state=42)
        xgb_model.fit(X_tr_v, y_tr_v)

        # Stacking with TimeSeriesSplit
        tscv = TimeSeriesSplit(n_splits=5)
        oof_lgb = np.full(len(X_tr_v), np.nan)
        oof_cb = np.full(len(X_tr_v), np.nan)
        oof_xgb = np.full(len(X_tr_v), np.nan)

        for fold_tr, fold_va in tscv.split(X_tr_v):
            m1 = lgb.train(lgb_p, lgb.Dataset(X_tr_v[fold_tr], y_tr_v[fold_tr]), num_boost_round=500)
            m2 = cb.CatBoostRegressor(iterations=500, learning_rate=0.05, depth=7, l2_leaf_reg=3, verbose=0, random_seed=42)
            m2.fit(X_tr_v[fold_tr], y_tr_v[fold_tr])
            m3 = xgb.XGBRegressor(max_depth=7, learning_rate=0.05, n_estimators=500,
                                   subsample=0.8, colsample_bytree=0.8, reg_lambda=3,
                                   verbosity=0, random_state=42)
            m3.fit(X_tr_v[fold_tr], y_tr_v[fold_tr])
            oof_lgb[fold_va] = m1.predict(X_tr_v[fold_va])
            oof_cb[fold_va] = m2.predict(X_tr_v[fold_va])
            oof_xgb[fold_va] = m3.predict(X_tr_v[fold_va])

        valid_oof = np.isfinite(oof_lgb) & np.isfinite(oof_cb) & np.isfinite(oof_xgb)
        meta_X = np.column_stack([oof_lgb[valid_oof], oof_cb[valid_oof], oof_xgb[valid_oof]])
        meta_model = Ridge(alpha=1.0)
        if valid_oof.sum() > 50:
            meta_model.fit(meta_X, y_tr_v[valid_oof])

        # Predict
        y_lgb = np.full(len(y_te), np.nan)
        y_cb = np.full(len(y_te), np.nan)
        y_xgb = np.full(len(y_te), np.nan)
        y_stack = np.full(len(y_te), np.nan)

        y_lgb[m_te] = lgb_model.predict(X_te[m_te])
        y_cb[m_te] = cb_model.predict(X_te[m_te])
        y_xgb[m_te] = xgb_model.predict(X_te[m_te])

        if valid_oof.sum() > 50 and m_te.any():
            test_meta = np.column_stack([y_lgb[m_te], y_cb[m_te], y_xgb[m_te]])
            test_meta = np.where(np.isfinite(test_meta), test_meta, 0)
            y_stack[m_te] = meta_model.predict(test_meta)

        # NESO benchmark
        neso_te = dff.loc[test_idx, "intensity_forecast"].values.astype(float) if "intensity_forecast" in dff.columns else np.full(len(test_idx), np.nan)
        y_neso = np.where(np.isfinite(neso_te), neso_te, np.nan)

        # Evaluate
        models_eval = [
            ("LightGBM", y_lgb), ("CatBoost", y_cb), ("XGBoost", y_xgb),
            ("Stacked", y_stack),
        ]
        for name, yp in models_eval:
            r = metrics(y_te, yp)
            if r:
                results.append({
                    "window": window_name, "horizon": h_name,
                    "model": name, "n_features": len(ml_cols), **r,
                })

        r_neso = metrics(y_te, y_neso)
        if r_neso:
            results.append({"window": window_name, "horizon": h_name, "model": "NESO_raw", **r_neso})

        lgb_mae = metrics(y_te, y_lgb)["MAE"] if metrics(y_te, y_lgb) else 0
        cb_mae = metrics(y_te, y_cb)["MAE"] if metrics(y_te, y_cb) else 0
        xgb_mae = metrics(y_te, y_xgb)["MAE"] if metrics(y_te, y_xgb) else 0
        st_mae = metrics(y_te, y_stack)["MAE"] if metrics(y_te, y_stack) else 0
        neso_mae = metrics(y_te, y_neso)["MAE"] if metrics(y_te, y_neso) else 0
        print(f"LGB={lgb_mae:.1f} CB={cb_mae:.1f} XGB={xgb_mae:.1f} Stack={st_mae:.1f} "
              f"NESO={neso_mae:.1f} [{len(ml_cols)}feat]")

    return results


def generate_charts(all_results, output_dir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    res_df = pd.DataFrame(all_results)
    h_names = [h[0] for h in HORIZONS]

    models_plot = ["NESO_raw", "LightGBM", "CatBoost", "XGBoost", "Stacked"]
    colors = {"NESO_raw": "#888888", "LightGBM": "#2196F3", "CatBoost": "#4CAF50",
              "XGBoost": "#9C27B0", "Stacked": "#FF9800"}

    fig, axes = plt.subplots(1, 2, figsize=(18, 7))

    ax = axes[0]
    for model in models_plot:
        sub = res_df[res_df["model"] == model]
        if sub.empty: continue
        maes = []
        for h in h_names:
            hsub = sub[sub["horizon"] == h]
            maes.append(hsub["MAE"].mean() if not hsub.empty else np.nan)
        style = "--" if model == "NESO_raw" else "-"
        lw = 2.5 if model in ("Stacked", "NESO_raw") else 2.0
        ax.plot(h_names, maes, linestyle=style, marker="o", label=model,
                color=colors[model], linewidth=lw, markersize=7)
        for h, m in zip(h_names, maes):
            if np.isfinite(m):
                ax.annotate(f"{m:.1f}", (h, m), textcoords="offset points",
                           xytext=(0, 10), ha="center", fontsize=7, fontweight="bold")
    ax.axhspan(0, 10, alpha=0.1, color="green")
    ax.axhline(y=10, color="green", linestyle="--", alpha=0.5, label="MAE=10")
    ax.set_xlabel("Horizon", fontsize=12)
    ax.set_ylabel("MAE (gCO2/kWh)", fontsize=12)
    ax.set_title("v19: Deep Feature Engineering", fontsize=13, fontweight="bold")
    ax.legend(fontsize=9, loc="upper left")
    ax.grid(True, alpha=0.3)

    ax2 = axes[1]
    neso_maes = {}
    for h in h_names:
        sub = res_df[(res_df["model"] == "NESO_raw") & (res_df["horizon"] == h)]
        neso_maes[h] = sub["MAE"].mean() if not sub.empty else np.nan

    sub = res_df[res_df["model"] == "Stacked"]
    if not sub.empty:
        deltas = []
        for h in h_names:
            hsub = sub[sub["horizon"] == h]
            mae = hsub["MAE"].mean() if not hsub.empty else np.nan
            if np.isfinite(mae) and np.isfinite(neso_maes.get(h, np.nan)):
                deltas.append(neso_maes[h] - mae)
            else:
                deltas.append(np.nan)
        ax2.bar([f"{h}\n({d:+.1f})" for h, d in zip(h_names, deltas)],
                [max(d, 0) for d in deltas], color="#FF9800", alpha=0.7, label="Stacked")
        ax2.bar([f"{h}\n({d:+.1f})" for h, d in zip(h_names, deltas)],
                [min(d, 0) for d in deltas], color="#FF9800", alpha=0.4)
        ax2.axhline(y=0, color="black", linewidth=1)
        ax2.set_ylabel("MAE improvement vs NESO", fontsize=11)
        ax2.set_title("v19 vs NESO", fontsize=13, fontweight="bold")
        ax2.legend(fontsize=9)
        ax2.grid(True, alpha=0.3, axis="y")

    fig.tight_layout()
    fig.savefig(output_dir / "v19_deep_features.png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"  Saved: {output_dir / 'v19_deep_features.png'}")


def main():
    t0 = time.time()
    print("=" * 70)
    print("  v19: Deep Feature Engineering from Existing Data")
    print("  New: CI rolling stats, velocity, regime, NESO skill, grid dynamics")
    print("=" * 70)

    df = pd.read_csv(
        PROJECT_ROOT / "data/uk_aligned/uk_unified_edinburgh_2022-01-01_2024-12-31.csv",
        parse_dates=["timestamp"],
    ).sort_values("timestamp").reset_index(drop=True)
    print(f"  Dataset: {len(df)} rows, {len(df.columns)} columns")

    all_results = []
    for win_name, tr_start, tr_end, te_start, te_end in WF_WINDOWS:
        print(f"\n{'=' * 60}\n  Window: {win_name}\n{'=' * 60}")
        train_mask = (df["timestamp"] >= tr_start) & (df["timestamp"] <= tr_end)
        test_mask = (df["timestamp"] >= te_start) & (df["timestamp"] <= te_end)
        results = run_window(df.copy(), train_mask, test_mask, win_name)
        all_results.extend(results)

    # Summary
    print(f"\n{'=' * 70}\n  SUMMARY: v19 Deep Features\n{'=' * 70}")
    res_df = pd.DataFrame(all_results)
    h_names = [h[0] for h in HORIZONS]
    model_order = ["NESO_raw", "LightGBM", "CatBoost", "XGBoost", "Stacked"]
    model_order = [m for m in model_order if m in res_df["model"].values]

    print(f"\n  {'Model':<16s}", end="")
    for h in h_names:
        print(f"  {h:>5s}", end="")
    print(f"  {'Avg':>5s}")
    print(f"  {'─' * (16 + 7 * len(h_names) + 7)}")

    for model in model_order:
        print(f"  {model:<16s}", end="")
        maes = []
        for h in h_names:
            sub = res_df[(res_df["model"] == model) & (res_df["horizon"] == h)]
            if not sub.empty:
                avg = sub["MAE"].mean()
                print(f"  {avg:>5.1f}", end="")
                maes.append(avg)
            else:
                print(f"  {'--':>5s}", end="")
        if maes:
            avg = np.mean(maes)
            tag = " <<< " if avg < 12 else ""
            print(f"  {avg:>5.1f}{tag}")
        else:
            print()

    # v18 vs v19
    print(f"\n  --- v18 vs v19: Stacked ---")
    v18_stacked = {"1h": 8.0, "6h": 17.9, "12h": 20.0, "24h": 20.8,
                   "2d": 22.1, "3d": 22.8, "5d": 22.5, "7d": 23.8}
    v19_stacked = res_df[res_df["model"] == "Stacked"]

    print(f"  {'Version':<10s}", end="")
    for h in h_names:
        print(f"  {h:>5s}", end="")
    print(f"  {'Avg':>5s}")
    print(f"  {'─' * (10 + 7 * len(h_names) + 7)}")

    v18_maes = []
    print(f"  {'v18':<10s}", end="")
    for h in h_names:
        m = v18_stacked.get(h, np.nan)
        print(f"  {m:>5.1f}", end="")
        v18_maes.append(m)
    print(f"  {np.nanmean(v18_maes):>5.1f}")

    v19_maes = []
    print(f"  {'v19':<10s}", end="")
    for h in h_names:
        sub = v19_stacked[v19_stacked["horizon"] == h]
        m = sub["MAE"].mean() if not sub.empty else np.nan
        print(f"  {m:>5.1f}", end="")
        v19_maes.append(m)
    print(f"  {np.nanmean(v19_maes):>5.1f}")

    print(f"  {'delta':<10s}", end="")
    for v18_m, v19_m in zip(v18_maes, v19_maes):
        if np.isfinite(v18_m) and np.isfinite(v19_m):
            print(f"  {v18_m - v19_m:>+5.1f}", end="")
        else:
            print(f"  {'--':>5s}", end="")
    if np.isfinite(np.nanmean(v18_maes)) and np.isfinite(np.nanmean(v19_maes)):
        print(f"  {np.nanmean(v18_maes) - np.nanmean(v19_maes):>+5.1f}")
    else:
        print()

    # Feature count per horizon
    print(f"\n  --- Features per Horizon ---")
    for h_name, h_steps in HORIZONS:
        dff_tmp, all_cols_tmp, groups_tmp = build_all_features(df.copy()[:10], h_steps)
        sel = select_features(all_cols_tmp, groups_tmp, h_steps)
        print(f"  {h_name:>4s}: {len(sel)} features")

    output_dir = PROJECT_ROOT / "figures"
    output_dir.mkdir(exist_ok=True)
    generate_charts(all_results, output_dir)
    print(f"\n  Total time: {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
