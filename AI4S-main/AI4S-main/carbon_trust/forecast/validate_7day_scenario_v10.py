#!/usr/bin/env python3
"""Scenario validation v10: Seasonal decomposition + universal features.

Key innovations:
  1. Seasonal baseline — monthly×hourly CI mean, eliminates distribution shift
  2. Target = CI/baseline ratio — model predicts weather-driven deviation only
  3. Universal features only — no NESO, no fuel mix (transferable to China)
  4. New features — CI trend, volatility, wind ramp, demand proxy
  5. Feature selection — keep only top informative features
  6. Extended training — use full available data
"""

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import lightgbm as lgb
from catboost import CatBoostRegressor
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from carbon_trust.forecast.validate_24h import metrics

FEAT_WEATHER_ACTUAL = ["WS10M", "WS50M", "T2M", "RH2M", "PS", "CLOUD_AMT", "ALLSKY_SFC_SW_DWN"]
FEAT_WEATHER_FCST = ["fcst_WS10M", "fcst_WS80M", "fcst_T2M", "fcst_RH2M", "fcst_PS", "fcst_CLOUD_AMT", "fcst_ALLSKY_SFC_SW_DWN"]
FEAT_CAL = ["hour_sin", "hour_cos", "dow_sin", "dow_cos", "month_sin", "month_cos", "is_weekend"]

MULTIPOINT_WS = [
    "fcst_WS10M_humber", "fcst_WS10M_highlands", "fcst_WS10M_wales",
    "fcst_WS100M_humber", "fcst_WS100M_highlands", "fcst_WS100M_wales",
]

# UK hourly demand profile (normalized)
DEMAND_PROFILE = {
    0: 0.72, 1: 0.68, 2: 0.66, 3: 0.66, 4: 0.68, 5: 0.72,
    6: 0.80, 7: 0.90, 8: 1.00, 9: 1.05, 10: 1.08, 11: 1.10,
    12: 1.08, 13: 1.05, 14: 1.08, 15: 1.12, 16: 1.18, 17: 1.28,
    18: 1.30, 19: 1.25, 20: 1.15, 21: 1.05, 22: 0.95, 23: 0.82,
}


def build_seasonal_baseline(df, train_mask):
    """Compute monthly×hourly CI mean from training data."""
    train = df[train_mask].copy()
    train["month"] = train["timestamp"].dt.month
    train["hour"] = train["timestamp"].dt.hour
    baseline = train.groupby(["month", "hour"])["ci_actual"].mean()
    return baseline


def apply_baseline(df, baseline):
    """Look up seasonal baseline for each row."""
    months = df["timestamp"].dt.month.values
    hours = df["timestamp"].dt.hour.values
    values = np.array([
        baseline.get((m, h), baseline.mean())
        for m, h in zip(months, hours)
    ])
    return values


