#!/usr/bin/env python3
"""Walk-forward validation for v22 CI prediction with expanding windows.

Training always starts from 2022-01-01 (longest possible).
7 test windows covering all seasons across 2023-2024.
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

# Expanding window test periods — train always starts at 2022-01-01
WF_WINDOWS = [
    ("2023-summer",  "2022-01-01", "2023-05-31", "2023-06-01", "2023-06-30"),
    ("2023-autumn",  "2022-01-01", "2023-08-31", "2023-09-01", "2023-09-30"),
    ("2023-winter",  "2022-01-01", "2023-11-30", "2023-12-01", "2023-12-31"),
    ("2024-spring",  "2022-01-01", "2024-02-29", "2024-03-01", "2024-03-31"),
    ("2024-summer",  "2022-01-01", "2024-05-31", "2024-06-01", "2024-06-30"),
    ("2024-autumn",  "2022-01-01", "2024-08-31", "2024-09-01", "2024-09-30"),
    ("2024-winter",  "2022-01-01", "2024-11-30", "2024-12-01", "2024-12-31"),
]


def get_season(month: int) -> int:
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
            if len(vals) >= 10:
                seasonal_stats[(s, h)] = {"mean": np.mean(vals), "std": max(np.std(vals), 1.0)}
            else:
                seasonal_stats[(s, h)] = None

    season_only = {}
    for s in range(4):
        mask = train_seasons == s
        vals = train_ci[mask]
        vals = vals[np.isfinite(vals)]
        if len(vals) >= 10:
            season_only[s] = {"mean": np.mean(vals), "std": max(np.std(vals), 1.0)}
        else:
            season_only[s] = {"mean": np.nanmean(ci[np.isfinite(ci)]), "std": 30.0}

    seasonal_mean = np.full(len(dff), np.nan)
    seasonal_std = np.full(len(dff), np.nan)
    for i in range(len(dff)):
        key = (seasons[i], int(hours[i]))
        if key in seasonal_stats and seasonal_stats[key] is not None:
            seasonal_mean[i] = seasonal_stats[key]["mean"]
            seasonal_std[i] = seasonal_stats[key]["std"]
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
            if len(vals) >= 10:
                ws_seasonal[s] = np.mean(vals)
            else:
                ws_seasonal[s] = np.nanmean(ws[np.isfinite(ws)])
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


def train_stacked(X_tr, y_tr, sample_weight=None, num_rounds=300):
    params_lgb = {"objective": "regression", "metric": "mae", "learning_rate": 0.05,
                  "num_leaves": 63, "max_depth": 7, "min_child_samples": 30,
                  "subsample": 0.8, "colsample_bybytree": 0.8, "verbose": -1}
    params_cb = {"iterations": num_rounds, "learning_rate": 0.05, "depth": 7,
                 "l2_leaf_reg": 3, "verbose": 0, "random_seed": 42}
    params_xgb = {"max_depth": 7, "learning_rate": 0.05, "n_estimators": num_rounds,
                  "subsample": 0.8, "colsample_bytree": 0.8, "reg_lambda": 3,
                  "verbosity": 0, "random_state": 42}

    dtrain = lgb.Dataset(X_tr, y_tr, weight=sample_weight)
    m_lgb = lgb.train(params_lgb, dtrain, num_boost_round=num_rounds)
    m_cb = cb.CatBoostRegressor(**params_cb)
    m_cb.fit(X_tr, y_tr, sample_weight=sample_weight)
    m_xgb = xgb.XGBRegressor(**params_xgb)
    m_xgb.fit(X_tr, y_tr, sample_weight=sample_weight)

    tscv = TimeSeriesSplit(n_splits=3)
    n = len(X_tr)
    oof_lgb = np.full(n, np.nan)
    oof_cb = np.full(n, np.nan)
    oof_xgb = np.full(n, np.nan)

    for fold_tr, fold_va in tscv.split(X_tr):
        w_tr = sample_weight[fold_tr] if sample_weight is not None else None
        d_tr = lgb.Dataset(X_tr[fold_tr], y_tr[fold_tr], weight=w_tr)
        m1 = lgb.train(params_lgb, d_tr, num_boost_round=num_rounds)
        m2 = cb.CatBoostRegressor(**params_cb)
        m2.fit(X_tr[fold_tr], y_tr[fold_tr], sample_weight=w_tr)
        m3 = xgb.XGBRegressor(**params_xgb)
        m3.fit(X_tr[fold_tr], y_tr[fold_tr], sample_weight=w_tr)
        oof_lgb[fold_va] = m1.predict(X_tr[fold_va])
        oof_cb[fold_va] = m2.predict(X_tr[fold_va])
        oof_xgb[fold_va] = m3.predict(X_tr[fold_va])

    valid = np.isfinite(oof_lgb) & np.isfinite(oof_cb) & np.isfinite(oof_xgb)
    meta = None
    if valid.sum() >= 50:
        meta_X = np.column_stack([oof_lgb[valid], oof_cb[valid], oof_xgb[valid]])
        meta = Ridge(alpha=1.0)
        meta.fit(meta_X, y_tr[valid])
    return (m_lgb, m_cb, m_xgb), meta


def predict_stacked(models, meta, X_te):
    m_lgb, m_cb, m_xgb = models
    y_lgb = m_lgb.predict(X_te)
    y_cb = m_cb.predict(X_te)
    y_xgb = m_xgb.predict(X_te)
    if meta is not None:
        meta_X = np.column_stack([y_lgb, y_cb, y_xgb])
        meta_X = np.where(np.isfinite(meta_X), meta_X, 0)
        return meta.predict(meta_X)
    return (y_lgb + y_cb + y_xgb) / 3


def run_window(df_raw, win_name, train_start, train_end, test_start, test_end):
    """Run v22 prediction for one expanding window. Returns dict of {horizon: mae}."""
    df = df_raw.copy()
    train_mask = (df["timestamp"] >= train_start) & (df["timestamp"] <= train_end)
    test_mask = (df["timestamp"] >= test_start) & (df["timestamp"] <= test_end)

    train_idx = np.where(train_mask)[0]
    test_idx = np.where(test_mask)[0]
    if len(train_idx) < 500 or len(test_idx) < 100:
        print(f"  SKIP {win_name}: insufficient data (train={len(train_idx)}, test={len(test_idx)})")
        return {}

    tr = np.zeros(len(df), dtype=bool)
    tr[train_idx] = True
    print(f"  {win_name}: train={len(train_idx)} rows ({train_start}~{train_end}), "
          f"test={len(test_idx)} rows ({test_start}~{test_end})")

    bias_map = build_wind_bias_map(df, train_mask)
    df = apply_wind_bias_correction(df, bias_map)

    results = {}
    for h_name, h_steps in HORIZONS:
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
            "season_id", "hour_season"
        ))]
        ml_cols = list(set(ml_cols + [c for c in extra_cols if c in dff.columns]))
        ml_cols = [c for c in ml_cols if c in dff.columns]

        delta_full = y_full - ci_at_T
        X = dff[ml_cols].values.astype(float)
        X_tr_arr, X_te_arr = X[tr], X[test_idx]
        y_tr_delta = delta_full[tr]
        y_te_abs = y_full[test_idx]

        m_tr = ~np.isnan(X_tr_arr).any(axis=1) & np.isfinite(y_tr_delta)
        m_te = ~np.isnan(X_te_arr).any(axis=1) & np.isfinite(delta_full[test_idx])

        if m_tr.sum() < 200:
            continue

        X_tr_v, y_tr_delta_v = X_tr_arr[m_tr], y_tr_delta[m_tr]
        X_te_v = X_te_arr[m_te]
        ci_T_te = ci_at_T[test_idx][m_te]

        # NaN imputation
        for X_arr in [X_tr_v, X_te_v]:
            if X_arr.shape[1] > 0:
                col_means = np.nanmean(X_arr, axis=0)
                for j in range(X_arr.shape[1]):
                    mask = np.isnan(X_arr[:, j])
                    if mask.any() and np.isfinite(col_means[j]):
                        X_arr[mask, j] = col_means[j]

        models, meta = train_stacked(X_tr_v, y_tr_delta_v)
        y_delta_pred = predict_stacked(models, meta, X_te_v)
        y_abs_pred = ci_T_te + np.clip(y_delta_pred, -300, 300)

        test_hours = df.loc[test_mask, "timestamp"].dt.hour.values
        test_months = df.loc[test_mask, "timestamp"].dt.month.values
        y_calibrated = online_seasonal_calibration(
            y_abs_pred, y_te_abs[m_te], test_months[m_te], test_hours[m_te], alpha=0.15)

        valid = np.isfinite(y_calibrated) & np.isfinite(y_te_abs[m_te])
        if valid.sum() > 10:
            mae = np.mean(np.abs(y_calibrated[valid] - y_te_abs[m_te][valid]))
            results[h_name] = mae
            print(f"    {h_name}: MAE={mae:.1f}")
    return results


def main():
    print("Loading data...")
    df = pd.read_csv(
        PROJECT_ROOT / "data" / "uk_aligned" / "uk_unified_edinburgh_2022-01-01_2024-12-31.csv",
        parse_dates=["timestamp"],
    ).sort_values("timestamp").reset_index(drop=True)

    print(f"Data range: {df['timestamp'].min()} ~ {df['timestamp'].max()}")
    print(f"Total: {len(df)} rows\n")

    # Collect results
    all_results = {}
    for win_name, train_start, train_end, test_start, test_end in WF_WINDOWS:
        print(f"[Window: {win_name}]")
        res = run_window(df, win_name, train_start, train_end, test_start, test_end)
        all_results[win_name] = res
        print()

    # Summary table
    print("=" * 80)
    print("WALK-FORWARD SUMMARY (MAE, gCO2/kWh)")
    print("=" * 80)

    h_names = [h[0] for h in HORIZONS]
    header = f"{'Window':<16}" + "".join(f"{h:>10}" for h in h_names)
    print(header)
    print("-" * len(header))

    for win_name in [w[0] for w in WF_WINDOWS]:
        row = f"{win_name:<16}"
        for h_name in h_names:
            mae = all_results.get(win_name, {}).get(h_name, np.nan)
            row += f"{mae:10.1f}" if np.isfinite(mae) else f"{'—':>10}"
        print(row)

    # Mean and std across windows
    print("-" * len(header))
    mean_row = f"{'MEAN':<16}"
    std_row = f"{'STD':<16}"
    for h_name in h_names:
        vals = [all_results.get(w[0], {}).get(h_name, np.nan) for w in WF_WINDOWS]
        vals = [v for v in vals if np.isfinite(v)]
        if vals:
            mean_row += f"{np.mean(vals):10.1f}"
            std_row += f"{np.std(vals):10.1f}"
        else:
            mean_row += f"{'—':>10}"
            std_row += f"{'—':>10}"
    print(mean_row)
    print(std_row)

    # Heatmap visualization
    mat = np.full((len(WF_WINDOWS), len(h_names)), np.nan)
    for i, w in enumerate(WF_WINDOWS):
        for j, h in enumerate(h_names):
            mat[i, j] = all_results.get(w[0], {}).get(h, np.nan)

    fig, ax = plt.subplots(figsize=(14, 7))
    im = ax.imshow(mat, cmap="RdYlGn_r", aspect="auto")
    ax.set_xticks(range(len(h_names)))
    ax.set_xticklabels(h_names, fontsize=10)
    ax.set_yticks(range(len(WF_WINDOWS)))
    ax.set_yticklabels([w[0] for w in WF_WINDOWS], fontsize=10)

    for i in range(mat.shape[0]):
        for j in range(mat.shape[1]):
            v = mat[i, j]
            if np.isfinite(v):
                ax.text(j, i, f"{v:.1f}", ha="center", va="center",
                        fontsize=9, fontweight="bold",
                        color="white" if v > np.nanmedian(mat) else "black")

    ax.set_title("v22 Walk-Forward MAE (gCO2/kWh)\nExpanding Window — Train from 2022-01",
                 fontsize=14, fontweight="bold")
    ax.set_xlabel("Forecast Horizon", fontsize=11)
    ax.set_ylabel("Test Window", fontsize=11)
    plt.colorbar(im, ax=ax, label="MAE (gCO2/kWh)")
    fig.tight_layout()

    out_path = PROJECT_ROOT / "figures" / "v22_walkforward_heatmap.png"
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"\nSaved: {out_path}")

    # Bar chart: per-horizon mean MAE with error bars
    fig2, ax2 = plt.subplots(figsize=(12, 6))
    means, stds, labels = [], [], []
    for h_name in h_names:
        vals = [all_results.get(w[0], {}).get(h_name, np.nan) for w in WF_WINDOWS]
        vals = [v for v in vals if np.isfinite(v)]
        if vals:
            means.append(np.mean(vals))
            stds.append(np.std(vals))
            labels.append(h_name)

    x = range(len(labels))
    bars = ax2.bar(x, means, yerr=stds, capsize=5, color="#2196F3", alpha=0.8,
                   edgecolor="#1565C0", linewidth=1.2, error_kw={"linewidth": 1.5})

    for i, (m, s) in enumerate(zip(means, stds)):
        ax2.text(i, m + s + 1, f"{m:.1f}±{s:.1f}", ha="center", fontsize=9, fontweight="bold")

    ax2.set_xticks(x)
    ax2.set_xticklabels(labels, fontsize=10)
    ax2.set_ylabel("MAE (gCO2/kWh)", fontsize=11)
    ax2.set_title("v22 Walk-Forward: Mean MAE ± Std Across 7 Windows\n"
                   "Expanding Window (train from 2022-01, 1-month test per window)",
                   fontsize=13, fontweight="bold")
    ax2.grid(True, alpha=0.3, axis="y")
    fig2.tight_layout()

    out_path2 = PROJECT_ROOT / "figures" / "v22_walkforward_bar.png"
    fig2.savefig(out_path2, dpi=150, bbox_inches="tight")
    plt.close(fig2)
    print(f"Saved: {out_path2}")

    # Export CSV
    rows = []
    for win_name, train_start, train_end, test_start, test_end in WF_WINDOWS:
        for h_name in h_names:
            mae = all_results.get(win_name, {}).get(h_name, np.nan)
            rows.append({
                "window": win_name,
                "train_start": train_start,
                "train_end": train_end,
                "test_start": test_start,
                "test_end": test_end,
                "horizon": h_name,
                "mae": mae,
            })
    out_df = pd.DataFrame(rows)
    csv_path = PROJECT_ROOT / "data" / "output" / "v22_walkforward_results.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    out_df.to_csv(csv_path, index=False)
    print(f"Saved: {csv_path}")


if __name__ == "__main__":
    main()
