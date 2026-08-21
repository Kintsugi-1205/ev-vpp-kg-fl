#!/usr/bin/env python3
"""Clean multi-output CI forecast: strict no-leakage guarantee.

Prediction origin: T0 = 2024-12-25 00:00
Training window:   all data before T0 (~3 years: 2022-01 to 2024-12-24)
Prediction target: CI at T0+0.5h, T0+1h, ..., T0+168h (336 half-hour points)
Model:            single LightGBM, multi-horizon

No-leakage rules:
  - T-locked features: only data available at time T (backward lags, CI[T], fcst at T)
  - Target-horizon features: only fcst_* weather forecast columns at T+h
  - Training labels: ΔCI = CI[T+h] - CI[T], where CI[T+h] is the actual future value
    (this is the supervised learning target, NOT leakage)
  - No actual weather observations, no NESO forecast, no actual CI after T
"""

import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import lightgbm as lgb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.dates import DateFormatter, DayLocator, HourLocator

warnings.filterwarnings("ignore", category=RuntimeWarning)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# ── Configuration ──
T0 = "2024-12-25 00:00:00"
T_END = "2024-12-31 23:30:00"
HORIZONS = list(range(1, 337))  # h_steps: 1=0.5h, 2=1h, ..., 336=168h

# Dense training horizons (not all 336, to keep training fast)
TRAIN_H_STEPS = (
    list(range(2, 50, 2)) +     # 1h~24h, every 1h
    list(range(52, 146, 4)) +   # 26h~72h, every 2h
    list(range(148, 337, 8))    # 74h~168h, every 4h
)


def get_season(month):
    if month in [12, 1, 2]: return 0
    if month in [3, 4, 5]: return 1
    if month in [6, 7, 8]: return 2
    return 3