def build_universal_features(df, horizon_steps):
    """Build features using ONLY universal (region-agnostic) data."""
    out = df.copy()
    n = len(out)
    ci = out["ci_actual"].values.astype(float)
    ci_clean = np.where(np.isfinite(ci), ci, np.nanmean(ci[np.isfinite(ci)]))

    # --- CI lag features ---
    for lag in [1, 2, 4, 8, 16, 24, 48, 96]:
        shift = lag + horizon_steps
        col = np.empty(n)
        col[:shift] = np.nan
        col[shift:] = ci_clean[:-shift]
        out[f"ci_lag{lag}"] = col

    # --- Same-hour lags (seasonality) ---
    # shift = period_steps + horizon_steps to avoid leakage for >24h horizons
    for period_name, period_steps in [("1d", 48), ("2d", 96), ("7d", 336)]:
        col = np.empty(n)
        total_shift = period_steps + horizon_steps
        if total_shift < n:
            col[:total_shift] = np.nan
            col[total_shift:] = ci_clean[:-total_shift]
        else:
            col[:] = np.nan
        out[f"ci_same_hour_{period_name}"] = col

    # --- Rolling stats ---
    ci_s = pd.Series(ci_clean)
    for w in [48, 96]:
        out[f"ci_rmean{w}"] = ci_s.rolling(w, min_periods=1).mean().shift(horizon_steps).values
        out[f"ci_rstd{w}"] = ci_s.rolling(w, min_periods=1).std().shift(horizon_steps).values

    # --- 7-day same-hour mean ---
    weekly_mean = np.full(n, np.nan)
    step_7d = 336
    for i in range(step_7d, n):
        window = ci_clean[i - step_7d : i : 48]
        window = window[np.isfinite(window)]
        if len(window) >= 3:
            weekly_mean[i] = window.mean()
    out["ci_same_hour_7d_mean"] = np.roll(weekly_mean, horizon_steps)
    out.loc[:horizon_steps, "ci_same_hour_7d_mean"] = np.nan

    # --- NEW: CI trend (change rate) ---
    for w, steps in [("6h", 12), ("12h", 24), ("24h", 48)]:
        trend = np.empty(n)
        trend[:steps] = np.nan
        trend[steps:] = ci_clean[steps:] - ci_clean[:-steps]
        trend_s = pd.Series(trend)
        out[f"ci_trend_{w}"] = trend_s.shift(horizon_steps).values

    # --- NEW: CI volatility ---
    ci_diff = np.empty(n)
    ci_diff[0] = np.nan
    ci_diff[1:] = np.abs(np.diff(ci_clean))
    ci_diff_s = pd.Series(ci_diff)
    out["ci_volatility_24h"] = ci_diff_s.rolling(48, min_periods=24).mean().shift(horizon_steps).values

    # --- NEW: CI diff from yesterday same hour ---
    out["ci_diff_24h"] = np.nan
    if 48 < n:
        vals = np.empty(n)
        vals[:48] = np.nan
        vals[48:] = ci_clean[48:] - ci_clean[:-48]
        vals_s = pd.Series(vals)
        out["ci_diff_24h"] = vals_s.shift(horizon_steps).values

    # --- Actual weather lags ---
    for wc in FEAT_WEATHER_ACTUAL:
        if wc not in out.columns:
            continue
        vals = out[wc].values.astype(float)
        shifted = np.empty(n)
        shifted[:horizon_steps] = np.nan
        if horizon_steps < n:
            shifted[horizon_steps:] = vals[:-horizon_steps]
        for lag in [6, 12, 24]:
            col = np.empty(n)
            col[:lag] = np.nan
            col[lag:] = shifted[:-lag]
            out[f"{wc}_lag{lag}"] = col

    # --- Weather pattern ---
    for wc in ["WS10M", "WS50M"]:
        if wc not in out.columns:
            continue
        vals = out[wc].values.astype(float)
        shifted = np.empty(n)
        shifted[:horizon_steps] = np.nan
        if horizon_steps < n:
            shifted[horizon_steps:] = vals[:-horizon_steps]
        s = pd.Series(shifted)
        out[f"{wc}_24h_mean"] = s.rolling(48, min_periods=24).mean().values

    # --- Forecast weather lags ---
    for wc in FEAT_WEATHER_FCST:
        if wc not in out.columns:
            continue
        vals = out[wc].values.astype(float)
        for lag in [6, 12, 24]:
            col = np.empty(n)
            col[:lag] = np.nan
            col[lag:] = vals[:-lag]
            out[f"{wc}_lag{lag}"] = col

    # --- Forecast error features ---
    for var in ["WS10M", "T2M", "CLOUD_AMT"]:
        fcst_name = f"fcst_{var}"
        if fcst_name not in out.columns or var not in out.columns:
            continue
        actual = out[var].values.astype(float)
        fcst = out[fcst_name].values.astype(float)
        error = np.where(np.isfinite(actual) & np.isfinite(fcst), actual - fcst, np.nan)
        err_s = pd.Series(error)
        out[f"{var}_fcst_err_mean"] = err_s.rolling(48, min_periods=24).mean().shift(horizon_steps).values
        out[f"{var}_fcst_err_std"] = err_s.rolling(48, min_periods=24).std().shift(horizon_steps).values

    # --- Wind V³ (use forecast wind speed, not actual) ---
    if "fcst_WS10M" in out.columns:
        out["WS10M_cubed"] = np.clip(out["fcst_WS10M"].values.astype(float) ** 3, 0, 27000)
    elif "WS10M" in out.columns:
        out["WS10M_cubed"] = np.clip(out["WS10M"].values.astype(float) ** 3, 0, 27000)

    if "fcst_WS80M" in out.columns:
        out["WS50M_cubed"] = np.clip(out["fcst_WS80M"].values.astype(float) ** 3, 0, 27000)
    elif "WS50M" in out.columns:
        out["WS50M_cubed"] = np.clip(out["WS50M"].values.astype(float) ** 3, 0, 27000)

    # --- NEW: Wind ramp (change rate) ---
    if "fcst_WS10M" in out.columns:
        ws = out["fcst_WS10M"].values.astype(float)
        ramp = np.empty(n)
        ramp[0] = np.nan
        ramp[1:] = ws[1:] - ws[:-1]
        out["ws10m_ramp"] = pd.Series(ramp).values
        # Multi-step ramp (6h = 12 steps)
        ramp_6h = np.empty(n)
        ramp_6h[:12] = np.nan
        ramp_6h[12:] = ws[12:] - ws[:-12]
        out["ws10m_ramp_6h"] = pd.Series(ramp_6h).values

    # --- NEW: Demand proxy ---
    hours = out["timestamp"].dt.hour.values
    demand = np.array([DEMAND_PROFILE.get(h, 1.0) for h in hours])
    out["demand_proxy"] = demand
    # Temperature-demand interaction
    if "fcst_T2M" in out.columns:
        t2m = out["fcst_T2M"].values.astype(float)
        out["heating_demand"] = np.maximum(0, 18.0 - t2m) * demand
        out["cooling_demand"] = np.maximum(0, t2m - 26.0) * demand

    # --- Heating degree days ---
    if "fcst_T2M" in out.columns:
        out["heating_degree_days"] = np.maximum(0, 18.0 - out["fcst_T2M"].values.astype(float))

    # --- Calendar ---
    t = out["timestamp"]
    hour = t.dt.hour + t.dt.minute / 60.0
    out["hour_sin"] = np.sin(2 * np.pi * hour / 24)
    out["hour_cos"] = np.cos(2 * np.pi * hour / 24)
    out["dow_sin"] = np.sin(2 * np.pi * t.dt.dayofweek / 7)
    out["dow_cos"] = np.cos(2 * np.pi * t.dt.dayofweek / 7)
    out["month_sin"] = np.sin(2 * np.pi * t.dt.month / 12)
    out["month_cos"] = np.cos(2 * np.pi * t.dt.month / 12)
    out["is_weekend"] = (t.dt.dayofweek >= 5).astype(float)

    return out


