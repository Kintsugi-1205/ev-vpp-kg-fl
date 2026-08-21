#!/usr/bin/env python3
"""Forecast 7-day CI using all available data (2022-01 ~ 2024-12-24).

Predict 2024-12-25 ~ 2024-12-31 and plot actual vs predicted vs NESO.
This simulates a real deployment scenario: train on everything up to today,
predict the next 7 days.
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
from matplotlib.dates import DateFormatter, HourLocator, DayLocator
from sklearn.linear_model import Ridge
from sklearn.model_selection import TimeSeriesSplit

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from carbon_trust.forecast.validate_v11_production import (
    build_wind_bias_map,
    apply_wind_bias_correction,
)
from carbon_trust.forecast.validate_v19_deep_features import (
    build_all_features,
    select_features,
    HORIZONS,
)

# Prediction target: 2024-12-25 ~ 2024-12-31
PREDICT_START = "2024-12-25"
PREDICT_END = "2024-12-31"


def get_season(month):
    if month in [12, 1, 2]: return 0
    if month in [3, 4, 5]: return 1
    if month in [6, 7, 8]: return 2
    return 3


def build_seasonal_features(dff, train_mask, h_steps):
    ci = dff["ci_actual"].values.astype(float)
    hours = dff["timestamp"].dt.hour.values
    months = dff["timestamp"].dt.month.values
    seasons = np.array([get_season(m) for m in months])
    ci_at_T = pd.Series(ci).shift(h_steps).values

    train_ci = np.where(train_mask & np.isfinite(ci_at_T), ci_at_T, np.nan)
    train_seasons = np.where(train_mask, seasons, -1)
    train_hours = np.where(train_mask, hours, -1)

    seasonal_stats = {}
    for s in range(4):
        for h in range(24):
            mask = (train_seasons == s) & (train_hours == h)
            vals = train_ci[mask]
            vals = vals[np.isfinite(vals)]
            seasonal_stats[(s, h)] = (
                {"mean": np.mean(vals), "std": max(np.std(vals), 1.0)}
                if len(vals) >= 10 else None
            )

    season_only = {}
    for s in range(4):
        vals = train_ci[train_seasons == s]
        vals = vals[np.isfinite(vals)]
        season_only[s] = (
            {"mean": np.mean(vals), "std": max(np.std(vals), 1.0)}
            if len(vals) >= 10
            else {"mean": np.nanmean(ci[np.isfinite(ci)]), "std": 30.0}
        )

    seasonal_mean = np.full(len(dff), np.nan)
    seasonal_std = np.full(len(dff), np.nan)
    for i in range(len(dff)):
        key = (seasons[i], int(hours[i]))
        st = seasonal_stats.get(key)
        if st is not None:
            seasonal_mean[i] = st["mean"]
            seasonal_std[i] = st["std"]
        else:
            seasonal_mean[i] = season_only[seasons[i]]["mean"]
            seasonal_std[i] = season_only[seasons[i]]["std"]

    dff["ci_seasonal_anomaly"] = np.where(
        np.isfinite(ci_at_T) & np.isfinite(seasonal_mean),
        ci_at_T - seasonal_mean, np.nan)
    dff["ci_seasonal_zscore"] = np.where(
        np.isfinite(ci_at_T) & np.isfinite(seasonal_mean) & (seasonal_std > 0),
        (ci_at_T - seasonal_mean) / seasonal_std, np.nan)

    if "fcst_WS100M" in dff.columns:
        ws = dff["fcst_WS100M"].values.astype(float)
        ws_at_T = pd.Series(ws).shift(h_steps).values
        train_ws = np.where(train_mask & np.isfinite(ws_at_T), ws_at_T, np.nan)
        ws_seasonal = {}
        for s in range(4):
            vals = train_ws[train_seasons == s]
            vals = vals[np.isfinite(vals)]
            ws_seasonal[s] = np.mean(vals) if len(vals) >= 10 else np.nanmean(ws[np.isfinite(ws)])
        ws_mean_arr = np.array([ws_seasonal[s] for s in seasons])
        dff["ws_seasonal_anomaly"] = np.where(
            np.isfinite(ws_at_T) & np.isfinite(ws_mean_arr),
            ws_at_T - ws_mean_arr, np.nan)

    dff["season_id"] = seasons.astype(float)
    dff["hour_season"] = hours.astype(float) * 10 + seasons.astype(float)
    return dff


def online_seasonal_calibration(y_pred, y_actual, months, hours, alpha=0.15):
    seasons = np.array([get_season(m) for m in months])
    corrected = y_pred.copy()
    accum = {}
    for i in range(len(y_pred)):
        s, h = int(seasons[i]), int(hours[i])
        key = (s, h)
        if key in accum and accum[key]["n"] >= 3:
            corrected[i] = y_pred[i] - accum[key]["bias"]
        if np.isfinite(y_actual[i]) and np.isfinite(y_pred[i]):
            residual = y_pred[i] - y_actual[i]
            if key not in accum:
                accum[key] = {"bias": residual, "n": 1}
            else:
                accum[key]["bias"] = alpha * residual + (1 - alpha) * accum[key]["bias"]
                accum[key]["n"] += 1
    return corrected


def train_stacked(X_tr, y_tr, num_rounds=300):
    params_lgb = {"objective": "regression", "metric": "mae", "learning_rate": 0.05,
                  "num_leaves": 63, "max_depth": 7, "min_child_samples": 30,
                  "subsample": 0.8, "colsample_bybytree": 0.8, "verbose": -1}
    params_cb = {"iterations": num_rounds, "learning_rate": 0.05, "depth": 7,
                 "l2_leaf_reg": 3, "verbose": 0, "random_seed": 42}
    params_xgb = {"max_depth": 7, "learning_rate": 0.05, "n_estimators": num_rounds,
                  "subsample": 0.8, "colsample_bytree": 0.8, "reg_lambda": 3,
                  "verbosity": 0, "random_state": 42}

    dtrain = lgb.Dataset(X_tr, y_tr)
    m_lgb = lgb.train(params_lgb, dtrain, num_boost_round=num_rounds)
    m_cb = cb.CatBoostRegressor(**params_cb).fit(X_tr, y_tr)
    m_xgb = xgb.XGBRegressor(**params_xgb).fit(X_tr, y_tr)

    tscv = TimeSeriesSplit(n_splits=3)
    n = len(X_tr)
    oof_lgb, oof_cb, oof_xgb = np.full(n, np.nan), np.full(n, np.nan), np.full(n, np.nan)
    for tr_f, va_f in tscv.split(X_tr):
        d_tr = lgb.Dataset(X_tr[tr_f], y_tr[tr_f])
        m1 = lgb.train(params_lgb, d_tr, num_boost_round=num_rounds)
        m2 = cb.CatBoostRegressor(**params_cb).fit(X_tr[tr_f], y_tr[tr_f])
        m3 = xgb.XGBRegressor(**params_xgb).fit(X_tr[tr_f], y_tr[tr_f])
        oof_lgb[va_f] = m1.predict(X_tr[va_f])
        oof_cb[va_f] = m2.predict(X_tr[va_f])
        oof_xgb[va_f] = m3.predict(X_tr[va_f])

    valid = np.isfinite(oof_lgb) & np.isfinite(oof_cb) & np.isfinite(oof_xgb)
    meta = None
    if valid.sum() >= 50:
        meta_X = np.column_stack([oof_lgb[valid], oof_cb[valid], oof_xgb[valid]])
        meta = Ridge(alpha=1.0).fit(meta_X, y_tr[valid])
    return (m_lgb, m_cb, m_xgb), meta


def predict_stacked(models, meta, X_te):
    y_lgb = models[0].predict(X_te)
    y_cb = models[1].predict(X_te)
    y_xgb = models[2].predict(X_te)
    if meta is not None:
        meta_X = np.where(np.isfinite(np.column_stack([y_lgb, y_cb, y_xgb])),
                          np.column_stack([y_lgb, y_cb, y_xgb]), 0)
        return meta.predict(meta_X)
    return (y_lgb + y_cb + y_xgb) / 3


def main():
    print("=" * 70)
    print("7-DAY CI FORECAST SIMULATION")
    print(f"Train: 2022-01-01 ~ day before {PREDICT_START}")
    print(f"Predict: {PREDICT_START} ~ {PREDICT_END}")
    print("=" * 70)

    df = pd.read_csv(
        PROJECT_ROOT / "data" / "uk_aligned" / "uk_unified_edinburgh_2022-01-01_2024-12-31.csv",
        parse_dates=["timestamp"],
    ).sort_values("timestamp").reset_index(drop=True)

    train_mask = df["timestamp"] < PREDICT_START
    test_mask = (df["timestamp"] >= PREDICT_START) & (df["timestamp"] <= PREDICT_END)
    train_idx = np.where(train_mask)[0]
    test_idx = np.where(test_mask)[0]
    tr = np.zeros(len(df), dtype=bool)
    tr[train_idx] = True

    print(f"Training rows: {len(train_idx)} ({len(train_idx)/48:.0f} days, {len(train_idx)/48/365:.1f} years)")
    print(f"Test rows: {len(test_idx)} ({len(test_idx)/48:.0f} days)")

    bias_map = build_wind_bias_map(df, train_mask)
    df = apply_wind_bias_correction(df, bias_map)

    actual_all = df["ci_actual"].values.astype(float)
    neso_all = df["intensity_forecast"].values.astype(float)
    test_ts = df.loc[test_idx, "timestamp"].values

    # Use all 8 horizons
    predictions = {}
    for h_name, h_steps in HORIZONS:
        print(f"\n  Training {h_name} (h_steps={h_steps})...")
        dff, all_cols, groups = build_all_features(df.copy(), h_steps)
        dff = build_seasonal_features(dff, tr, h_steps)

        ci = dff["ci_actual"].values.astype(float)
        ci_mean = np.nanmean(ci[np.isfinite(ci)])
        y_full = np.where(np.isfinite(ci), ci, ci_mean)
        ci_at_T = pd.Series(ci).shift(h_steps).values
        ci_at_T = np.where(np.isfinite(ci_at_T), ci_at_T, ci_mean)

        dff["ci_current"] = np.where(np.isfinite(ci_at_T), ci_at_T, np.nan)
        for lag_name, lag_steps in [("1h", 2), ("3h", 6), ("6h", 12)]:
            ci_lag_k = pd.Series(ci).shift(h_steps + lag_steps).values
            dff[f"ci_vel_{lag_name}"] = np.where(
                np.isfinite(ci_at_T) & np.isfinite(ci_lag_k),
                ci_at_T - ci_lag_k, np.nan)

        ml_cols = select_features(all_cols, groups, h_steps)
        extra_cols = [c for c in dff.columns if c.startswith((
            "ci_vel_", "ci_current", "ci_seasonal", "ws_seasonal",
            "season_id", "hour_season"))]
        ml_cols = list(set(ml_cols + [c for c in extra_cols if c in dff.columns]))
        ml_cols = [c for c in ml_cols if c in dff.columns]

        delta_full = y_full - ci_at_T
        X = dff[ml_cols].values.astype(float)
        X_tr_arr, X_te_arr = X[tr], X[test_idx]
        y_tr_delta = delta_full[tr]

        m_tr = ~np.isnan(X_tr_arr).any(axis=1) & np.isfinite(y_tr_delta)
        m_te = ~np.isnan(X_te_arr).any(axis=1) & np.isfinite(delta_full[test_idx])

        if m_tr.sum() < 200:
            print(f"    SKIP: insufficient valid training rows")
            continue

        X_tr_v = X_tr_arr[m_tr]
        y_tr_v = y_tr_delta[m_tr]
        X_te_v = X_te_arr[m_te]

        for X_arr in [X_tr_v, X_te_v]:
            if X_arr.shape[1] > 0:
                col_means = np.nanmean(X_arr, axis=0)
                for j in range(X_arr.shape[1]):
                    nan_mask = np.isnan(X_arr[:, j])
                    if nan_mask.any() and np.isfinite(col_means[j]):
                        X_arr[nan_mask, j] = col_means[j]

        models, meta = train_stacked(X_tr_v, y_tr_v)
        y_delta_pred = predict_stacked(models, meta, X_te_v)
        ci_T_te = ci_at_T[test_idx][m_te]
        y_abs_pred = ci_T_te + np.clip(y_delta_pred, -300, 300)

        test_hours = df.loc[test_mask, "timestamp"].dt.hour.values
        test_months = df.loc[test_mask, "timestamp"].dt.month.values
        y_calibrated = online_seasonal_calibration(
            y_abs_pred, y_full[test_idx][m_te],
            test_months[m_te], test_hours[m_te], alpha=0.15)

        full_pred = np.full(len(test_idx), np.nan)
        full_pred[m_te] = y_calibrated
        predictions[h_name] = full_pred

        y_act = y_full[test_idx]
        valid = np.isfinite(full_pred) & np.isfinite(y_act)
        mae = np.mean(np.abs(full_pred[valid] - y_act[valid]))
        print(f"    MAE: {mae:.1f}")

    # ===== PLOT: All horizons + NESO + Actual =====
    print("\nGenerating forecast plot...")

    fig, axes = plt.subplots(4, 2, figsize=(28, 24))
    horizon_colors = {
        "1h": "#2196F3", "6h": "#00BCD4", "12h": "#4CAF50", "24h": "#FF9800",
        "2d": "#FF5722", "3d": "#9C27B0", "5d": "#795548", "7d": "#E91E63",
    }

    for ax, (h_name, h_steps) in zip(axes.flat, HORIZONS):
        if h_name not in predictions:
            ax.set_visible(False)
            continue

        y_act = actual_all[test_idx]
        y_pred = predictions[h_name]
        y_neso = neso_all[test_idx]
        valid = np.isfinite(y_pred) & np.isfinite(y_act) & np.isfinite(y_neso)

        ax.fill_between(
            test_ts[valid],
            np.minimum(y_pred[valid], y_act[valid]),
            np.maximum(y_pred[valid], y_act[valid]),
            alpha=0.15, color=horizon_colors[h_name])

        ax.plot(test_ts[valid], y_act[valid], color="#333333", alpha=0.8,
                linewidth=1.5, label="Actual CI", zorder=3)
        ax.plot(test_ts[valid], y_neso[valid], color="#E53935", alpha=0.6,
                linewidth=1.0, linestyle="--", label="NESO Forecast", zorder=2)
        ax.plot(test_ts[valid], y_pred[valid], color=horizon_colors[h_name], alpha=0.9,
                linewidth=1.3, label=f"v22 {h_name}", zorder=4)

        mae_o = np.mean(np.abs(y_pred[valid] - y_act[valid]))
        mae_n = np.mean(np.abs(y_neso[valid] - y_act[valid]))
        ax.set_title(
            f"{h_name} (h={h_steps}) — v22: {mae_o:.1f} | NESO: {mae_n:.1f} gCO₂/kWh",
            fontsize=12, fontweight="bold")
        ax.set_ylabel("CI (gCO₂/kWh)", fontsize=9)
        ax.legend(fontsize=8, loc="upper right")
        ax.grid(True, alpha=0.3)
        ax.xaxis.set_major_formatter(DateFormatter("%m/%d %H:%M"))
        ax.xaxis.set_major_locator(DayLocator())
        ax.xaxis.set_minor_locator(HourLocator(byhour=[6, 12, 18]))
        ax.tick_params(axis="x", rotation=30, labelsize=8)

    fig.suptitle(
        f"7-Day CI Forecast Simulation\n"
        f"Trained: 2022-01-01 ~ 2024-12-24 ({len(train_idx)} rows, ~3 years)  |  "
        f"Predicted: {PREDICT_START} ~ {PREDICT_END}",
        fontsize=15, fontweight="bold", y=1.01)
    fig.tight_layout()

    out_path = PROJECT_ROOT / "figures" / "v22_7day_forecast_simulation.png"
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out_path}")

    # ===== Summary plot: single panel with key horizons =====
    print("Generating summary plot...")
    fig2, ax2 = plt.subplots(figsize=(28, 10))

    y_act = actual_all[test_idx]
    y_neso = neso_all[test_idx]

    ax2.plot(test_ts, y_act, color="#333333", alpha=0.8, linewidth=1.8,
             label="Actual CI", zorder=3)
    ax2.plot(test_ts, y_neso, color="#E53935", alpha=0.5, linewidth=1.2,
             linestyle="--", label="NESO Forecast", zorder=2)

    for h_name in ["1h", "24h", "7d"]:
        if h_name not in predictions:
            continue
        y_pred = predictions[h_name]
        valid = np.isfinite(y_pred) & np.isfinite(y_act)
        mae = np.mean(np.abs(y_pred[valid] - y_act[valid]))
        ax2.plot(test_ts[valid], y_pred[valid],
                 color=horizon_colors[h_name], alpha=0.85, linewidth=1.3,
                 label=f"v22 {h_name} (MAE={mae:.1f})", zorder=4)

    ax2.set_title(
        f"7-Day CI Forecast: Actual vs v22 vs NESO\n"
        f"Training: 2022-01-01 ~ 2024-12-24  |  Forecast: {PREDICT_START} ~ {PREDICT_END}",
        fontsize=14, fontweight="bold")
    ax2.set_ylabel("Carbon Intensity (gCO₂/kWh)", fontsize=11)
    ax2.set_xlabel("Date", fontsize=11)
    ax2.legend(fontsize=11, loc="upper right")
    ax2.grid(True, alpha=0.3)
    ax2.xaxis.set_major_formatter(DateFormatter("%m/%d"))
    ax2.xaxis.set_major_locator(DayLocator())
    ax2.tick_params(axis="x", rotation=30)

    fig2.tight_layout()
    out_path2 = PROJECT_ROOT / "figures" / "v22_7day_forecast_summary.png"
    fig2.savefig(out_path2, dpi=150, bbox_inches="tight")
    plt.close(fig2)
    print(f"Saved: {out_path2}")

    # ===== Export predictions =====
    rows = []
    for i, ts in enumerate(test_ts):
        row = {"timestamp": ts, "actual_ci": actual_all[test_idx[i]],
               "neso_forecast": neso_all[test_idx[i]]}
        for h_name, _ in HORIZONS:
            if h_name in predictions:
                row[f"pred_{h_name}"] = predictions[h_name][i]
        rows.append(row)

    pred_df = pd.DataFrame(rows)
    csv_path = PROJECT_ROOT / "data" / "output" / "v22_7day_forecast_predictions.csv"
    pred_df.to_csv(csv_path, index=False)
    print(f"Saved: {csv_path}")

    # Print summary table
    print("\n" + "=" * 60)
    print(f"FORECAST SUMMARY: {PREDICT_START} ~ {PREDICT_END}")
    print("=" * 60)
    print(f"{'Horizon':<10} {'v22 MAE':>10} {'NESO MAE':>10} {'v22 vs NESO':>12}")
    print("-" * 45)
    for h_name, _ in HORIZONS:
        if h_name not in predictions:
            continue
        y_pred = predictions[h_name]
        valid = np.isfinite(y_pred) & np.isfinite(actual_all[test_idx])
        mae_o = np.mean(np.abs(y_pred[valid] - actual_all[test_idx][valid]))
        mae_n = np.mean(np.abs(neso_all[test_idx][valid] - actual_all[test_idx][valid]))
        diff = f"+{((mae_o - mae_n) / mae_n * 100):.0f}%" if mae_o > mae_n else f"{((mae_o - mae_n) / mae_n * 100):.0f}%"
        print(f"{h_name:<10} {mae_o:>10.1f} {mae_n:>10.1f} {diff:>12}")


if __name__ == "__main__":
    main()