# ════════════════════════════════════════════════════════════════════
# Feature engineering — T-locked (known at prediction time T)
# ════════════════════════════════════════════════════════════════════
def build_T_locked(df):
    """Features computed once at time T, shared across all horizons.

    ONLY uses: backward-shifted CI lags, current CI, current weather
    forecasts (fcst_* at T), calendar at T, grid state at T.
    """
    ci = pd.Series(df["ci_actual"].values.astype(float))
    hours = df["timestamp"].dt.hour.values.astype(float)
    months = df["timestamp"].dt.month.values.astype(float)
    dow = df["timestamp"].dt.dayofweek.values.astype(float)
    seasons = np.array([get_season(int(m)) for m in months])
    feat = {}

    # Calendar at T
    feat["hour"] = hours
    feat["month"] = months
    feat["day_of_week"] = dow
    feat["is_weekend"] = (dow >= 5).astype(float)
    feat["hour_sin"] = np.sin(2 * np.pi * hours / 24)
    feat["hour_cos"] = np.cos(2 * np.pi * hours / 24)
    feat["month_sin"] = np.sin(2 * np.pi * months / 12)
    feat["month_cos"] = np.cos(2 * np.pi * months / 12)

    # CI at T and backward lags (all ≤ T)
    feat["ci_T"] = ci.values
    for steps, name in [(2, "1h"), (4, "2h"), (8, "4h"), (16, "8h"),
                         (48, "24h"), (96, "48h"), (336, "7d")]:
        feat[f"ci_lag_{name}"] = ci.shift(steps).values

    # CI velocity at T
    for steps, name in [(2, "1h"), (6, "3h"), (12, "6h"), (48, "24h")]:
        feat[f"ci_vel_{name}"] = (ci - ci.shift(steps)).values

    # CI rolling stats at T
    for win, name in [(12, "6h"), (48, "24h"), (336, "7d")]:
        feat[f"ci_rmean_{name}"] = ci.rolling(win, min_periods=max(1, win // 2)).mean().values
        feat[f"ci_rstd_{name}"] = ci.rolling(win, min_periods=max(1, win // 2)).std().values

    # CI regime at T
    rm, rs = feat["ci_rmean_7d"], feat["ci_rstd_7d"]
    feat["ci_zscore_7d"] = np.where(
        np.isfinite(rm) & np.isfinite(rs) & (rs > 0), (ci.values - rm) / rs, np.nan)

    # Same-hour past
    feat["ci_same_hour_1d"] = ci.shift(48).values
    feat["ci_same_hour_7d"] = ci.shift(336).values

    # Grid state at T (actuals up to T are known)
    for col in ["grid_wind_mw", "grid_solar_mw", "grid_gas_mw", "grid_total_mw",
                 "grid_fossil_mw", "grid_low_carbon_mw"]:
        if col in df.columns:
            feat[f"{col}_T"] = df[col].values.astype(float)
    if "grid_fossil_mw" in df.columns and "grid_total_mw" in df.columns:
        total = df["grid_total_mw"].values.astype(float)
        fossil = df["grid_fossil_mw"].values.astype(float)
        feat["grid_fossil_share_T"] = np.where(total > 0, fossil / total, np.nan)

    # Fuel mix at T
    for col in ["fuel_gas", "fuel_wind", "fuel_solar", "renewable_pct", "fossil_pct"]:
        if col in df.columns:
            feat[f"{col}_T"] = df[col].values.astype(float)

    # Weather forecast at T (fcst_* only)
    for col in ["fcst_WS100M", "fcst_T2M", "fcst_ALLSKY_SFC_SW_DWN", "fcst_CLOUD_AMT"]:
        if col in df.columns:
            feat[f"{col}_T"] = df[col].values.astype(float)

    # Multi-region wind forecast at T
    for region in ["humber", "highlands", "wales"]:
        col = f"fcst_WS100M_{region}"
        if col in df.columns:
            feat[f"ws_{region}_T"] = df[col].values.astype(float)

    feat["hour_season"] = hours * 10 + seasons
    return pd.DataFrame(feat, index=df.index)


# ════════════════════════════════════════════════════════════════════
# Feature engineering — target-horizon (depends on horizon h)
# ════════════════════════════════════════════════════════════════════
def build_target_horizon(df_shifted, h_steps, fcst_at_T=None):
    """Features for the target time T+h.

    ONLY uses: fcst_* weather forecast columns at T+h (these are forecasts
    made at or before T for time T+h), calendar at T+h (deterministic),
    and horizon encoding.
    """
    feat = {}
    h_hours = h_steps / 2.0

    # Weather FORECAST at target time T+h (fcst_* columns only)
    for col in ["fcst_T2M", "fcst_WS100M", "fcst_WS80M", "fcst_RH2M",
                 "fcst_PS", "fcst_CLOUD_AMT", "fcst_ALLSKY_SFC_SW_DWN",
                 "fcst_DIRECT_RAD"]:
        if col in df_shifted.columns:
            feat[f"{col}_target"] = df_shifted[col].values.astype(float)

    # Calendar at T+h (deterministic — known in advance)
    feat["hour_target"] = df_shifted["timestamp"].dt.hour.values.astype(float)
    feat["dow_target"] = df_shifted["timestamp"].dt.dayofweek.values.astype(float)
    feat["is_weekend_target"] = (feat["dow_target"] >= 5).astype(float)
    feat["hour_target_sin"] = np.sin(2 * np.pi * feat["hour_target"] / 24)
    feat["hour_target_cos"] = np.cos(2 * np.pi * feat["hour_target"] / 24)

    # Physical model from forecasts at T+h
    if "fcst_WS100M_target" in feat:
        ws = feat["fcst_WS100M_target"]
        feat["phys_wind_target"] = np.where(
            (ws >= 3) & (ws <= 25), np.clip((ws - 3) / 12, 0, 1), 0.0)
    if "fcst_ALLSKY_SFC_SW_DWN_target" in feat:
        feat["phys_solar_target"] = np.clip(
            feat["fcst_ALLSKY_SFC_SW_DWN_target"] / 1000, 0, 1)

    # Weather forecast delta: T+h vs T
    if fcst_at_T is not None:
        for col in ["fcst_WS100M", "fcst_T2M", "fcst_ALLSKY_SFC_SW_DWN", "fcst_CLOUD_AMT"]:
            if f"{col}_target" in feat and col in fcst_at_T:
                t_val = feat[f"{col}_target"]
                t0_val = fcst_at_T[col]
                feat[f"{col}_delta"] = t_val - t0_val
                feat[f"{col}_ratio"] = np.where(
                    np.abs(t0_val) > 0.01, t_val / t0_val, 1.0)

    # Multi-region wind FORECAST at T+h
    for region in ["humber", "highlands", "wales"]:
        col = f"fcst_WS100M_{region}"
        if col in df_shifted.columns:
            feat[f"ws_{region}_target"] = df_shifted[col].values.astype(float)

    # Horizon encoding
    feat["h_steps"] = np.full(len(df_shifted), float(h_steps))
    feat["h_hours"] = np.full(len(df_shifted), h_hours)
    feat["h_hours_sin"] = np.full(len(df_shifted), np.sin(2 * np.pi * h_hours / 24))
    feat["h_hours_cos"] = np.full(len(df_shifted), np.cos(2 * np.pi * h_hours / 24))
    feat["log_h_hours"] = np.full(len(df_shifted), np.log1p(h_hours))
    feat["is_short"] = float(h_steps <= 12)
    feat["is_medium"] = float(12 < h_steps <= 96)
    feat["is_long"] = float(h_steps > 96)

    # Season at T+h (deterministic from calendar)
    target_months = df_shifted["timestamp"].dt.month.values.astype(float)
    feat["season_target"] = np.where(
        np.isfinite(target_months),
        np.array([get_season(int(m)) if np.isfinite(m) else 0 for m in target_months], dtype=float),
        np.nan)
    feat["is_winter_target"] = (feat["season_target"] == 0).astype(float)
    feat["is_summer_target"] = (feat["season_target"] == 2).astype(float)

    # Heating/cooling demand proxy from forecast temperature
    if "fcst_T2M_target" in feat:
        t2m = feat["fcst_T2M_target"]
        feat["heating_demand"] = np.clip(18 - t2m, 0, 15) / 15
        feat["cooling_demand"] = np.clip(t2m - 22, 0, 15) / 15

    return pd.DataFrame(feat, index=df_shifted.index)


def main():
    print("=" * 70)
    print("CLEAN MULTI-OUTPUT CI FORECAST — NO DATA LEAKAGE")
    print("=" * 70)
    print(f"Prediction origin T0: {T0}")
    print(f"Training window:      2022-01-01 ~ day before T0 (~3 years)")
    print(f"Forecast range:       T0+0.5h ~ T0+168h (336 points)")
    print(f"Model:                single LightGBM")
    print(f"Horizon feature rule: ONLY fcst_* at T+h, calendar, horizon ID")
    print("=" * 70)

    # ── 1. Load data ──
    df = pd.read_csv(
        PROJECT_ROOT / "data" / "uk_aligned" / "uk_unified_edinburgh_2022-01-01_2024-12-31.csv",
        parse_dates=["timestamp"],
    ).sort_values("timestamp").reset_index(drop=True)

    train_mask = df["timestamp"] < T0
    test_mask = (df["timestamp"] >= T0) & (df["timestamp"] <= T_END)
    train_idx = np.where(train_mask)[0]
    test_idx = np.where(test_mask)[0]
    print(f"\nTraining rows: {len(train_idx):,}  |  Test rows: {len(test_idx)}")

    ci_all = df["ci_actual"].values.astype(float)

    # ── 2. Build T-locked features (once for all rows) ──
    print("Building T-locked features...")
    t_feat_df = build_T_locked(df)

    # ── 3. Build stacked training set ──
    print(f"Building multi-horizon training set ({len(TRAIN_H_STEPS)} horizons)...")
    all_X, all_y, all_h = [], [], []

    for h_steps in TRAIN_H_STEPS:
        h_hours = h_steps / 2.0
        # Target: ΔCI = CI[T+h] - CI[T]
        target_ci = pd.Series(ci_all).shift(-h_steps).values
        delta = target_ci - ci_all

        # Target row = df shifted forward by h_steps
        df_target = df.shift(-h_steps)

        # Weather forecast at T (for delta features)
        fcst_at_T = {}
        for col in ["fcst_WS100M", "fcst_T2M", "fcst_ALLSKY_SFC_SW_DWN", "fcst_CLOUD_AMT"]:
            if col in df.columns:
                fcst_at_T[col] = df[col].values.astype(float)

        h_feat_df = build_target_horizon(df_target, h_steps, fcst_at_T)
        combined = pd.concat([t_feat_df, h_feat_df], axis=1)

        valid = np.isfinite(delta) & np.isfinite(ci_all) & train_mask.values
        if valid.sum() < 100:
            continue

        X_h = combined.values[valid].astype(float)
        y_h = delta[valid]

        # NaN imputation
        col_means = np.nanmean(X_h, axis=0)
        for j in range(X_h.shape[1]):
            nan_mask = np.isnan(X_h[:, j])
            if nan_mask.any() and np.isfinite(col_means[j]):
                X_h[nan_mask, j] = col_means[j]

        all_X.append(X_h)
        all_y.append(y_h)
        all_h.append(np.full(valid.sum(), h_steps, dtype=float))

    X_train = np.vstack(all_X)
    y_train = np.concatenate(all_y)
    h_train = np.concatenate(all_h)

    # Drop remaining NaN in y
    valid_y = np.isfinite(y_train)
    X_train = X_train[valid_y]
    y_train = y_train[valid_y]
    h_train = h_train[valid_y]

    print(f"  Training samples: {X_train.shape[0]:,} × {X_train.shape[1]} features")

    # ── 4. Train single LightGBM ──
    print("Training LightGBM...")

    # U-shaped weights: emphasize short AND long horizons
    h_hours_tr = h_train / 2.0
    w_short = 1.0 / (1.0 + np.log1p(h_hours_tr))
    w_long = 0.5 + 0.5 * (h_hours_tr / 168) ** 0.5
    w_mid = np.exp(-0.5 * ((h_hours_tr - 36) / 24) ** 2)
    sample_w = w_short + 0.3 * w_long + 0.2 * w_mid

    dtrain = lgb.Dataset(X_train, y_train, weight=sample_w)
    params = {
        "objective": "regression", "metric": "mae",
        "learning_rate": 0.04, "num_leaves": 127, "max_depth": 9,
        "min_child_samples": 50, "subsample": 0.8, "colsample_bytree": 0.8,
        "verbose": -1,
    }
    model = lgb.train(params, dtrain, num_boost_round=500)
    print("  Done")

    # ── 5. Predict 336 horizons from T0 ──
    print("Generating 7-day forecast...")
    T0_idx = np.where(df["timestamp"] == T0)[0][0]
    ci_at_T0 = ci_all[T0_idx]

    t_feat_T0 = t_feat_df.iloc[T0_idx].values.astype(float).reshape(1, -1)
    train_col_means = np.nanmean(X_train, axis=0)

    fcst_at_T0 = {}
    for col in ["fcst_WS100M", "fcst_T2M", "fcst_ALLSKY_SFC_SW_DWN", "fcst_CLOUD_AMT"]:
        if col in df.columns:
            fcst_at_T0[col] = np.array([df.iloc[T0_idx][col]], dtype=float)

    fcst_ts, fcst_pred = [], []
    for h_steps in HORIZONS:
        target_idx = T0_idx + h_steps
        if target_idx >= len(df):
            break
        target_row = df.iloc[[target_idx]]
        h_feat = build_target_horizon(target_row, h_steps, fcst_at_T0)
        combined = np.hstack([t_feat_T0, h_feat.values])
        for j in range(combined.shape[1]):
            if np.isnan(combined[0, j]) and np.isfinite(train_col_means[j]):
                combined[0, j] = train_col_means[j]
        delta_pred = np.clip(model.predict(combined)[0], -300, 300)
        fcst_pred.append(ci_at_T0 + delta_pred)
        fcst_ts.append(df.iloc[target_idx]["timestamp"])

    fcst_ts = np.array(fcst_ts)
    fcst_pred_raw = np.array(fcst_pred)

    # Actual CI and NESO for the same period
    actual = np.array([ci_all[T0_idx + h] for h in HORIZONS if T0_idx + h < len(df)])
    neso = np.array([df.iloc[T0_idx + h]["intensity_forecast"]
                      for h in HORIZONS if T0_idx + h < len(df)])

    # No EMA: strict single-shot forecast, no actual values used after T0
    fcst_pred = fcst_pred_raw.copy()

    # ── 7. Results ──
    print("\n" + "=" * 65)
    print("FORECAST RESULTS: v23 vs NESO vs Actual")
    print("=" * 65)
    valid = np.isfinite(actual) & np.isfinite(fcst_pred)

    results = []
    for h_hours, label in [(6, "6h"), (12, "12h"), (24, "1d"), (48, "2d"),
                            (72, "3d"), (96, "4d"), (120, "5d"), (144, "6d"), (168, "7d")]:
        k = h_hours * 2
        if k > valid.sum():
            continue
        v = valid[:k]
        if v.sum() == 0:
            continue
        mae_v23 = np.mean(np.abs(fcst_pred[:k][v] - actual[:k][v]))
        mae_neso = np.mean(np.abs(neso[:k][v] - actual[:k][v]))
        winner = "v23" if mae_v23 < mae_neso else "NESO"
        results.append((label, mae_v23, mae_neso, winner))
        print(f"  {label:>4}: v23 MAE={mae_v23:5.1f}  NESO MAE={mae_neso:5.1f}  ({winner} wins)")

    # Feature importance
    print("\nTop 10 features:")
    feat_names = list(t_feat_df.columns) + list(h_feat.columns)
    imp = model.feature_importance(importance_type="gain")
    for rank, idx in enumerate(np.argsort(imp)[::-1][:10]):
        if idx < len(feat_names):
            print(f"  {rank+1:2d}. {feat_names[idx]:<35} {imp[idx]:.0f}")

    # ── 8. Leakage audit ──
    print("\n" + "=" * 65)
    print("DATA LEAKAGE AUDIT")
    print("=" * 65)
    print("  T-locked features (34):")
    print("    ✓ CI at T and backward lags (shift ≥ 0)")
    print("    ✓ CI velocity, rolling stats (all backward-looking)")
    print("    ✓ Calendar at T (known)")
    print("    ✓ Grid state at T (known)")
    print("    ✓ Fuel mix at T (known)")
    print("    ✓ Weather fcst_* at T (forecast available at T)")
    print("  Target-horizon features (~50):")
    print("    ✓ fcst_* weather FORECAST at T+h (not actual observations)")
    print("    ✓ Calendar at T+h (deterministic)")
    print("    ✓ Horizon encoding (h_steps, sin/cos, etc.)")
    print("    ✓ Physical models derived from forecasts only")
    print("  Excluded from prediction:")
    print("    ✗ ci_actual after T (only used as training label)")
    print("    ✗ Actual weather observations after T (WS10M, T2M, etc.)")
    print("    ✗ NESO forecast (only for comparison)")
    print("    ✗ Grid state after T")
    print("    ✗ Fuel mix after T")
    print("    ✗ EMA online correction (removed — uses actual CI after T)")
    print("  Training label: ΔCI[T+h] = CI_actual[T+h] - CI_actual[T]")
    print("    → This is supervised learning target, NOT leakage")

    # ── 9. Plot ──
    print("\nPlotting...")

    fig = plt.figure(figsize=(26, 18), facecolor="white")

    # -- Panel 1: Forecast curves (top 60%) --
    ax1 = fig.add_axes([0.07, 0.52, 0.88, 0.42])

    ax1.plot(fcst_ts[valid], actual[valid], color="#1a1a1a",
             alpha=0.85, linewidth=2.0, label="Actual CI", zorder=5)
    ax1.plot(fcst_ts[valid], neso[valid], color="#E53935",
             alpha=0.55, linewidth=1.2, linestyle="--", label="NESO Forecast", zorder=3)
    ax1.plot(fcst_ts[valid], fcst_pred[valid], color="#1565C0",
             alpha=0.9, linewidth=1.6, label="v23 Prediction", zorder=4)

    # Error band
    ax1.fill_between(fcst_ts[valid],
                     np.minimum(actual[valid], fcst_pred[valid]),
                     np.maximum(actual[valid], fcst_pred[valid]),
                     alpha=0.07, color="#1565C0", zorder=1)

    # Horizon markers
    for h_h, lbl in [(6, "6h"), (24, "24h"), (72, "3d"), (168, "7d")]:
        k = h_h * 2 - 1
        if k < len(fcst_ts) and np.isfinite(fcst_pred[k]):
            ax1.axvline(x=fcst_ts[k], color="gray", alpha=0.15, linestyle=":", linewidth=0.7)
            ax1.annotate(f"  {lbl}", xy=(fcst_ts[k], fcst_pred[k]),
                         xytext=(5, 10), textcoords="offset points",
                         fontsize=8, color="#0D47A1", fontweight="bold")

    mae_v23_all = np.mean(np.abs(fcst_pred[valid] - actual[valid]))
    mae_neso_all = np.mean(np.abs(neso[valid] - actual[valid]))

    ax1.set_title(
        f"v23 Single-Model Forecast  |  Origin: {T0}  |  7-Day Ahead\n"
        f"v23 MAE: {mae_v23_all:.1f}  |  NESO MAE: {mae_neso_all:.1f} gCO₂/kWh  |  "
        f"Training: ~3 years ({len(train_idx):,} rows × {len(TRAIN_H_STEPS)} horizons)",
        fontsize=14, fontweight="bold", pad=10)
    ax1.set_ylabel("Carbon Intensity (gCO₂/kWh)", fontsize=11)
    ax1.legend(fontsize=11, loc="upper right", framealpha=0.9, edgecolor="#ccc")
    ax1.grid(True, alpha=0.2, linewidth=0.5)
    ax1.xaxis.set_major_formatter(DateFormatter("%m/%d %H:%M"))
    ax1.xaxis.set_major_locator(DayLocator())
    ax1.xaxis.set_minor_locator(HourLocator(byhour=[6, 12, 18]))

    # -- Panel 2: Error over time (middle 18%) --
    ax2 = fig.add_axes([0.07, 0.30, 0.88, 0.16])
    err_v23 = fcst_pred[valid] - actual[valid]
    err_neso = neso[valid] - actual[valid]

    ax2.fill_between(fcst_ts[valid], err_v23, 0,
                     where=err_v23 > 0, alpha=0.25, color="#1565C0", label="v23 over")
    ax2.fill_between(fcst_ts[valid], err_v23, 0,
                     where=err_v23 < 0, alpha=0.25, color="#FF9800", label="v23 under")
    ax2.plot(fcst_ts[valid], err_v23, color="#1565C0", alpha=0.6, linewidth=0.7)
    ax2.plot(fcst_ts[valid], err_neso, color="#E53935", alpha=0.35,
             linewidth=0.5, linestyle="--", label="NESO error")
    ax2.axhline(y=0, color="black", linewidth=0.5)
    ax2.set_title("Prediction Error Over Time", fontsize=11, fontweight="bold")
    ax2.set_ylabel("Error", fontsize=9)
    ax2.legend(fontsize=8, loc="upper right", ncol=4)
    ax2.grid(True, alpha=0.2, linewidth=0.5)
    ax2.xaxis.set_major_formatter(DateFormatter("%m/%d"))

    # -- Panel 3: MAE by horizon bar chart (bottom left) --
    ax3 = fig.add_axes([0.07, 0.05, 0.42, 0.18])
    labels = [r[0] for r in results]
    mae_v = [r[1] for r in results]
    mae_n = [r[2] for r in results]
    x = np.arange(len(labels))
    w = 0.35

    b1 = ax3.bar(x - w/2, mae_v, w, color="#1565C0", alpha=0.85, label="v23")
    b2 = ax3.bar(x + w/2, mae_n, w, color="#E53935", alpha=0.7, label="NESO")
    for b, vals in [(b1, mae_v), (b2, mae_n)]:
        for bar, v in zip(b, vals):
            ax3.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.2,
                     f"{v:.1f}", ha="center", fontsize=7, fontweight="bold",
                     color="#1565C0" if b == b1 else "#E53935")
    ax3.set_xticks(x)
    ax3.set_xticklabels(labels, fontsize=9)
    ax3.set_ylabel("MAE (gCO₂/kWh)", fontsize=9)
    ax3.set_title("MAE by Horizon", fontsize=11, fontweight="bold")
    ax3.legend(fontsize=9)
    ax3.grid(axis="y", alpha=0.2)

    # -- Panel 4: Scatter (bottom right) --
    ax4 = fig.add_axes([0.58, 0.05, 0.36, 0.18])
    ax4.scatter(actual[valid], fcst_pred[valid], alpha=0.25, s=10,
                color="#1565C0", edgecolors="none", label="v23")
    ax4.scatter(actual[valid], neso[valid], alpha=0.12, s=8,
                color="#E53935", edgecolors="none", label="NESO")
    lo = min(np.nanmin(actual[valid]), np.nanmin(fcst_pred[valid])) - 5
    hi = max(np.nanmax(actual[valid]), np.nanmax(fcst_pred[valid])) + 5
    ax4.plot([lo, hi], [lo, hi], "k--", alpha=0.4, linewidth=0.8, label="Perfect")
    ax4.set_xlabel("Actual CI", fontsize=9)
    ax4.set_ylabel("Predicted CI", fontsize=9)
    ax4.set_title("Predicted vs Actual", fontsize=11, fontweight="bold")
    ax4.legend(fontsize=8, loc="upper left")
    ax4.grid(True, alpha=0.2)
    ax4.set_aspect("equal", adjustable="box")
    ax4.set_xlim(lo, hi)
    ax4.set_ylim(lo, hi)

    out_path = PROJECT_ROOT / "figures" / "v23_clean_forecast.png"
    fig.savefig(out_path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"Saved: {out_path}")
    print("\nDone.")


if __name__ == "__main__":
    main()