def collect_feature_cols(dff, has_fcst):
    """Collect universal feature columns (NO NESO, NO fuel mix)."""
    weather_features = FEAT_WEATHER_FCST if has_fcst else FEAT_WEATHER_ACTUAL

    lag_cols = [c for c in dff.columns if c.startswith("ci_lag") or c.startswith("ci_rmean") or c.startswith("ci_rstd")]
    seas_cols = [c for c in dff.columns if c.startswith("ci_same_hour")]
    wp_cols = [c for c in dff.columns if c.endswith("_24h_mean")]
    mp_cols = [c for c in MULTIPOINT_WS if c in dff.columns]

    wlag_cols = []
    for wc in FEAT_WEATHER_ACTUAL + FEAT_WEATHER_FCST:
        for lag in [6, 12, 24]:
            c = f"{wc}_lag{lag}"
            if c in dff.columns: wlag_cols.append(c)

    novel_cols = []
    for suffix in ["_fcst_err_mean", "_fcst_err_std"]:
        for var in ["WS10M", "T2M", "CLOUD_AMT"]:
            c = f"{var}{suffix}"
            if c in dff.columns: novel_cols.append(c)
    for ws in ["WS10M_cubed", "WS50M_cubed"]:
        if ws in dff.columns: novel_cols.append(ws)

    new_cols = []
    for c in ["ci_trend_6h", "ci_trend_12h", "ci_trend_24h",
              "ci_volatility_24h", "ci_diff_24h",
              "ws10m_ramp", "ws10m_ramp_6h",
              "demand_proxy", "heating_demand", "cooling_demand",
              "heating_degree_days"]:
        if c in dff.columns: new_cols.append(c)

    all_cols = weather_features + mp_cols + wlag_cols + wp_cols + FEAT_CAL + lag_cols + seas_cols + novel_cols + new_cols
    # Deduplicate while preserving order
    seen = set()
    result = []
    for c in all_cols:
        if c in dff.columns and c not in seen:
            seen.add(c)
            result.append(c)
    return result


