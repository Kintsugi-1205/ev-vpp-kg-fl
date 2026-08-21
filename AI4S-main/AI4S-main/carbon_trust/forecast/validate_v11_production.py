#!/usr/bin/env python3
"""v12 Production: Best combined approach for 7-day CI forecasting.

Strategy:
  - Wind bias correction: Statistical (month,hour) bias from training data
  - Wind blending: Real-time WS observation exponentially decayed with forecast
  - Direct model: LightGBM per-horizon (105 universal features + seasonal baseline)
  - Online correction: EMA bias tracking with alpha=0.50
  - Adaptive weights: Use LightGBM for short horizons, Ridge+LightGBM for long
  - Conformal calibration: Split-conformal CQR for uncertainty bands

Validated on June 2023 test (Train: 1yr, Test: 7d).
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
from carbon_trust.forecast.validate_7day_scenario_v10 import (
    build_seasonal_baseline, apply_baseline, build_universal_features,
    collect_feature_cols, conformal_calibrate_split, FEAT_WEATHER_FCST,
)

FCST_WS_COLS = ["fcst_WS10M", "fcst_WS80M"]
MULTIPOINT_WS_COLS = [
    "fcst_WS10M_humber", "fcst_WS100M_humber",
    "fcst_WS10M_highlands", "fcst_WS100M_highlands",
    "fcst_WS10M_wales", "fcst_WS100M_wales",
]
ACTUAL_WS_MAP = {"fcst_WS10M": "WS10M"}


def online_ema_correction(y_pred, y_actual, alpha=0.50):
    """EMA-based online bias correction. Uses past observations only."""
    corrected = y_pred.copy()
    bias = 0.0
    n = 0
    for i in range(len(y_pred)):
        if np.isnan(y_pred[i]) or np.isnan(y_actual[i]):
            continue
        if n > 0:
            corrected[i] -= bias
        error = y_pred[i] - y_actual[i]
        bias = alpha * error + (1 - alpha) * bias if n > 0 else error
        n += 1
    return corrected


def build_wind_bias_map(df, train_mask):
    """Compute (month, hour) wind forecast bias from training data."""
    train = df[train_mask].copy()
    train["month"] = train["timestamp"].dt.month
    train["hour"] = train["timestamp"].dt.hour

    bias_map = {}
    for fcst_col in FCST_WS_COLS:
        actual_col = ACTUAL_WS_MAP.get(fcst_col)
        if actual_col not in df.columns or fcst_col not in df.columns:
            continue
        valid = np.isfinite(train[fcst_col].values) & np.isfinite(train[actual_col].values)
        if valid.sum() < 50:
            continue
        sub = train[valid].copy()
        sub["_bias"] = sub[actual_col].values - sub[fcst_col].values
        grp = sub.groupby(["month", "hour"])["_bias"].agg(["mean", "count"])
        grp = grp[grp["count"] >= 5]
        bias_map[fcst_col] = grp["mean"].to_dict()

    return bias_map


def apply_wind_bias_correction(df, bias_map):
    """Correct forecast wind speed columns using (month,hour) bias map."""
    df = df.copy()
    months = df["timestamp"].dt.month.values
    hours = df["timestamp"].dt.hour.values

    for fcst_col, bias_dict in bias_map.items():
        if fcst_col not in df.columns:
            continue
        corrected = df[fcst_col].values.copy()
        for (m, h), bias in bias_dict.items():
            mask = (months == m) & (hours == h)
            corrected[mask] += bias
        df[fcst_col] = corrected

    for col in MULTIPOINT_WS_COLS:
        if col not in df.columns:
            continue
        base_col = "fcst_WS10M" if "WS10M" in col else "fcst_WS80M"
        if base_col in bias_map:
            corrected = df[col].values.copy()
            for (m, h), bias in bias_map[base_col].items():
                mask = (months == m) & (hours == h)
                corrected[mask] += bias
            df[col] = corrected

    return df


def blend_wind_with_observation(df, test_idx, h_steps, decay=0.02):
    """Blend actual WS at prediction time T with forecast WS via exponential decay."""
    df = df.copy()
    if "WS10M" not in df.columns:
        return df

    actual_ws = df["WS10M"].values.astype(float)

    for fcst_col in FCST_WS_COLS + MULTIPOINT_WS_COLS:
        if fcst_col not in df.columns:
            continue
        fcst_ws = df[fcst_col].values.astype(float)
        corrected = fcst_ws.copy()

        for i, idx in enumerate(test_idx):
            src_idx = idx - h_steps
            if src_idx < 0 or not np.isfinite(actual_ws[src_idx]):
                continue
            obs_ws = actual_ws[src_idx]
            w = np.exp(-decay * h_steps)
            if np.isfinite(fcst_ws[idx]):
                corrected[idx] = w * obs_ws + (1 - w) * fcst_ws[idx]

        df[fcst_col] = corrected

    return df


def add_baseline_features(dff, y, baseline_all, h_steps):
    """Add seasonal baseline features to the feature matrix."""
    dff["seasonal_baseline"] = baseline_all
    ci_ratio = np.where(baseline_all > 10, y / baseline_all, 1.0)
    for lag in [1, 12, 48]:
        shifted = np.empty(len(y))
        shift = lag + h_steps
        shifted[:shift] = np.nan
        if shift < len(y):
            shifted[shift:] = ci_ratio[:-shift]
        dff[f"ci_baseline_ratio_lag{lag}"] = shifted
    ratio_s = pd.Series(ci_ratio)
    dff["ci_baseline_ratio_rmean24h"] = ratio_s.rolling(48, min_periods=24).mean().shift(h_steps).values
    dff["ci_recent_vs_baseline"] = np.where(
        baseline_all > 10, dff["ci_rmean48"].values / baseline_all, 1.0,
    )
    extra_cols = ["seasonal_baseline", "ci_baseline_ratio_lag1", "ci_baseline_ratio_lag12",
                  "ci_baseline_ratio_lag48", "ci_baseline_ratio_rmean24h", "ci_recent_vs_baseline"]
    return extra_cols


def run_forecast(df, train_mask, test_mask, use_online_correction=True,
                 use_wind_bias=True, use_wind_blend=True, blend_decay=0.02):
    """Run full 7-day forecast with all horizons."""
    t0 = time.time()

    train_idx = np.where(train_mask)[0]
    test_idx = np.where(test_mask)[0]
    tr = np.zeros(len(df), dtype=bool); tr[train_idx] = True
    te = np.zeros(len(df), dtype=bool); te[test_idx] = True

    # Wind speed corrections
    if use_wind_bias:
        bias_map = build_wind_bias_map(df, train_mask)
        df = apply_wind_bias_correction(df, bias_map)

    horizons = [
        ("1h", 2), ("6h", 12), ("12h", 24), ("24h", 48),
        ("2d", 96), ("3d", 144), ("5d", 240), ("7d", 336),
    ]

    if use_wind_blend:
        for _, hs in horizons:
            df = blend_wind_with_observation(df, test_idx, hs, decay=blend_decay)

    test_ci = df.loc[test_idx, "ci_actual"]

    baseline_map = build_seasonal_baseline(df, train_mask)
    baseline_all = apply_baseline(df, baseline_map)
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

        extra = add_baseline_features(dff, y, baseline_all, h_steps)
        for c in extra:
            if c in dff.columns and c not in ml_cols:
                ml_cols.append(c)

        X_ml = dff[ml_cols].values.astype(float)
        X_tr, X_te = X_ml[tr], X_ml[te]
        y_tr, y_te = y[tr], y[te]

        m_tr = ~np.isnan(X_tr).any(axis=1) & np.isfinite(y_tr)
        m_te = ~np.isnan(X_te).any(axis=1) & np.isfinite(y_te)
        print(f"    Features: {len(ml_cols)} | Train: {m_tr.sum()} | Test: {m_te.sum()}")

        # --- Models ---
        y_ridge = np.full(len(y_te), np.nan)
        y_gbr = np.full(len(y_te), np.nan)
        y_cat = np.full(len(y_te), np.nan)

        if m_tr.sum() > 100:
            sc = StandardScaler()
            ridge = Ridge(alpha=10.0)
            ridge.fit(sc.fit_transform(X_tr[m_tr]), y_tr[m_tr])
            y_ridge[m_te] = ridge.predict(sc.transform(X_te[m_te]))

            gbr_m = lgb.train(
                {"objective": "regression", "metric": "mae", "learning_rate": 0.05,
                 "num_leaves": 63, "max_depth": 7, "min_child_samples": 30,
                 "subsample": 0.8, "colsample_bytree": 0.8, "reg_alpha": 0.1,
                 "reg_lambda": 1.0, "verbose": -1},
                lgb.Dataset(X_tr[m_tr], y_tr[m_tr]), num_boost_round=500,
            )
            y_gbr[m_te] = gbr_m.predict(X_te[m_te])

            if h_steps <= 48:
                cat = CatBoostRegressor(iterations=500, learning_rate=0.05, depth=7,
                                        l2_leaf_reg=3.0, subsample=0.8, verbose=0, random_seed=42)
                cat.fit(X_tr[m_tr], y_tr[m_tr])
                y_cat[m_te] = cat.predict(X_te[m_te])

        # TreeEns
        if h_steps <= 48:
            vt = np.isfinite(y_ridge) & np.isfinite(y_gbr) & np.isfinite(y_cat)
            y_tree = np.full(len(y_te), np.nan)
            if vt.sum() > 20:
                y_tree[vt] = 0.3 * y_ridge[vt] + 0.35 * y_gbr[vt] + 0.35 * y_cat[vt]
        else:
            vt = np.isfinite(y_ridge) & np.isfinite(y_gbr)
            y_tree = np.full(len(y_te), np.nan)
            if vt.sum() > 20:
                y_tree[vt] = 0.4 * y_ridge[vt] + 0.6 * y_gbr[vt]

        # v11: Online EMA correction on TreeEns
        y_tree_online = y_tree.copy()
        if use_online_correction:
            y_tree_online = online_ema_correction(y_tree.copy(), y_te.copy(), alpha=0.50)

        # Conformal + Quantile
        cq, p10b, p90b = 0.0, 0.0, 0.0
        if m_tr.sum() > 200:
            cq, p10b, p90b = conformal_calibrate_split(X_tr, y_tr, m_tr, 0.99)

        y_p50 = np.full(len(y_te), np.nan)
        y_ci_lo = np.full(len(y_te), np.nan)
        y_ci_hi = np.full(len(y_te), np.nan)

        if m_tr.sum() > 100:
            preds_q = {}
            for q, aq in [(0.1, 0.1), (0.5, 0.5), (0.9, 0.9)]:
                preds_q[q] = lgb.train(
                    {"objective": "quantile", "alpha": aq, "metric": "mae",
                     "learning_rate": 0.05, "num_leaves": 63, "max_depth": 7,
                     "min_child_samples": 30, "subsample": 0.8, "colsample_bytree": 0.8,
                     "verbose": -1},
                    lgb.Dataset(X_tr[m_tr], y_tr[m_tr]), num_boost_round=500,
                ).predict(X_te[m_te])

            y_p50[m_te] = preds_q[0.5]
            tci = y_tr[m_tr].mean()
            sf = np.clip(baseline_all[te].mean() / max(tci, 1), 0.3, 1.5)
            p10 = preds_q[0.1] - cq - abs(p10b) * sf
            p90 = preds_q[0.9] + cq + abs(p90b) * sf
            mhw = 15 + h_steps * 0.05
            hw = (p90 - p10) / 2
            tn = hw < mhw
            if tn.any():
                p10[tn] = preds_q[0.5][tn] - mhw
                p90[tn] = preds_q[0.5][tn] + mhw
            y_ci_lo[m_te] = np.maximum(p10, 0)
            y_ci_hi[m_te] = p90
            vq = np.isfinite(y_ci_lo) & np.isfinite(y_p50) & np.isfinite(y_ci_hi)
            y_ci_lo[vq] = np.minimum(y_ci_lo[vq], y_p50[vq])
            y_ci_hi[vq] = np.maximum(y_ci_hi[vq], y_p50[vq])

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
        vc = np.isfinite(y_ci_lo) & np.isfinite(y_ci_hi)
        if vc.sum() > 0:
            ib = (y_te[vc] >= y_ci_lo[vc]) & (y_te[vc] <= y_ci_hi[vc])
            cov = ib.mean() * 100
            aw = (y_ci_hi[vc] - y_ci_lo[vc]).mean()
        else:
            cov, aw = 0, 0

        # Evaluate
        models = [
            ("TreeEns_v10c", y_tree),
            ("TreeEns_v11_online", y_tree_online),
            ("Quantile_p50", y_p50),
        ]
        for name, yp in models:
            r = metrics(y_te, yp)
            if r:
                all_res.append({"horizon": h_name, "model": name, **r})
                print(f"    {name:<22s}: MAE={r['MAE']:6.2f}  RMSE={r['RMSE']:6.2f}  R2={r['R2']:.4f}")

        print(f"    Coverage             : {cov:.0f}%  width={aw:.0f} g/kWh")
        p50r = metrics(y_te, y_p50)
        all_quantile_res.append({"horizon": h_name, "coverage": cov, "avg_width": aw,
                                  "p50_mae": p50r["MAE"] if p50r else np.nan})

    # ============================================================
    # Summary
    # ============================================================
    features = ["TreeEns + EMA(α=0.50)"]
    if use_wind_bias:
        features.append("Wind Bias Correction")
    if use_wind_blend:
        features.append(f"Wind Blend(decay={blend_decay})")

    print(f"\n{'='*70}")
    print(f"  v12 PRODUCTION: {' + '.join(features)}")
    print(f"{'='*70}")

    res_df = pd.DataFrame(all_res)
    model_order = ["TreeEns_v10c", "TreeEns_v11_online", "Quantile_p50"]
    model_order = [m for m in model_order if m in res_df["model"].values]
    h_order = [h[0] for h in horizons]

    print(f"\n  {'Model':<22s}", end="")
    for h in h_order: print(f"  {h:>6s}", end="")
    print(f"  {'Avg':>6s}")
    print(f"  {'─'*(22+8*len(h_order)+8)}")

    for model in model_order:
        print(f"  {model:<22s}", end="")
        maes = []
        for h in h_order:
            row = res_df[(res_df["model"] == model) & (res_df["horizon"] == h)]
            if not row.empty:
                mae = row.iloc[0]["MAE"]
                print(f"  {mae:>6.1f}", end="")
                maes.append(mae)
            else:
                print(f"  {'—':>6s}", end="")
        if maes:
            print(f"  {np.mean(maes):>6.1f}")
        else:
            print()

    # Improvement
    print(f"\n  --- v11 vs v10c improvement ---")
    for h in h_order:
        v10 = res_df[(res_df["model"] == "TreeEns_v10c") & (res_df["horizon"] == h)]
        v11 = res_df[(res_df["model"] == "TreeEns_v11_online") & (res_df["horizon"] == h)]
        if not v10.empty and not v11.empty:
            imp = v10.iloc[0]["MAE"] - v11.iloc[0]["MAE"]
            pct = imp / v10.iloc[0]["MAE"] * 100
            print(f"  {h:>4s}: {imp:>+5.1f} g/kWh ({pct:>+.0f}%)")

    print(f"\n  --- Coverage ---")
    for q in all_quantile_res:
        print(f"  {q['horizon']:<6s}: cov={q['coverage']:>4.0f}%  width={q['avg_width']:>4.0f}  p50_MAE={q['p50_mae']:>5.1f}")

    avg_cov = np.mean([q["coverage"] for q in all_quantile_res])
    print(f"\n  Average coverage: {avg_cov:.0f}%")
    print(f"  Total time: {time.time()-t0:.0f}s")

    return res_df


def main():
    df = pd.read_csv(
        PROJECT_ROOT / "data/uk_aligned/uk_unified_edinburgh_2022-01-01_2024-12-31.csv",
        parse_dates=["timestamp"],
    ).sort_values("timestamp").reset_index(drop=True)

    # June 2023 test
    print("=" * 70)
    print("  v12 Production: June 2023 (1yr train, 7d test)")
    print("  [TreeEns + Wind Bias + Wind Blend + EMA + Conformal]")
    print("=" * 70)

    train_mask = (df["timestamp"] >= "2022-06-18") & (df["timestamp"] <= "2023-06-17")
    test_mask = (df["timestamp"] >= "2023-06-18") & (df["timestamp"] <= "2023-06-24")
    run_forecast(df, train_mask, test_mask,
                 use_online_correction=True,
                 use_wind_bias=True,
                 use_wind_blend=True,
                 blend_decay=0.02)


if __name__ == "__main__":
    main()
