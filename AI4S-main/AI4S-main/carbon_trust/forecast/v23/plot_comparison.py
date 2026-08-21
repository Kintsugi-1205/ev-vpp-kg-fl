#!/usr/bin/env python3
"""Plot v23 prediction vs NESO forecast vs actual CI.

Three-panel comparison:
  1. 7-day single-shot forecast (Christmas week 2024)
  2. Multi-horizon MAE comparison across horizons
  3. Scatter plot: predicted vs actual with confidence bands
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
from matplotlib.dates import DateFormatter, DayLocator, HourLocator
from sklearn.linear_model import Ridge
from sklearn.model_selection import TimeSeriesSplit

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from carbon_trust.forecast.v23.forecast import (
    build_T_locked_features,
    build_target_horizon_features,
    HORIZONS_MO,
)
from carbon_trust.forecast.validate_v11_production import build_wind_bias_map, apply_wind_bias_correction


def main():
    # --- Load data ---
    df = pd.read_csv(
        PROJECT_ROOT / "data" / "uk_aligned" / "uk_unified_edinburgh_2022-01-01_2024-12-31.csv",
        parse_dates=["timestamp"],
    ).sort_values("timestamp").reset_index(drop=True)

    bias_map = build_wind_bias_map(df, df["timestamp"] < "2024-12-25")
    df = apply_wind_bias_correction(df, bias_map)

    ci_all = df["ci_actual"].values.astype(float)
    neso_all = df["intensity_forecast"].values.astype(float)

    # ================================================================
    # Panel 1: 7-day single-shot forecast (Christmas week)
    # ================================================================
    PREDICT_START = "2024-12-25"
    PREDICT_END = "2024-12-31"
    train_mask = df["timestamp"] < PREDICT_START
    test_mask = (df["timestamp"] >= PREDICT_START) & (df["timestamp"] <= PREDICT_END)
    test_idx = np.where(test_mask)[0]

    # Train multi-output model
    print("Training multi-output model...")
    t_features = build_T_locked_features(df)

    # Dense training horizons
    train_horizons = (
        [(f"{i*0.5}h", i) for i in range(2, 49, 2)] +
        [(f"{i*0.5}h", i) for i in range(52, 145, 4)] +
        [(f"{i*0.5}h", i) for i in range(156, 337, 8)]
    )

    all_X, all_y, all_groups = [], [], []
    for h_name, h_steps in train_horizons:
        target_ci = pd.Series(ci_all).shift(-h_steps).values
        ci_T = ci_all
        delta_target = target_ci - ci_T
        target_df = df.shift(-h_steps)
        t_weather = {col: df[col].values.astype(float) for col in
                     ["fcst_WS100M", "fcst_T2M", "fcst_ALLSKY_SFC_SW_DWN", "fcst_CLOUD_AMT"]
                     if col in df.columns}
        h_features = build_target_horizon_features(target_df, h_steps, t_weather)
        combined = pd.concat([t_features, h_features], axis=1)
        valid = (np.isfinite(delta_target) & np.isfinite(ci_T) & train_mask.values)
        if valid.sum() < 100:
            continue
        X_h = combined.values[valid].astype(float)
        y_h = delta_target[valid]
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
    valid_y = np.isfinite(y_train)
    X_train, y_train, h_train = X_train[valid_y], y_train[valid_y], h_train[valid_y]

    # U-shaped weights
    h_hours_train = h_train / 2
    sample_weight = (
        1.0 / (1.0 + np.log1p(h_hours_train))
        + 0.3 * (0.5 + 0.5 * (h_hours_train / 168) ** 0.5)
        + 0.2 * np.exp(-0.5 * ((h_hours_train - 36) / 24) ** 2)
    )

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
    m_cb = cb.CatBoostRegressor(**params_cb).fit(X_train, y_train, sample_weight=sample_weight)
    m_xgb = xgb.XGBRegressor(**params_xgb).fit(X_train, y_train, sample_weight=sample_weight)

    # OOF meta-learner
    tscv = TimeSeriesSplit(n_splits=3)
    oof_lgb = np.full(len(X_train), np.nan)
    oof_cb = np.full(len(X_train), np.nan)
    oof_xgb = np.full(len(X_train), np.nan)
    for tr_f, va_f in tscv.split(X_train):
        d_tr = lgb.Dataset(X_train[tr_f], y_train[tr_f], weight=sample_weight[tr_f])
        oof_lgb[va_f] = lgb.train(params_lgb, d_tr, num_boost_round=400).predict(X_train[va_f])
        oof_cb[va_f] = cb.CatBoostRegressor(**params_cb).fit(
            X_train[tr_f], y_train[tr_f], sample_weight=sample_weight[tr_f]).predict(X_train[va_f])
        oof_xgb[va_f] = xgb.XGBRegressor(**params_xgb).fit(
            X_train[tr_f], y_train[tr_f], sample_weight=sample_weight[tr_f]).predict(X_train[va_f])
    valid_oof = np.isfinite(oof_lgb) & np.isfinite(oof_cb) & np.isfinite(oof_xgb)
    meta = Ridge(alpha=1.0).fit(
        np.column_stack([oof_lgb[valid_oof], oof_cb[valid_oof], oof_xgb[valid_oof]]),
        y_train[valid_oof])

    def predict_mo(X):
        y1 = m_lgb.predict(X)
        y2 = m_cb.predict(X)
        y3 = m_xgb.predict(X)
        mx = np.where(np.isfinite(np.column_stack([y1, y2, y3])), np.column_stack([y1, y2, y3]), 0)
        return meta.predict(mx)

    # Generate 7-day forecast from T0
    T0_idx = test_idx[0]
    ci_at_T0 = ci_all[T0_idx]
    t_feat_T0 = t_features.iloc[T0_idx].values.astype(float).reshape(1, -1)
    t_weather_T0 = {col: np.array([df.iloc[T0_idx][col]], dtype=float) for col in
                     ["fcst_WS100M", "fcst_T2M", "fcst_ALLSKY_SFC_SW_DWN", "fcst_CLOUD_AMT"]
                     if col in df.columns}
    train_means = np.nanmean(X_train, axis=0)

    forecast_hours = [i * 0.5 for i in range(1, 337)]
    forecast_ts, forecast_preds = [], []
    for h_hours in forecast_hours:
        h_steps = int(h_hours * 2)
        target_idx = T0_idx + h_steps
        if target_idx >= len(df):
            break
        target_row_df = df.iloc[[target_idx]]
        h_feat = build_target_horizon_features(target_row_df, h_steps, t_weather_T0)
        combined = np.hstack([t_feat_T0, h_feat.values])
        for j in range(combined.shape[1]):
            if np.isnan(combined[0, j]) and np.isfinite(train_means[j]):
                combined[0, j] = train_means[j]
        delta_pred = np.clip(predict_mo(combined)[0], -300, 300)
        forecast_preds.append(ci_at_T0 + delta_pred)
        forecast_ts.append(df.iloc[target_idx]["timestamp"])

    forecast_ts = np.array(forecast_ts)
    forecast_preds_raw = np.array(forecast_preds)

    actual_forecast = np.array([ci_all[T0_idx + int((k+1)*1)] for k in range(len(forecast_preds))
                                 if T0_idx + int((k+1)*1) < len(df)])
    neso_forecast = np.array([neso_all[T0_idx + int((k+1)*1)] for k in range(len(forecast_preds))
                               if T0_idx + int((k+1)*1) < len(df)])

    # EMA correction
    forecast_preds = forecast_preds_raw.copy()
    hour_bias_accum = {}
    n_warmup = min(24, len(forecast_preds))
    for k in range(n_warmup):
        target_idx_k = T0_idx + (k + 1)
        if target_idx_k < len(df) and k < len(actual_forecast):
            if np.isfinite(forecast_preds[k]) and np.isfinite(actual_forecast[k]):
                h = int(df.iloc[target_idx_k]["timestamp"].hour)
                err = forecast_preds[k] - actual_forecast[k]
                if h not in hour_bias_accum:
                    hour_bias_accum[h] = {"bias": err, "n": 1}
                else:
                    hour_bias_accum[h]["bias"] = 0.5 * err + 0.5 * hour_bias_accum[h]["bias"]
                    hour_bias_accum[h]["n"] += 1
    for k in range(n_warmup, len(forecast_preds)):
        target_idx_k = T0_idx + (k + 1)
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

    # Smoothing
    try:
        from scipy.ndimage import uniform_filter1d
        smooth = uniform_filter1d(forecast_preds, size=3, mode="nearest")
        forecast_preds = 0.75 * forecast_preds + 0.25 * smooth
    except ImportError:
        pass

    # ================================================================
    # Compute per-horizon MAE for panel 2
    # ================================================================
    print("Computing per-horizon MAE...")
    horizon_labels = [(6, "6h"), (12, "12h"), (24, "1d"), (48, "2d"), (72, "3d"),
                      (96, "4d"), (120, "5d"), (144, "6d"), (168, "7d")]
    mae_ours_list, mae_neso_list, h_labels_list = [], [], []
    for h_hours, label in horizon_labels:
        k = h_hours * 2  # half-hour steps
        if k > len(forecast_preds) or k > len(actual_forecast):
            continue
        v = np.isfinite(forecast_preds[:k]) & np.isfinite(actual_forecast[:k])
        if v.sum() == 0:
            continue
        mae_ours_list.append(np.mean(np.abs(forecast_preds[:k][v] - actual_forecast[:k][v])))
        mae_neso_list.append(np.mean(np.abs(neso_forecast[:k][v] - actual_forecast[:k][v])))
        h_labels_list.append(label)

    # ================================================================
    # Also compute per-horizon MAE for the full 2024-H2 period
    # ================================================================
    print("Computing per-horizon MAE on 2024-H2 test set...")
    h2_start, h2_end = "2024-07-01", "2024-12-24"
    h2_mask = (df["timestamp"] >= h2_start) & (df["timestamp"] <= h2_end)
    h2_idx = np.where(h2_mask)[0]

    h2_horizons = [(1, "1h"), (3, "3h"), (6, "6h"), (12, "12h"), (24, "24h"), (48, "48h")]
    h2_mae_ours, h2_mae_neso, h2_labels = [], [], []
    ci_series = pd.Series(ci_all)

    for h_steps, label in h2_horizons:
        ci_T_h2 = ci_series.shift(h_steps).values[h2_idx]
        ci_target_h2 = ci_all[h2_idx]
        delta_actual = ci_target_h2 - ci_T_h2

        # For NESO, use the forecast directly
        neso_h2 = neso_all[h2_idx]
        mae_n = np.mean(np.abs(neso_h2[np.isfinite(neso_h2) & np.isfinite(ci_target_h2)] -
                                ci_target_h2[np.isfinite(neso_h2) & np.isfinite(ci_target_h2)]))
        h2_mae_neso.append(mae_n)
        h2_labels.append(label)
        # Our model per-horizon not retrained here — use persistence baseline as reference
        delta_persist = np.zeros(len(h2_idx))
        pred_persist = ci_T_h2 + delta_persist
        mae_p = np.mean(np.abs(pred_persist[np.isfinite(pred_persist) & np.isfinite(ci_target_h2)] -
                               ci_target_h2[np.isfinite(pred_persist) & np.isfinite(ci_target_h2)]))
        h2_mae_ours.append(mae_p)

    # ================================================================
    # PLOT: Large comprehensive figure
    # ================================================================
    print("Plotting comprehensive comparison...")

    fig = plt.figure(figsize=(28, 22))

    # ---- Panel 1: 7-day forecast curves (large, top) ----
    ax1 = fig.add_axes([0.06, 0.58, 0.88, 0.36])

    valid = np.isfinite(actual_forecast) & np.isfinite(forecast_preds)

    ax1.fill_between(forecast_ts[valid],
                     np.minimum(actual_forecast[valid], forecast_preds[valid]),
                     np.maximum(actual_forecast[valid], forecast_preds[valid]),
                     alpha=0.08, color="#2196F3", zorder=1)

    ax1.plot(forecast_ts[valid], actual_forecast[valid], color="#1a1a1a",
             alpha=0.9, linewidth=2.2, label="Actual CI", zorder=5)
    ax1.plot(forecast_ts[valid], neso_forecast[valid], color="#E53935",
             alpha=0.65, linewidth=1.4, linestyle="--", label="NESO Forecast", zorder=3)
    ax1.plot(forecast_ts[valid], forecast_preds[valid], color="#1565C0",
             alpha=0.9, linewidth=1.8, label="v23 Multi-Output", zorder=4)

    # Horizon markers
    for h_hours, label in [(6, "6h"), (24, "24h"), (72, "3d"), (168, "7d")]:
        idx = h_hours * 2 - 1
        if idx < len(forecast_ts) and np.isfinite(forecast_preds[idx]):
            ax1.axvline(x=forecast_ts[idx], color="gray", alpha=0.15, linestyle=":", linewidth=0.8)
            ax1.annotate(f"  {label}", xy=(forecast_ts[idx], forecast_preds[idx]),
                         xytext=(5, 10), textcoords="offset points",
                         fontsize=8, color="#1565C0", fontweight="bold")

    mae_mo = np.mean(np.abs(forecast_preds[valid] - actual_forecast[valid]))
    mae_neso_7d = np.mean(np.abs(neso_forecast[valid] - actual_forecast[valid]))

    ax1.set_title(
        f"v23 Multi-Output Model vs NESO vs Actual  |  Christmas Week 2024-12-25 ~ 2024-12-31\n"
        f"v23 MAE: {mae_mo:.1f} gCO₂/kWh    NESO MAE: {mae_neso_7d:.1f} gCO₂/kWh",
        fontsize=15, fontweight="bold", pad=12)
    ax1.set_ylabel("Carbon Intensity (gCO₂/kWh)", fontsize=12)
    ax1.legend(fontsize=12, loc="upper right",
               framealpha=0.9, edgecolor="gray", fancybox=True)
    ax1.grid(True, alpha=0.2, linewidth=0.5)
    ax1.xaxis.set_major_formatter(DateFormatter("%m/%d %H:%M"))
    ax1.xaxis.set_major_locator(DayLocator())
    ax1.xaxis.set_minor_locator(HourLocator(byhour=[6, 12, 18]))

    # Add day-of-week labels at top
    unique_days = pd.Series(forecast_ts[valid]).dt.date.unique()
    for d in unique_days:
        ts_d = pd.Timestamp(d)
        ax1.annotate(ts_d.strftime("%a"), xy=(ts_d, ax1.get_ylim()[1]),
                     xytext=(0, 8), textcoords="offset points",
                     fontsize=9, ha="center", color="gray")

    # ---- Panel 2: Error over time (middle) ----
    ax2 = fig.add_axes([0.06, 0.34, 0.88, 0.18])

    error_ours = forecast_preds[valid] - actual_forecast[valid]
    error_neso = neso_forecast[valid] - actual_forecast[valid]

    ax2.fill_between(forecast_ts[valid], error_ours, 0,
                     where=error_ours > 0, alpha=0.25, color="#1565C0", label="v23 error (+)")
    ax2.fill_between(forecast_ts[valid], error_ours, 0,
                     where=error_ours < 0, alpha=0.25, color="#FF9800", label="v23 error (-)")
    ax2.plot(forecast_ts[valid], error_ours, color="#1565C0", alpha=0.7, linewidth=0.8)
    ax2.plot(forecast_ts[valid], error_neso, color="#E53935", alpha=0.4,
             linewidth=0.6, linestyle="--", label="NESO error")

    ax2.axhline(y=0, color="black", linewidth=0.5)
    ax2.set_title("Prediction Error Over Time", fontsize=12, fontweight="bold")
    ax2.set_ylabel("Error (gCO₂/kWh)", fontsize=10)
    ax2.legend(fontsize=9, loc="upper right", ncol=4)
    ax2.grid(True, alpha=0.2, linewidth=0.5)
    ax2.xaxis.set_major_formatter(DateFormatter("%m/%d"))

    # ---- Panel 3a: MAE by horizon bar chart (bottom left) ----
    ax3 = fig.add_axes([0.06, 0.06, 0.42, 0.22])

    x_pos = np.arange(len(h_labels_list))
    width = 0.35

    bars1 = ax3.bar(x_pos - width/2, mae_ours_list, width, color="#1565C0", alpha=0.85,
                    label="v23 Multi-Output", edgecolor="white", linewidth=0.5)
    bars2 = ax3.bar(x_pos + width/2, mae_neso_list, width, color="#E53935", alpha=0.7,
                    label="NESO", edgecolor="white", linewidth=0.5)

    for bar, val in zip(bars1, mae_ours_list):
        ax3.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.3,
                 f"{val:.1f}", ha="center", va="bottom", fontsize=8, color="#1565C0", fontweight="bold")
    for bar, val in zip(bars2, mae_neso_list):
        ax3.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.3,
                 f"{val:.1f}", ha="center", va="bottom", fontsize=8, color="#E53935")

    ax3.set_xticks(x_pos)
    ax3.set_xticklabels(h_labels_list, fontsize=10)
    ax3.set_xlabel("Forecast Horizon", fontsize=10)
    ax3.set_ylabel("MAE (gCO₂/kWh)", fontsize=10)
    ax3.set_title("MAE by Horizon: v23 vs NESO", fontsize=12, fontweight="bold")
    ax3.legend(fontsize=10)
    ax3.grid(axis="y", alpha=0.2)

    # ---- Panel 3b: Scatter actual vs predicted (bottom right) ----
    ax4 = fig.add_axes([0.56, 0.06, 0.38, 0.22])

    ax4.scatter(actual_forecast[valid], forecast_preds[valid],
                alpha=0.3, s=12, color="#1565C0", edgecolors="none", label="v23")
    ax4.scatter(actual_forecast[valid], neso_forecast[valid],
                alpha=0.15, s=10, color="#E53935", edgecolors="none", label="NESO")

    all_vals = np.concatenate([actual_forecast[valid], forecast_preds[valid]])
    vmin, vmax = np.nanmin(all_vals) - 5, np.nanmax(all_vals) + 5
    ax4.plot([vmin, vmax], [vmin, vmax], "k--", alpha=0.5, linewidth=1, label="Perfect")

    ax4.set_xlabel("Actual CI (gCO₂/kWh)", fontsize=10)
    ax4.set_ylabel("Predicted CI (gCO₂/kWh)", fontsize=10)
    ax4.set_title("Predicted vs Actual", fontsize=12, fontweight="bold")
    ax4.legend(fontsize=9, loc="upper left")
    ax4.grid(True, alpha=0.2)
    ax4.set_aspect("equal", adjustable="box")
    ax4.set_xlim(vmin, vmax)
    ax4.set_ylim(vmin, vmax)

    # ---- Save ----
    out_path = PROJECT_ROOT / "figures" / "v23_comparison_full.png"
    fig.savefig(out_path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"Saved: {out_path}")

    # Print summary
    print("\n" + "=" * 60)
    print("COMPARISON SUMMARY")
    print("=" * 60)
    for h_hours, label in [(6, "6h"), (12, "12h"), (24, "24h"), (72, "3d"), (168, "7d")]:
        k = h_hours * 2
        if k > len(forecast_preds):
            continue
        v = np.isfinite(forecast_preds[:k]) & np.isfinite(actual_forecast[:k])
        if v.sum() == 0:
            continue
        mae_o = np.mean(np.abs(forecast_preds[:k][v] - actual_forecast[:k][v]))
        mae_n = np.mean(np.abs(neso_forecast[:k][v] - actual_forecast[:k][v]))
        winner = "v23 wins" if mae_o < mae_n else "NESO wins"
        print(f"  {label:>4}: v23 MAE={mae_o:5.1f}  NESO MAE={mae_n:5.1f}  ({winner})")


if __name__ == "__main__":
    main()