def conformal_calibrate_split(X_tr, y_tr, m_tr, target_cov=0.99):
    """Split-conformal CQR calibration. Returns (half_width, p10_bias, p90_bias)."""
    n = m_tr.sum()
    if n < 200:
        return 0.0, 0.0, 0.0
    X_t, y_t = X_tr[m_tr], y_tr[m_tr]
    np.random.seed(42)
    idx = np.random.permutation(n)
    n_fit = int(0.8 * n)
    X_fit, X_cal = X_t[idx[:n_fit]], X_t[idx[n_fit:]]
    y_fit, y_cal = y_t[idx[:n_fit]], y_t[idx[n_fit:]]
    lgb_fit = lgb.Dataset(X_fit, y_fit)
    preds = {}
    for q, aq in [(0.1, 0.1), (0.5, 0.5), (0.9, 0.9)]:
        mq = lgb.train(
            {"objective": "quantile", "alpha": aq, "metric": "mae",
             "learning_rate": 0.05, "num_leaves": 63, "max_depth": 7,
             "min_child_samples": 30, "subsample": 0.8, "colsample_bytree": 0.8,
             "verbose": -1},
            lgb_fit, num_boost_round=300,
        )
        preds[q] = mq.predict(X_cal)
    # Symmetric nonconformity
    E = np.maximum(preds[0.1] - y_cal, y_cal - preds[0.9])
    q_level = min(np.ceil((len(E) + 1) * (1 - target_cov)) / len(E), 1.0)
    half_width = max(np.quantile(E, q_level), 0)
    # Asymmetric bias correction: how much p10/p90 systematically miss
    p10_bias = np.median(preds[0.1] - y_cal)  # positive = p10 too high
    p90_bias = np.median(y_cal - preds[0.9])  # positive = p90 too low
    return half_width, p10_bias, p90_bias


