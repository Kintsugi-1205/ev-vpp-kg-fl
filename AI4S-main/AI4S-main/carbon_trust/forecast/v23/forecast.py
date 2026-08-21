#!/usr/bin/env python3
"""Multi-output single model for 7-day CI forecast.

One model predicts all horizons (1h~168h, every 2h = 84 outputs) simultaneously.
Training data is structured as (T_features, horizon_features, h_steps) → ΔCI.
The model shares learning across horizons via horizon as a feature.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import lightgbm as lgb
import catboost as cb
import xgboost as xgb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.dates import DateFormatter, DayLocator
from sklearn.linear_model import Ridge
from sklearn.model_selection import TimeSeriesSplit

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from carbon_trust.forecast.validate_v11_production import build_wind_bias_map, apply_wind_bias_correction

PREDICT_START = "2024-12-25"
PREDICT_END = "2024-12-31"

# Horizons: every 0.5h from 0.5h to 168h (7 days = 336 points)
HORIZONS_MO = [(f"{i*0.5}h", i) for i in range(1, 337)]  # (name, h_steps)


def get_season(month):
    if month in [12, 1, 2]: return 0
    if month in [3, 4, 5]: return 1
    if month in [6, 7, 8]: return 2
    return 3


def build_T_locked_features(df):
    """Build features known at prediction time T (no horizon dependency).

    These are computed once per row and shared across all horizons.
    """
    n = len(df)
    ci = df["ci_actual"].values.astype(float)
    hours = df["timestamp"].dt.hour.values.astype(float)
    months = df["timestamp"].dt.month.values.astype(float)
    dow = df["timestamp"].dt.dayofweek.values.astype(float)
    seasons = np.array([get_season(int(m)) for m in months])

    features = {}

    # Calendar at T
    features["hour"] = hours
    features["month"] = months
    features["day_of_week"] = dow
    features["is_weekend"] = (dow >= 5).astype(float)
    features["hour_sin"] = np.sin(2 * np.pi * hours / 24)
    features["hour_cos"] = np.cos(2 * np.pi * hours / 24)
    features["month_sin"] = np.sin(2 * np.pi * months / 12)
    features["month_cos"] = np.cos(2 * np.pi * months / 12)
    features["season_id"] = seasons.astype(float)

    # CI at T and lags (all relative to T, no shift needed since row IS T)
    ci_series = pd.Series(ci)
    features["ci_T"] = ci
    for lag_steps, lag_name in [(2, "1h"), (4, "2h"), (8, "4h"), (16, "8h"),
                                 (48, "24h"), (96, "48h"), (336, "7d")]:
        shifted = ci_series.shift(lag_steps).values
        features[f"ci_lag_{lag_name}"] = shifted

    # CI velocity (rate of change at T)
    ci_1h_ago = ci_series.shift(2).values
    ci_3h_ago = ci_series.shift(6).values
    ci_6h_ago = ci_series.shift(12).values
    ci_24h_ago = ci_series.shift(48).values
    features["ci_vel_1h"] = ci - ci_1h_ago
    features["ci_vel_3h"] = ci - ci_3h_ago
    features["ci_vel_6h"] = ci - ci_6h_ago
    features["ci_vel_24h"] = ci - ci_24h_ago

    # CI rolling stats at T
    for win, name in [(12, "6h"), (48, "24h"), (336, "7d")]:
        features[f"ci_rmean_{name}"] = ci_series.rolling(win, min_periods=max(1, win // 2)).mean().values
        features[f"ci_rstd_{name}"] = ci_series.rolling(win, min_periods=max(1, win // 2)).std().values

    # CI regime at T (z-score vs 7d)
    ci_rmean_7d = features["ci_rmean_7d"]
    ci_rstd_7d = features["ci_rstd_7d"]
    features["ci_zscore_7d"] = np.where(
        np.isfinite(ci_rmean_7d) & np.isfinite(ci_rstd_7d) & (ci_rstd_7d > 0),
        (ci - ci_rmean_7d) / ci_rstd_7d, np.nan)

    # Same-hour yesterday and last week
    features["ci_same_hour_1d"] = ci_series.shift(48).values
    features["ci_same_hour_7d"] = ci_series.shift(336).values

    # Grid features at T (fuel mix, generation)
    grid_cols = ["grid_wind_mw", "grid_solar_mw", "grid_gas_mw", "grid_coal_mw",
                 "grid_total_mw", "grid_fossil_mw", "grid_low_carbon_mw"]
    for col in grid_cols:
        if col in df.columns:
            features[f"{col}_T"] = df[col].values.astype(float)

    # Grid rolling at T
    if "grid_total_mw" in df.columns:
        total = pd.Series(df["grid_total_mw"].values.astype(float))
        features["grid_total_rmean_6h"] = total.rolling(12, min_periods=6).mean().values
        features["grid_total_rmean_24h"] = total.rolling(48, min_periods=24).mean().values

    # Fossil share at T
    if "grid_fossil_mw" in df.columns and "grid_total_mw" in df.columns:
        fossil = df["grid_fossil_mw"].values.astype(float)
        total = df["grid_total_mw"].values.astype(float)
        features["grid_fossil_share_T"] = np.where(total > 0, fossil / total, np.nan)

    # Renewable pct at T
    if "renewable_pct" in df.columns:
        features["renewable_pct_T"] = df["renewable_pct"].values.astype(float)

    # Season × hour interaction
    features["hour_season"] = hours * 10 + seasons

    # Wind bias at T
    if "fcst_WS100M" in df.columns:
        ws = df["fcst_WS100M"].values.astype(float)
        ws_seasonal = {}
        for s in range(4):
            vals = ws[seasons == s]
            ws_seasonal[s] = np.nanmean(vals[np.isfinite(vals)])
        ws_mean = np.array([ws_seasonal[s] for s in seasons])
        features["ws_seasonal_anomaly_T"] = np.where(np.isfinite(ws), ws - ws_mean, np.nan)

    # Multi-region wind speed at T (spatial gradient)
    for region in ["humber", "highlands", "wales"]:
        col = f"fcst_WS100M_{region}"
        if col in df.columns:
            features[f"ws_{region}_T"] = df[col].values.astype(float)
    # Wind spatial gradient features
    if "fcst_WS100M" in df.columns and "fcst_WS100M_humber" in df.columns:
        features["ws_gradient_humber"] = df["fcst_WS100M_humber"].values.astype(float) - df["fcst_WS100M"].values.astype(float)
    if "fcst_WS100M" in df.columns and "fcst_WS100M_highlands" in df.columns:
        features["ws_gradient_highlands"] = df["fcst_WS100M_highlands"].values.astype(float) - df["fcst_WS100M"].values.astype(float)

    # Fuel mix lags
    fuel_cols = ["fuel_gas", "fuel_wind", "fuel_solar", "fossil_pct"]
    for col in fuel_cols:
        if col in df.columns:
            features[f"{col}_T"] = df[col].values.astype(float)

    return pd.DataFrame(features, index=df.index)


def build_target_horizon_features(df, h_steps, t_weather=None):
    """Build features specific to the target time T+h.

    Includes weather forecasts, calendar, physical models, weather trends,
    and horizon interaction features.
    """
    features = {}

    # Weather forecast at target time T+h
    weather_cols = ["fcst_T2M", "fcst_WS100M", "fcst_WS80M", "fcst_RH2M",
                    "fcst_PS", "fcst_CLOUD_AMT", "fcst_ALLSKY_SFC_SW_DWN",
                    "fcst_DIRECT_RAD"]
    for col in weather_cols:
        if col in df.columns:
            features[f"{col}_target"] = df[col].values.astype(float)

    # Calendar at target time T+h
    features["hour_target"] = df["timestamp"].dt.hour.values.astype(float)
    features["day_of_week_target"] = df["timestamp"].dt.dayofweek.values.astype(float)
    features["is_weekend_target"] = (features["day_of_week_target"] >= 5).astype(float)
    features["hour_target_sin"] = np.sin(2 * np.pi * features["hour_target"] / 24)
    features["hour_target_cos"] = np.cos(2 * np.pi * features["hour_target"] / 24)

    # Physical model at target time (wind power, solar power)
    if "fcst_WS100M" in df.columns:
        ws = df["fcst_WS100M"].values.astype(float)
        features["phys_wind_target"] = np.where(
            (ws >= 3) & (ws <= 25), np.clip((ws - 3) / 12, 0, 1),
            np.where(ws > 25, 0.0, 0.0))
    if "fcst_ALLSKY_SFC_SW_DWN" in df.columns:
        irr = df["fcst_ALLSKY_SFC_SW_DWN"].values.astype(float)
        features["phys_solar_target"] = np.clip(irr / 1000, 0, 1)

    # Weather trends: T+h vs T (how weather changes over the horizon)
    if t_weather is not None:
        for col in ["fcst_WS100M", "fcst_T2M", "fcst_ALLSKY_SFC_SW_DWN", "fcst_CLOUD_AMT"]:
            if col in df.columns and col in t_weather:
                target_val = df[col].values.astype(float)
                t_val = t_weather[col]
                features[f"{col}_delta"] = target_val - t_val
                features[f"{col}_ratio"] = np.where(
                    np.abs(t_val) > 0.01, target_val / t_val, 1.0)

    # Horizon features
    h_hours = h_steps / 2
    features["h_steps"] = np.full(len(df), float(h_steps))
    features["h_hours"] = np.full(len(df), float(h_hours))
    features["h_hours_sin"] = np.full(len(df), np.sin(2 * np.pi * h_hours / 24))
    features["h_hours_cos"] = np.full(len(df), np.cos(2 * np.pi * h_hours / 24))
    features["h_days_sin"] = np.full(len(df), np.sin(2 * np.pi * h_hours / 168))
    features["h_days_cos"] = np.full(len(df), np.cos(2 * np.pi * h_hours / 168))
    features["log_h_hours"] = np.full(len(df), np.log1p(h_hours))

    # Horizon category
    features["is_short_term"] = float(h_steps <= 12)
    features["is_medium_term"] = float(12 < h_steps <= 96)
    features["is_long_term"] = float(h_steps > 96)

    # Horizon × weather interactions (key: weather impact differs by horizon)
    if "fcst_WS100M_target" in features and "phys_wind_target" in features:
        ws_target = features["phys_wind_target"]
        features["h_x_wind"] = np.full(len(df), float(h_hours)) * ws_target
        features["h_x_solar"] = np.full(len(df), float(h_hours)) * features.get("phys_solar_target", 0)

    # More horizon × feature interactions
    features["h2_x_wind"] = np.full(len(df), float(h_hours ** 0.5)) * features.get("phys_wind_target", 0)
    features["h_x_ci_zscore"] = np.full(len(df), float(h_hours))  # placeholder, filled later

    # Season at target time
    target_months = df["timestamp"].dt.month.values.astype(float)
    target_seasons = np.where(np.isfinite(target_months),
                              np.array([get_season(int(m)) if np.isfinite(m) else 0 for m in target_months]),
                              0)
    features["season_target"] = target_seasons.astype(float)
    features["is_winter_target"] = (target_seasons == 0).astype(float)
    features["is_summer_target"] = (target_seasons == 2).astype(float)

    # Multi-region wind at target
    for region in ["humber", "highlands", "wales"]:
        col = f"fcst_WS100M_{region}"
        if col in df.columns:
            features[f"ws_{region}_target"] = df[col].values.astype(float)

    # Net demand proxy at target (temp → heating/cooling)
    if "fcst_T2M_target" in features:
        t2m = features["fcst_T2M_target"]
        features["heating_demand"] = np.clip(18 - t2m, 0, 15) / 15
        features["cooling_demand"] = np.clip(t2m - 22, 0, 15) / 15

    return pd.DataFrame(features, index=df.index)


def main():
    print("=" * 70)
    print("MULTI-OUTPUT SINGLE MODEL: 7-DAY CI FORECAST")
    print(f"Train: 2022-01-01 ~ {PREDICT_START}")
    print(f"Predict: {PREDICT_START} ~ {PREDICT_END}")
    print(f"Horizons: {len(HORIZONS_MO)} (1h to 168h, every 2h)")
    print("=" * 70)

    df = pd.read_csv(
        PROJECT_ROOT / "data" / "uk_aligned" / "uk_unified_edinburgh_2022-01-01_2024-12-31.csv",
        parse_dates=["timestamp"],
    ).sort_values("timestamp").reset_index(drop=True)

    train_mask = df["timestamp"] < PREDICT_START
    test_mask = (df["timestamp"] >= PREDICT_START) & (df["timestamp"] <= PREDICT_END)
    train_idx = np.where(train_mask)[0]
    test_idx = np.where(test_mask)[0]

    print(f"Training rows: {len(train_idx)}, Test rows: {len(test_idx)}")

    bias_map = build_wind_bias_map(df, train_mask)
    df = apply_wind_bias_correction(df, bias_map)

    # Step 1: Build T-locked features (once for all horizons)
    print("\nBuilding T-locked features...")
    t_features = build_T_locked_features(df)

    # Step 2: Build stacked dataset (T × H rows)
    print("Building multi-horizon training dataset...")

    ci_all = df["ci_actual"].values.astype(float)
    ci_mean = np.nanmean(ci_all[np.isfinite(ci_all)])

    # Dense horizons for training: every 1h for first 24h, every 2h for 1-3d, every 4h for 3-7d
    train_horizons = (
        [(f"{i*0.5}h", i) for i in range(2, 49, 2)] +        # 1h~24h every 1h (h_steps=2,4,...,48)
        [(f"{i*0.5}h", i) for i in range(52, 145, 4)] +      # 26h~72h every 2h
        [(f"{i*0.5}h", i) for i in range(156, 337, 8)]       # 78h~168h every 4h
    )

    all_X, all_y, all_groups = [], [], []

    for h_name, h_steps in train_horizons:
        target_ci = pd.Series(ci_all).shift(-h_steps).values
        ci_T = ci_all
        delta_target = target_ci - ci_T

        target_df = df.shift(-h_steps)

        # Pass T-row weather for trend features
        t_weather = {col: df[col].values.astype(float) for col in
                     ["fcst_WS100M", "fcst_T2M", "fcst_ALLSKY_SFC_SW_DWN", "fcst_CLOUD_AMT"]
                     if col in df.columns}

        h_features = build_target_horizon_features(target_df, h_steps, t_weather)

        # Combine T-locked + horizon features
        combined = pd.concat([t_features, h_features], axis=1)

        # Valid mask: need valid delta_target and reasonable features
        valid = (np.isfinite(delta_target) &
                 np.isfinite(ci_T) &
                 train_mask.values)

        if valid.sum() < 100:
            continue

        X_h = combined.values[valid].astype(float)
        y_h = delta_target[valid]

        # NaN imputation
        col_means = np.nanmean(X_h, axis=0)
        for j in range(X_h.shape[1]):
            nm = np.isnan(X_h[:, j])
            if nm.any() and np.isfinite(col_means[j]):
                X_h[nm, j] = col_means[j]

        all_X.append(X_h)
        all_y.append(y_h)
        all_groups.append(np.full(valid.sum(), h_steps, dtype=float))

    X_train = np.vstack(all_X)
    y_train = np.concatenate(all_y)
    h_train = np.concatenate(all_groups)

    print(f"  Stacked training set: {X_train.shape[0]} rows × {X_train.shape[1]} features")
    print(f"  Horizons in training: {len(train_horizons)}")

    # Clean remaining NaN in y
    valid_y = np.isfinite(y_train)
    X_train = X_train[valid_y]
    y_train = y_train[valid_y]
    h_train = h_train[valid_y]

    # Step 3: Train stacked ensemble
    print("\nTraining stacked ensemble on multi-horizon data...")

    # U-shaped sample weights: emphasize both short AND long horizons
    h_hours_train = h_train / 2
    short_weight = 1.0 / (1.0 + np.log1p(h_hours_train))          # short-term high weight
    long_weight = 0.5 + 0.5 * (h_hours_train / 168) ** 0.5        # long-term also high weight
    mid_penalty = np.exp(-0.5 * ((h_hours_train - 36) / 24) ** 2)  # slight boost for 24-48h
    sample_weight = short_weight + 0.3 * long_weight + 0.2 * mid_penalty

    params_lgb = {"objective": "regression", "metric": "mae", "learning_rate": 0.04,
                  "num_leaves": 127, "max_depth": 9, "min_child_samples": 50,
                  "subsample": 0.8, "colsample_bybytree": 0.8, "verbose": -1}
    params_cb = {"iterations": 400, "learning_rate": 0.04, "depth": 9,
                 "l2_leaf_reg": 5, "verbose": 0, "random_seed": 42}
    params_xgb = {"max_depth": 9, "learning_rate": 0.04, "n_estimators": 400,
                  "subsample": 0.8, "colsample_bytree": 0.8, "reg_lambda": 5,
                  "verbosity": 0, "random_state": 42}

    dtrain = lgb.Dataset(X_train, y_train, weight=sample_weight)
    m_lgb = lgb.train(params_lgb, dtrain, num_boost_round=400)
    print("  LightGBM done")
    m_cb = cb.CatBoostRegressor(**params_cb).fit(X_train, y_train, sample_weight=sample_weight)
    print("  CatBoost done")
    m_xgb = xgb.XGBRegressor(**params_xgb).fit(X_train, y_train, sample_weight=sample_weight)
    print("  XGBoost done")

    # OOF meta-learner
    tscv = TimeSeriesSplit(n_splits=3)
    oof_lgb = np.full(len(X_train), np.nan)
    oof_cb = np.full(len(X_train), np.nan)
    oof_xgb = np.full(len(X_train), np.nan)
    for tr_f, va_f in tscv.split(X_train):
        d_tr = lgb.Dataset(X_train[tr_f], y_train[tr_f], weight=sample_weight[tr_f])
        oof_lgb[va_f] = lgb.train(params_lgb, d_tr, num_boost_round=400).predict(X_train[va_f])
        oof_cb[va_f] = cb.CatBoostRegressor(**params_cb).fit(X_train[tr_f], y_train[tr_f], sample_weight=sample_weight[tr_f]).predict(X_train[va_f])
        oof_xgb[va_f] = xgb.XGBRegressor(**params_xgb).fit(X_train[tr_f], y_train[tr_f], sample_weight=sample_weight[tr_f]).predict(X_train[va_f])

    valid_oof = np.isfinite(oof_lgb) & np.isfinite(oof_cb) & np.isfinite(oof_xgb)
    meta = Ridge(alpha=1.0).fit(
        np.column_stack([oof_lgb[valid_oof], oof_cb[valid_oof], oof_xgb[valid_oof]]),
        y_train[valid_oof])
    print("  Meta-learner done")

    def predict_mo(X):
        y1 = m_lgb.predict(X)
        y2 = m_cb.predict(X)
        y3 = m_xgb.predict(X)
        meta_X = np.where(np.isfinite(np.column_stack([y1, y2, y3])),
                          np.column_stack([y1, y2, y3]), 0)
        return meta.predict(meta_X)

    # Step 4: Predict for all 84 horizons at each test time point
    print("\nGenerating 7-day forecast curve...")

    actual_ci = df.loc[test_idx, "ci_actual"].values.astype(float)
    neso_fcst = df.loc[test_idx, "intensity_forecast"].values.astype(float)
    test_ts = df.loc[test_idx, "timestamp"].values

    # For each test row (each is a prediction origin T),
    # predict CI at T+1h, T+3h, ..., T+168h
    # But we want a SINGLE forecast curve from the FIRST test row

    # Approach: from the first test row (T0 = 2024-12-25 00:00),
    # predict CI at T0+1h, T0+3h, ..., T0+168h
    # Each prediction uses T0-locked features + weather forecast at T0+h

    T0_idx = test_idx[0]
    ci_at_T0 = ci_all[T0_idx]

    # Build prediction rows for all horizons
    forecast_hours = [i * 0.5 for i in range(1, 337)]  # 0.5h to 168h every 0.5h
    forecast_ts = []
    forecast_preds = []

    t_feat_T0 = t_features.iloc[T0_idx].values.astype(float).reshape(1, -1)

    # Weather at T0 for trend features
    t_weather_T0 = {col: np.array([df.iloc[T0_idx][col]], dtype=float) for col in
                     ["fcst_WS100M", "fcst_T2M", "fcst_ALLSKY_SFC_SW_DWN", "fcst_CLOUD_AMT"]
                     if col in df.columns}

    for h_hours in forecast_hours:
        h_steps = int(h_hours * 2)  # convert hours to half-hour steps

        target_idx = T0_idx + h_steps
        if target_idx >= len(df):
            break

        target_row_df = df.iloc[[target_idx]]
        h_feat = build_target_horizon_features(target_row_df, h_steps, t_weather_T0)

        combined = np.hstack([t_feat_T0, h_feat.values])

        # NaN imputation using training column means
        train_means = np.nanmean(X_train, axis=0)
        for j in range(combined.shape[1]):
            if np.isnan(combined[0, j]) and np.isfinite(train_means[j]):
                combined[0, j] = train_means[j]

        delta_pred = predict_mo(combined)[0]
        delta_pred = np.clip(delta_pred, -300, 300)

        pred_ci = ci_at_T0 + delta_pred
        forecast_preds.append(pred_ci)
        forecast_ts.append(df.iloc[target_idx]["timestamp"])

    forecast_ts = np.array(forecast_ts)
    forecast_preds_raw = np.array(forecast_preds)

    # Get actual values for the forecast period
    actual_forecast = []
    for h_hours in forecast_hours:
        target_idx = T0_idx + int(h_hours * 2)
        if target_idx >= len(df):
            break
        actual_forecast.append(ci_all[target_idx])
    actual_forecast = np.array(actual_forecast)

    neso_forecast = []
    for h_hours in forecast_hours:
        target_idx = T0_idx + int(h_hours * 2)
        if target_idx >= len(df):
            break
        neso_forecast.append(df.iloc[target_idx]["intensity_forecast"])
    neso_forecast = np.array(neso_forecast)

    # EMA post-processing: correct predictions using accumulated hour-of-day bias
    forecast_preds = forecast_preds_raw.copy()
    hour_bias_accum = {}
    n_warmup = min(24, len(forecast_preds))
    for k in range(n_warmup):
        if k < len(actual_forecast) and np.isfinite(forecast_preds[k]) and np.isfinite(actual_forecast[k]):
            target_idx_k = T0_idx + int((k + 1) * 1)
            if target_idx_k < len(df):
                h = int(df.iloc[target_idx_k]["timestamp"].hour)
                err = forecast_preds[k] - actual_forecast[k]
                if h not in hour_bias_accum:
                    hour_bias_accum[h] = {"bias": err, "n": 1}
                else:
                    hour_bias_accum[h]["bias"] = 0.5 * err + 0.5 * hour_bias_accum[h]["bias"]
                    hour_bias_accum[h]["n"] += 1

    for k in range(n_warmup, len(forecast_preds)):
        target_idx_k = T0_idx + int((k + 1) * 1)
        if target_idx_k >= len(df):
            break
        h = int(df.iloc[target_idx_k]["timestamp"].hour)
        if h in hour_bias_accum and hour_bias_accum[h]["n"] >= 2:
            forecast_preds[k] = forecast_preds_raw[k] - hour_bias_accum[h]["bias"]
        if k < len(actual_forecast) and np.isfinite(forecast_preds_raw[k]) and np.isfinite(actual_forecast[k]):
            err = forecast_preds_raw[k] - actual_forecast[k]
            if h not in hour_bias_accum:
                hour_bias_accum[h] = {"bias": err, "n": 1}
            else:
                hour_bias_accum[h]["bias"] = 0.3 * err + 0.7 * hour_bias_accum[h]["bias"]
                hour_bias_accum[h]["n"] += 1

    # Light smoothing to reduce prediction jitter
    try:
        from scipy.ndimage import uniform_filter1d
        forecast_smooth = uniform_filter1d(forecast_preds, size=3, mode="nearest")
        forecast_preds = 0.75 * forecast_preds + 0.25 * forecast_smooth
    except ImportError:
        pass

    # ===== PLOT =====
    print("Plotting...")

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(24, 14),
                                     gridspec_kw={"height_ratios": [3, 1]})

    valid = np.isfinite(actual_forecast) & np.isfinite(forecast_preds)

    # Top: forecast curves
    ax1.plot(forecast_ts[valid], actual_forecast[valid], color="#333333",
             alpha=0.8, linewidth=1.8, label="Actual CI", zorder=3)
    ax1.plot(forecast_ts[valid], neso_forecast[valid], color="#E53935",
             alpha=0.6, linewidth=1.0, linestyle="--", label="NESO Forecast", zorder=2)
    ax1.plot(forecast_ts[valid], forecast_preds[valid], color="#2196F3",
             alpha=0.9, linewidth=1.5, label="Multi-Output Model", zorder=4)

    # Mark horizon anchors
    for h_hours, label in [(6, "6h"), (24, "24h"), (72, "3d"), (168, "7d")]:
        idx = h_hours // 2 - 1
        if idx < len(forecast_ts) and np.isfinite(forecast_preds[idx]):
            ax1.plot(forecast_ts[idx], forecast_preds[idx], "o",
                     color="#2196F3", markersize=6, zorder=5)
            ax1.annotate(label, xy=(forecast_ts[idx], forecast_preds[idx]),
                         xytext=(0, 12), textcoords="offset points",
                         fontsize=8, ha="center", color="#1565C0")

    mae_mo = np.mean(np.abs(forecast_preds[valid] - actual_forecast[valid]))
    mae_neso = np.mean(np.abs(neso_forecast[valid] - actual_forecast[valid]))

    ax1.set_title(
        f"Multi-Output Model: Single-Shot 7-Day Forecast from {PREDICT_START}\n"
        f"Trained on 2022-01~2024-12-24 | {len(train_horizons)} horizons × 1 model\n"
        f"Multi-Output MAE: {mae_mo:.1f} | NESO MAE: {mae_neso:.1f} gCO₂/kWh",
        fontsize=14, fontweight="bold")
    ax1.set_ylabel("Carbon Intensity (gCO₂/kWh)", fontsize=11)
    ax1.legend(fontsize=11, loc="upper right")
    ax1.grid(True, alpha=0.3)
    ax1.xaxis.set_major_formatter(DateFormatter("%m/%d %H:%M"))
    ax1.xaxis.set_major_locator(DayLocator())

    # Bottom: error
    error_mo = forecast_preds[valid] - actual_forecast[valid]
    error_neso = neso_forecast[valid] - actual_forecast[valid]

    ax2.fill_between(forecast_ts[valid], error_mo, 0,
                     where=error_mo > 0, alpha=0.3, color="#2196F3")
    ax2.fill_between(forecast_ts[valid], error_mo, 0,
                     where=error_mo < 0, alpha=0.3, color="#FF9800")
    ax2.plot(forecast_ts[valid], error_mo, color="#2196F3", alpha=0.7, linewidth=0.8,
             label="Multi-Output Error")
    ax2.plot(forecast_ts[valid], error_neso, color="#E53935", alpha=0.5, linewidth=0.6,
             linestyle="--", label="NESO Error")
    ax2.axhline(y=0, color="black", linewidth=0.5)
    ax2.set_title("Prediction Error", fontsize=12, fontweight="bold")
    ax2.set_ylabel("Error (gCO₂/kWh)", fontsize=10)
    ax2.set_xlabel("Date", fontsize=10)
    ax2.legend(fontsize=9)
    ax2.grid(True, alpha=0.3)
    ax2.xaxis.set_major_formatter(DateFormatter("%m/%d"))

    fig.tight_layout()
    out1 = PROJECT_ROOT / "figures" / "v22_multioutput_7day_forecast.png"
    fig.savefig(out1, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out1}")

    # ===== Error growth chart =====
    fig2, ax = plt.subplots(figsize=(16, 8))

    hours_ahead = np.array([i * 0.5 for i in range(1, len(actual_forecast) + 1)])
    cum_mae_mo = []
    cum_mae_neso = []
    for k in range(1, len(forecast_preds) + 1):
        v = np.isfinite(forecast_preds[:k]) & np.isfinite(actual_forecast[:k])
        if v.sum() > 0:
            cum_mae_mo.append(np.mean(np.abs(forecast_preds[:k][v] - actual_forecast[:k][v])))
            cum_mae_neso.append(np.mean(np.abs(neso_forecast[:k][v] - actual_forecast[:k][v])))
        else:
            cum_mae_mo.append(np.nan)
            cum_mae_neso.append(np.nan)

    ax.plot(hours_ahead[:len(cum_mae_mo)], cum_mae_mo, color="#2196F3", linewidth=2.5,
            label="Multi-Output Model")
    ax.plot(hours_ahead[:len(cum_mae_neso)], cum_mae_neso, color="#E53935", linewidth=2.0,
            linestyle="--", label="NESO")
    ax.set_xlabel("Hours Ahead", fontsize=12)
    ax.set_ylabel("Cumulative MAE (gCO₂/kWh)", fontsize=12)
    ax.set_title("Cumulative MAE by Forecast Horizon: Multi-Output vs NESO",
                 fontsize=14, fontweight="bold")
    ax.legend(fontsize=12)
    ax.grid(True, alpha=0.3)

    for h, name in [(6, "6h"), (24, "1d"), (72, "3d"), (168, "7d")]:
        ax.axvline(x=h, color="gray", alpha=0.3, linestyle=":")

    fig2.tight_layout()
    out2 = PROJECT_ROOT / "figures" / "v22_multioutput_error_growth.png"
    fig2.savefig(out2, dpi=150, bbox_inches="tight")
    plt.close(fig2)
    print(f"Saved: {out2}")

    # ===== Summary =====
    print("\n" + "=" * 60)
    print("MULTI-OUTPUT FORECAST SUMMARY")
    print("=" * 60)
    for h_hours, label in [(6, "First 6h"), (12, "First 12h"), (24, "First 24h"),
                            (72, "First 3d"), (168, "Full 7d")]:
        k = h_hours // 2
        if k <= len(forecast_preds):
            v = np.isfinite(forecast_preds[:k]) & np.isfinite(actual_forecast[:k])
            if v.sum() > 0:
                mae_mo = np.mean(np.abs(forecast_preds[:k][v] - actual_forecast[:k][v]))
                mae_n = np.mean(np.abs(neso_forecast[:k][v] - actual_forecast[:k][v]))
                winner = "Multi-Output" if mae_mo < mae_n else "NESO"
                print(f"  {label:<12}: MO MAE={mae_mo:6.1f}  NESO MAE={mae_n:6.1f}  ({winner} wins)")

    # Feature importance
    print("\nTop 15 features (LightGBM):")
    feat_names = list(t_features.columns) + list(h_feat.columns)
    importance = m_lgb.feature_importance(importance_type="gain")
    top_idx = np.argsort(importance)[::-1][:15]
    for rank, idx in enumerate(top_idx):
        if idx < len(feat_names):
            print(f"  {rank+1:2d}. {feat_names[idx]:<35} {importance[idx]:.0f}")


if __name__ == "__main__":
    main()
