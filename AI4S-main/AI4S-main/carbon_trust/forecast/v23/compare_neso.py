#!/usr/bin/env python3
"""Plot v22 prediction vs NESO forecast vs actual CI.

Compares our model, NESO operational forecast, and ground truth
across multiple horizons on the 2024-H2 test period.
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

from carbon_trust.forecast.validate_v11_production import (
    build_wind_bias_map,
    apply_wind_bias_correction,
)
from carbon_trust.forecast.validate_v19_deep_features import (
    build_all_features,
    select_features,
    HORIZONS,
)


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
    oof_lgb = np.full(n, np.nan)
    oof_cb = np.full(n, np.nan)
    oof_xgb = np.full(n, np.nan)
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
        meta_X = np.column_stack([y_lgb, y_cb, y_xgb])
        meta_X = np.where(np.isfinite(meta_X), meta_X, 0)
        return meta.predict(meta_X)
    return (y_lgb + y_cb + y_xgb) / 3


def main():
    df = pd.read_csv(
        PROJECT_ROOT / "data" / "uk_aligned" / "uk_unified_edinburgh_2022-01-01_2024-12-31.csv",
        parse_dates=["timestamp"],
    ).sort_values("timestamp").reset_index(drop=True)

    train_end = "2024-06-30"
    test_start = "2024-07-01"
    test_end = "2024-12-31"
    train_mask = (df["timestamp"] <= train_end)
    test_mask = (df["timestamp"] >= test_start) & (df["timestamp"] <= test_end)
    train_idx = np.where(train_mask)[0]
    test_idx = np.where(test_mask)[0]
    tr = np.zeros(len(df), dtype=bool)
    tr[train_idx] = True

    bias_map = build_wind_bias_map(df, train_mask)
    df = apply_wind_bias_correction(df, bias_map)

    neso_all = df.loc[test_idx, "intensity_forecast"].values.astype(float)
    actual_all = df["ci_actual"].values.astype(float)

    # Select 4 representative horizons
    selected_horizons = [
        ("1h", 2), ("12h", 24), ("24h", 48), ("7d", 336)
    ]

    predictions = {}

    for h_name, h_steps in selected_horizons:
        print(f"Training {h_name} (h_steps={h_steps})...")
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

        # MAE comparison
        y_act = y_full[test_idx]
        valid_ours = np.isfinite(full_pred) & np.isfinite(y_act)
        valid_neso = np.isfinite(neso_all) & np.isfinite(y_act)

        mae_ours = np.mean(np.abs(full_pred[valid_ours] - y_act[valid_ours]))
        mae_neso = np.mean(np.abs(neso_all[valid_neso] - y_act[valid_neso]))
        print(f"  Ours MAE={mae_ours:.1f}, NESO MAE={mae_neso:.1f}")

    # ---- PLOT 1: First 2 weeks detail ----
    print("Plotting first 2 weeks...")
    viz_end = "2024-07-14"
    viz_mask = df.loc[test_idx, "timestamp"] <= viz_end
    viz_idx = test_idx[viz_mask.values]

    fig, axes = plt.subplots(2, 2, figsize=(28, 16))
    colors = {"1h": "#2196F3", "12h": "#4CAF50", "24h": "#FF9800", "7d": "#9C27B0"}

    for ax, (h_name, h_steps) in zip(axes.flat, selected_horizons):
        if h_name not in predictions:
            ax.set_visible(False)
            continue

        ts = df.loc[viz_idx, "timestamp"].values
        y_act = actual_all[test_idx][viz_mask.values]
        y_pred = predictions[h_name][viz_mask.values]
        y_neso = neso_all[viz_mask.values]

        valid = np.isfinite(y_pred) & np.isfinite(y_act) & np.isfinite(y_neso)

        ax.plot(ts[valid], y_act[valid], color="#333333", alpha=0.7,
                linewidth=1.2, label="Actual CI", zorder=3)
        ax.plot(ts[valid], y_neso[valid], color="#E53935", alpha=0.7,
                linewidth=1.0, linestyle="--", label="NESO Forecast", zorder=2)
        ax.plot(ts[valid], y_pred[valid], color=colors[h_name], alpha=0.85,
                linewidth=1.2, label=f"v22 {h_name} Prediction", zorder=4)

        mae_o = np.mean(np.abs(y_pred[valid] - y_act[valid]))
        mae_n = np.mean(np.abs(y_neso[valid] - y_act[valid]))
        ax.set_title(
            f"{h_name} Prediction — v22 MAE: {mae_o:.1f}  |  NESO MAE: {mae_n:.1f}",
            fontsize=13, fontweight="bold")
        ax.set_ylabel("CI (gCO₂/kWh)", fontsize=10)
        ax.legend(fontsize=9, loc="upper right")
        ax.grid(True, alpha=0.3)
        ax.xaxis.set_major_formatter(DateFormatter("%m/%d"))
        ax.xaxis.set_major_locator(DayLocator(interval=2))
        ax.tick_params(axis="x", rotation=45)

    fig.suptitle("v22 vs NESO vs Actual — 2024-07-01 to 2024-07-14",
                 fontsize=16, fontweight="bold", y=1.01)
    fig.tight_layout()
    out1 = PROJECT_ROOT / "figures" / "v22_vs_neso_2weeks.png"
    fig.savefig(out1, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out1}")

    # ---- PLOT 2: Full 6-month with rolling average ----
    print("Plotting full 6-month view...")
    fig2, axes2 = plt.subplots(2, 2, figsize=(28, 16))
    test_ts_full = df.loc[test_idx, "timestamp"].values

    for ax, (h_name, h_steps) in zip(axes2.flat, selected_horizons):
        if h_name not in predictions:
            ax.set_visible(False)
            continue

        y_act = actual_all[test_idx]
        y_pred = predictions[h_name]
        y_neso = neso_all
        valid = np.isfinite(y_pred) & np.isfinite(y_act) & np.isfinite(y_neso)

        ts_v = test_ts_full[valid]
        act_v = y_act[valid]
        pred_v = y_pred[valid]
        neso_v = y_neso[valid]

        # Light hourly
        ax.plot(ts_v, act_v, color="#333333", alpha=0.15, linewidth=0.3)
        ax.plot(ts_v, neso_v, color="#E53935", alpha=0.1, linewidth=0.3)

        # 7-day rolling average
        window = 48 * 7
        if len(act_v) > window:
            act_rm = pd.Series(act_v).rolling(window, min_periods=window // 2).mean().values
            pred_rm = pd.Series(pred_v).rolling(window, min_periods=window // 2).mean().values
            neso_rm = pd.Series(neso_v).rolling(window, min_periods=window // 2).mean().values

            ax.plot(ts_v, act_rm, color="#333333", alpha=0.9, linewidth=2.2, label="Actual (7d avg)")
            ax.plot(ts_v, neso_rm, color="#E53935", alpha=0.9, linewidth=2.0,
                    linestyle="--", label="NESO (7d avg)")
            ax.plot(ts_v, pred_rm, color=colors[h_name], alpha=0.9, linewidth=2.0,
                    label=f"v22 {h_name} (7d avg)")

        mae_o = np.mean(np.abs(pred_v - act_v))
        mae_n = np.mean(np.abs(neso_v - act_v))
        ax.set_title(
            f"{h_name} Full Period — v22 MAE: {mae_o:.1f}  |  NESO MAE: {mae_n:.1f}",
            fontsize=13, fontweight="bold")
        ax.set_ylabel("CI (gCO₂/kWh)", fontsize=10)
        ax.legend(fontsize=9, loc="upper right")
        ax.grid(True, alpha=0.3)
        ax.xaxis.set_major_formatter(DateFormatter("%Y-%m"))
        ax.tick_params(axis="x", rotation=45)

    fig2.suptitle("v22 vs NESO vs Actual — Full 2024-H2 (6 months)\n"
                  "Light: hourly, Bold: 7-day rolling average",
                  fontsize=16, fontweight="bold", y=1.02)
    fig2.tight_layout()
    out2 = PROJECT_ROOT / "figures" / "v22_vs_neso_full.png"
    fig2.savefig(out2, dpi=150, bbox_inches="tight")
    plt.close(fig2)
    print(f"Saved: {out2}")

    # ---- Export comparison data ----
    rows = []
    for h_name, h_steps in selected_horizons:
        if h_name not in predictions:
            continue
        y_act = actual_all[test_idx]
        y_pred = predictions[h_name]
        y_neso = neso_all
        valid = np.isfinite(y_pred) & np.isfinite(y_act) & np.isfinite(y_neso)

        mae_o = np.mean(np.abs(y_pred[valid] - y_act[valid]))
        mae_n = np.mean(np.abs(y_neso[valid] - y_act[valid]))
        r2_o = 1 - np.sum((y_pred[valid] - y_act[valid])**2) / np.sum((y_act[valid] - np.mean(y_act[valid]))**2)
        r2_n = 1 - np.sum((y_neso[valid] - y_act[valid])**2) / np.sum((y_act[valid] - np.mean(y_act[valid]))**2)

        rows.append({
            "horizon": h_name,
            "v22_mae": mae_o,
            "neso_mae": mae_n,
            "v22_r2": r2_o,
            "neso_r2": r2_n,
            "improvement_pct": (mae_n - mae_o) / mae_n * 100,
        })

    summary = pd.DataFrame(rows)
    csv_path = PROJECT_ROOT / "data" / "output" / "v22_vs_neso_comparison.csv"
    summary.to_csv(csv_path, index=False)
    print(f"\nSaved: {csv_path}")
    print("\n" + summary.to_string(index=False))


if __name__ == "__main__":
    main()