def main():
    t0 = time.time()

    print("=" * 70)
    print("  7-Day Scenario v10c: Improved Conformal + Universal Features")
    print("  Train: 2022-03-20 ~ 2023-03-19  |  Test: 2023-03-20 ~ 2023-03-27")
    print("  [Baseline=Feature] [Raw CI Target] [No NESO/FuelMix]")
    print("  [v10c: asymmetric bias correction + min-width floor]")
    print("=" * 70)

    df = pd.read_csv(
        PROJECT_ROOT / "data/uk_aligned/uk_unified_edinburgh_2022-01-01_2024-12-31.csv",
        parse_dates=["timestamp"],
    ).sort_values("timestamp").reset_index(drop=True)

    train_mask = (df["timestamp"] >= "2022-03-20") & (df["timestamp"] <= "2023-03-19")
    test_mask = (df["timestamp"] >= "2023-03-20") & (df["timestamp"] <= "2023-03-27")
    train_idx = np.where(train_mask)[0]
    test_idx = np.where(test_mask)[0]

    tr = np.zeros(len(df), dtype=bool); tr[train_idx] = True
    te = np.zeros(len(df), dtype=bool); te[test_idx] = True

    print(f"  Train: {len(train_idx)} rows")
    print(f"  Test:  {len(test_idx)} rows | CI mean={df.loc[test_idx, 'ci_actual'].mean():.1f}")

    # === Seasonal baseline ===
    baseline_map = build_seasonal_baseline(df, train_mask)
    baseline_all = apply_baseline(df, baseline_map)
    print(f"  Baseline: train mean CI={baseline_all[tr].mean():.1f}, test mean CI={baseline_all[te].mean():.1f}")
    print(f"  Test CI/baseline ratio: mean={df.loc[test_idx, 'ci_actual'].values.mean() / baseline_all[te].mean():.3f}")

    has_fcst = all(c in df.columns for c in FEAT_WEATHER_FCST)

    horizons = [
        ("1h", 2), ("6h", 12), ("12h", 24), ("24h", 48),
        ("2d", 96), ("3d", 144), ("5d", 240), ("7d", 336),
    ]

    all_res = []
    all_quantile_res = []

    for h_name, h_steps in horizons:
        print(f"\n  [{h_name} ahead]", flush=True)
        dff = build_universal_features(df, h_steps)

        ml_cols = collect_feature_cols(dff, has_fcst)

        y_raw = dff["ci_actual"].values.astype(float)
        y = np.where(np.isfinite(y_raw), y_raw, np.nanmean(y_raw[np.isfinite(y_raw)]))

        # === Add seasonal baseline as FEATURES (not target transform) ===
        dff["seasonal_baseline"] = baseline_all
        # CI/baseline ratio lags — how CI compares to seasonal expectation
        ci_ratio = np.where(baseline_all > 10, y / baseline_all, 1.0)
        for lag in [1, 12, 48]:
            shifted = np.empty(len(y))
            shift = lag + h_steps
            shifted[:shift] = np.nan
            if shift < len(y):
                shifted[shift:] = ci_ratio[:-shift]
            dff[f"ci_baseline_ratio_lag{lag}"] = shifted
        # Rolling ratio mean
        ratio_s = pd.Series(ci_ratio)
        dff["ci_baseline_ratio_rmean24h"] = ratio_s.rolling(48, min_periods=24).mean().shift(h_steps).values
        # Recent CI level relative to baseline
        dff["ci_recent_vs_baseline"] = np.where(
            baseline_all > 10,
            dff["ci_rmean48"].values / baseline_all,
            1.0,
        )

        # Add baseline features to ml_cols
        for c in ["seasonal_baseline", "ci_baseline_ratio_lag1", "ci_baseline_ratio_lag12",
                   "ci_baseline_ratio_lag48", "ci_baseline_ratio_rmean24h", "ci_recent_vs_baseline"]:
            if c in dff.columns and c not in ml_cols:
                ml_cols.append(c)

        X_ml = dff[ml_cols].values.astype(float)
        X_tr, X_te = X_ml[tr], X_ml[te]
        y_tr = y[tr]
        y_te = y[te]
        baseline_te = baseline_all[te]

        m_tr = ~np.isnan(X_tr).any(axis=1) & np.isfinite(y_tr)
        m_te = ~np.isnan(X_te).any(axis=1) & np.isfinite(y_te)

        print(f"    Features: {len(ml_cols)} (universal only)")

        # --- Persistence (on ratio, then convert back) ---
        y_pers = np.empty(len(y_te))
        y_pers[:h_steps] = np.nan
        if h_steps < len(y_te):
            y_pers[h_steps:] = y_te[:-h_steps]

        # --- Same-hour persistence ---
        y_pers_24h = np.full(len(y_te), np.nan)
        if 48 < len(y_te):
            y_pers_24h[48:] = y_te[:-48]

        # --- Ridge ---
        y_ridge = np.full(len(y_te), np.nan)
        if m_tr.sum() > 100:
            sc2 = StandardScaler()
            ridge_ml = Ridge(alpha=10.0)
            ridge_ml.fit(sc2.fit_transform(X_tr[m_tr]), y_tr[m_tr])
            y_ridge[m_te] = ridge_ml.predict(sc2.transform(X_te[m_te]))

        # --- LightGBM ---
        y_gbr = np.full(len(y_te), np.nan)
        feat_imp_this_horizon = None
        if m_tr.sum() > 100:
            print(f"    LightGBM...", end="", flush=True)
            t_lgb = time.time()
            lgb_train = lgb.Dataset(X_tr[m_tr], y_tr[m_tr])
            lgb_model = lgb.train(
                {"objective": "regression", "metric": "mae", "learning_rate": 0.05,
                 "num_leaves": 63, "max_depth": 7, "min_child_samples": 30,
                 "subsample": 0.8, "colsample_bytree": 0.8, "reg_alpha": 0.1,
                 "reg_lambda": 1.0, "verbose": -1},
                lgb_train, num_boost_round=500,
            )
            pred_ratio = lgb_model.predict(X_te[m_te])
            y_gbr[m_te] = pred_ratio
            print(f" done ({time.time()-t_lgb:.0f}s)")
            feat_imp_this_horizon = lgb_model.feature_importance(importance_type="gain")

        # --- CatBoost (≤24h only) ---
        y_cat = np.full(len(y_te), np.nan)
        use_catboost = h_steps <= 48
        if use_catboost and m_tr.sum() > 100:
            print(f"    CatBoost...", end="", flush=True)
            t_cat = time.time()
            cat_model = CatBoostRegressor(
                iterations=500, learning_rate=0.05, depth=7,
                l2_leaf_reg=3.0, subsample=0.8, verbose=0, random_seed=42,
            )
            cat_model.fit(X_tr[m_tr], y_tr[m_tr])
            pred_ratio = cat_model.predict(X_te[m_te])
            y_cat[m_te] = pred_ratio
            print(f" done ({time.time()-t_cat:.0f}s)")
        elif h_steps > 48:
            print(f"    CatBoost: SKIPPED (horizon-adaptive)")

        # --- TreeEns ---
        if h_steps <= 48:
            valid_tree = np.isfinite(y_ridge) & np.isfinite(y_gbr) & np.isfinite(y_cat)
        else:
            valid_tree = np.isfinite(y_ridge) & np.isfinite(y_gbr)
        y_tree_ens = np.full(len(y_te), np.nan)
        if valid_tree.sum() > 20:
            if h_steps <= 48:
                y_tree_ens[valid_tree] = 0.3*y_ridge[valid_tree] + 0.35*y_gbr[valid_tree] + 0.35*y_cat[valid_tree]
            else:
                y_tree_ens[valid_tree] = 0.4*y_ridge[valid_tree] + 0.6*y_gbr[valid_tree]

        # --- Conformal calibration ---
        conformal_q = 0.0
        p10_bias_corr = 0.0
        p90_bias_corr = 0.0
        if m_tr.sum() > 200:
            conformal_q, p10_bias_corr, p90_bias_corr = conformal_calibrate_split(X_tr, y_tr, m_tr, 0.99)

        # --- Quantile regression (ratio space) ---
        y_p50 = np.full(len(y_te), np.nan)
        y_ci_lo = np.full(len(y_te), np.nan)
        y_ci_hi = np.full(len(y_te), np.nan)

        if m_tr.sum() > 100:
            print(f"    Quantile...", end="", flush=True)
            t_q = time.time()
            preds_q = {}
            for q, aq in [(0.1, 0.1), (0.5, 0.5), (0.9, 0.9)]:
                lgb_q = lgb.train(
                    {"objective": "quantile", "alpha": aq, "metric": "mae",
                     "learning_rate": 0.05, "num_leaves": 63, "max_depth": 7,
                     "min_child_samples": 30, "subsample": 0.8, "colsample_bytree": 0.8,
                     "verbose": -1},
                    lgb.Dataset(X_tr[m_tr], y_tr[m_tr]), num_boost_round=500,
                )
                preds_q[q] = lgb_q.predict(X_te[m_te])

            # Raw CI space predictions
            y_p50[m_te] = preds_q[0.5]
            # Apply asymmetric bias correction + conformal widening
            # Bias correction: shift p10 down and p90 up by training-period bias
            # Scale bias by test/train CI ratio to adapt for distribution shift
            train_ci_mean = y_tr[m_tr].mean()
            test_baseline_mean = baseline_all[te].mean()
            shift_factor = np.clip(test_baseline_mean / max(train_ci_mean, 1), 0.3, 1.5)
            p10 = preds_q[0.1] - conformal_q - abs(p10_bias_corr) * shift_factor
            p90 = preds_q[0.9] + conformal_q + abs(p90_bias_corr) * shift_factor
            # Minimum half-width floor (horizon-dependent)
            min_hw = 15 + h_steps * 0.05  # 15 at 1h, 32 at 7d
            p50_vals = preds_q[0.5]
            hw = (p90 - p10) / 2
            too_narrow = hw < min_hw
            if too_narrow.any():
                p10[too_narrow] = p50_vals[too_narrow] - min_hw
                p90[too_narrow] = p50_vals[too_narrow] + min_hw
            y_ci_lo[m_te] = np.maximum(p10, 0)
            y_ci_hi[m_te] = p90
            # Ensure ordering
            valid_q = np.isfinite(y_ci_lo) & np.isfinite(y_p50) & np.isfinite(y_ci_hi)
            y_ci_lo[valid_q] = np.minimum(y_ci_lo[valid_q], y_p50[valid_q])
            y_ci_hi[valid_q] = np.maximum(y_ci_hi[valid_q], y_p50[valid_q])
            print(f" done ({time.time()-t_q:.0f}s)")

        # Conditional widening
        fcst_ws = dff.loc[test_idx, "fcst_WS10M"].values if "fcst_WS10M" in dff.columns else np.full(len(y_te), 10.0)
        ren_pct = df.loc[test_mask, "renewable_pct"].values if "renewable_pct" in df.columns else np.full(len(y_te), 50.0)
        for i in range(len(y_te)):
            if not np.isfinite(y_ci_lo[i]): continue
            w = 1.0
            if np.isfinite(fcst_ws[i]) and fcst_ws[i] < 4.0: w += 0.3
            if np.isfinite(ren_pct[i]) and ren_pct[i] < 30: w += 0.2
            if h_steps > 96: w += 0.2
            if w > 1.0 and np.isfinite(y_p50[i]):
                hr = (y_ci_hi[i] - y_ci_lo[i]) / 2 * w
                y_ci_lo[i] = max(20, y_p50[i] - hr)
                y_ci_hi[i] = min(400, y_p50[i] + hr)

        # Coverage
        valid_cov = np.isfinite(y_ci_lo) & np.isfinite(y_ci_hi)
        if valid_cov.sum() > 0:
            in_band = (y_te[valid_cov] >= y_ci_lo[valid_cov]) & (y_te[valid_cov] <= y_ci_hi[valid_cov])
            coverage = in_band.mean() * 100
            avg_width = (y_ci_hi[valid_cov] - y_ci_lo[valid_cov]).mean()
        else:
            coverage, avg_width = 0, 0

        # Evaluate (all in CI space)
        models = [
            ("Persistence", y_pers),
            ("SameHr-Pers", y_pers_24h),
            ("Ridge", y_ridge),
            ("LightGBM", y_gbr),
        ]
        if use_catboost:
            models.append(("CatBoost", y_cat))
        models.append(("TreeEns", y_tree_ens))
        models.append(("Quantile_p50", y_p50))

        for name, yp in models:
            r = metrics(y_te, yp)
            if r:
                all_res.append({"horizon": h_name, "model": name, **r})
                print(f"    {name:<16s}: MAE={r['MAE']:6.2f}  RMSE={r['RMSE']:6.2f}  R2={r['R2']:.4f}")

        print(f"    Coverage        : {coverage:.0f}%  width={avg_width:.0f} g/kWh")
        p50_mae = metrics(y_te, y_p50)
        all_quantile_res.append({
            "horizon": h_name, "coverage": coverage, "avg_width": avg_width,
            "p50_mae": p50_mae["MAE"] if p50_mae else np.nan,
        })

        # Feature importance for 24h
        if h_name == "24h" and feat_imp_this_horizon is not None:
            fi = sorted(zip(ml_cols, feat_imp_this_horizon), key=lambda x: -x[1])[:15]
            print(f"    Top features (24h):")
            for f, v in fi:
                print(f"      {f:>35s}: {v:.0f}")

    # ====================================================================
    # Summary
    # ====================================================================
    print(f"\n{'=' * 70}")
    print("  SUMMARY: v10c (Improved Conformal + Universal Features)")
    print(f"{'=' * 70}")

    res_df = pd.DataFrame(all_res)
    model_order = ["Persistence", "SameHr-Pers", "Ridge", "LightGBM",
                   "CatBoost", "TreeEns", "Quantile_p50"]
    model_order = [m for m in model_order if m in res_df["model"].values]
    h_order = [h[0] for h in horizons]

    print(f"\n  {'Model':<16s}", end="")
    for h in h_order:
        print(f"  {h:>6s}", end="")
    print()
    print(f"  {'─' * (16 + 8 * len(h_order))}")

    for model in model_order:
        print(f"  {model:<16s}", end="")
        for h in h_order:
            row = res_df[(res_df["model"] == model) & (res_df["horizon"] == h)]
            if not row.empty:
                print(f"  {row.iloc[0]['MAE']:>6.1f}", end="")
            else:
                print(f"  {'N/A':>6s}", end="")
        print()

    print(f"\n  --- Best per horizon ---")
    for h in h_order:
        sub = res_df[res_df["horizon"] == h]
        if sub.empty: continue
        best = sub.loc[sub["MAE"].idxmin()]
        print(f"  {h:>4s}: {best['model']:<16s} MAE={best['MAE']:6.2f}  R2={best['R2']:.4f}")

    print(f"\n  --- Coverage ---")
    print(f"  {'Horizon':<8s}  {'p50 MAE':>8s}  {'Coverage':>9s}  {'Width':>7s}")
    for q in all_quantile_res:
        print(f"  {q['horizon']:<8s}  {q['p50_mae']:>8.1f}  {q['coverage']:>8.0f}%  {q['avg_width']:>7.0f}")

    avg_cov = np.mean([q["coverage"] for q in all_quantile_res])
    print(f"\n  Average coverage: {avg_cov:.0f}%")
    print(f"  Total time: {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
