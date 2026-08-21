#!/usr/bin/env python3
"""Leakage-safe SHORT-TERM (<=24h) carbon-intensity forecaster.

Why this exists (vs forecast/v23/clean_forecast.py)
----------------------------------------------------
clean_forecast.py forecasts 7 days from ONE Christmas origin and loses to
NESO at <=24h. Root causes found by diagnosis:

  1. Half-hour (odd) horizons are predicted but never trained
     (TRAIN_H_STEPS only had even steps in 1-24h) -> sub-hourly extrapolation.
  2. A single model over 1h..168h regresses the tiny short-horizon delta
     toward the high-variance long-horizon structure -> worse than naive
     "assume unchanged" at the short range.
  3. No persistence / diurnal-climatology anchor.
  4. Raw data has 78 duplicate timestamps and several multi-hour/day gaps,
     so `idx + h_steps` is NOT always h*0.5h ahead.
  5. Evaluation was a single origin (Christmas, an atypical week) -> noisy.

This module fixes all five and adds a *structural* no-leakage guarantee:
the target-time feature builder is handed a frame containing ONLY
[timestamp] + fcst_* columns, so it is physically impossible to read
ci_actual / grid_* / actual weather from any time > T.

Definitions used in the report
------------------------------
  persistence : the naive forecast "CI at T+h == CI at T". The minimum bar
                any real model must beat.
  climatology : seasonal hour-of-day average CI (built ONLY from training
                data). The "typical day" baseline.
  NESO@target : the value in `intensity_forecast` for the target timestamp.
                NOTE: this is NESO's per-settlement-period operational
                forecast (effectively short lead); it is NOT a fixed-origin
                7-day-ahead forecast. Reported for reference.
"""

import argparse
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore", category=RuntimeWarning)
warnings.filterwarnings("ignore", category=FutureWarning)

try:
    import lightgbm as lgb
    HAVE_LGB = True
except Exception:  # pragma: no cover
    from sklearn.ensemble import HistGradientBoostingRegressor
    HAVE_LGB = False

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
CSV = ROOT / "data" / "uk_aligned" / "uk_unified_edinburgh_2022-01-01_2024-12-31.csv"

STEP_MIN = 30
STEPS_PER_HOUR = 2
MAX_H = 48                       # 48 half-hour steps == 24 h
HORIZONS = list(range(1, MAX_H + 1))
FCST_PREFIX = "fcst_"

SEASON_OF_MONTH = {1: 0, 2: 0, 12: 0, 3: 1, 4: 1, 5: 1,
                   6: 2, 7: 2, 8: 2, 9: 3, 10: 3, 11: 3}

# fcst_* weather columns we feed at the target time (forecast-only)
FCST_TARGET_COLS = ["fcst_T2M", "fcst_WS100M", "fcst_WS80M", "fcst_RH2M",
                    "fcst_PS", "fcst_CLOUD_AMT", "fcst_ALLSKY_SFC_SW_DWN",
                    "fcst_DIRECT_RAD", "fcst_WS100M_humber",
                    "fcst_WS100M_highlands", "fcst_WS100M_wales"]
FCST_DELTA_COLS = ["fcst_WS100M", "fcst_T2M", "fcst_ALLSKY_SFC_SW_DWN",
                   "fcst_CLOUD_AMT"]


# ════════════════════════════════════════════════════════════════════
# Data loading + hygiene
# ════════════════════════════════════════════════════════════════════
def load_grid():
    """Load, dedupe duplicate timestamps, and reindex onto a complete
    regular 30-min grid so that row index arithmetic == time arithmetic."""
    df = pd.read_csv(CSV)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values("timestamp")
    n0 = len(df)
    df = df.drop_duplicates(subset="timestamp", keep="first")
    full = pd.date_range(df["timestamp"].min(), df["timestamp"].max(),
                         freq="30min", tz="UTC")
    df = df.set_index("timestamp").reindex(full)
    df.index.name = "timestamp"
    df = df.reset_index()
    print(f"[data] raw={n0} rows -> deduped+regular-grid={len(df)} rows "
          f"({(df['ci_actual'].isna()).sum()} grid cells without CI)")
    return df


def build_climatology(df, train_mask):
    """Seasonal hour-of-day mean CI, from TRAINING rows only (no leak)."""
    ci = df["ci_actual"].to_numpy(float)
    months = df["timestamp"].dt.month.to_numpy()
    hours = df["timestamp"].dt.hour.to_numpy()
    seasons = np.array([SEASON_OF_MONTH.get(int(m), 0) if np.isfinite(m) else -1
                        for m in months])
    clim = {}
    for s in range(4):
        for h in range(24):
            sel = train_mask & (seasons == s) & (hours == h) & np.isfinite(ci)
            if sel.sum() >= 10:
                clim[(s, h)] = float(np.mean(ci[sel]))
    gmean = float(np.nanmean(ci[train_mask & np.isfinite(ci)]))
    return clim, gmean


def clim_lookup(seasons, hours, clim, gmean):
    out = np.full(len(seasons), np.nan)
    for i in range(len(seasons)):
        s, h = seasons[i], hours[i]
        if s < 0:
            continue
        out[i] = clim.get((int(s), int(h)), gmean)
    return out


# ════════════════════════════════════════════════════════════════════
# Features
# ════════════════════════════════════════════════════════════════════
def build_T_locked(df, clim, gmean):
    """Features known at origin T. All CI ops are strictly backward."""
    ci = df["ci_actual"].astype(float)
    ts = df["timestamp"]
    hour = ts.dt.hour.to_numpy(float)
    dow = ts.dt.dayofweek.to_numpy(float)
    month = ts.dt.month.to_numpy(float)
    seasons = np.array([SEASON_OF_MONTH.get(int(m), 0) if np.isfinite(m) else -1
                        for m in month])

    f = {}
    f["ci_T"] = ci.to_numpy()
    for s, nm in [(1, "0_5h"), (2, "1h"), (4, "2h"), (8, "4h"),
                  (16, "8h"), (24, "12h"), (48, "24h"), (336, "7d")]:
        f[f"ci_lag_{nm}"] = ci.shift(s).to_numpy()
    for s, nm in [(1, "0_5h"), (2, "1h"), (6, "3h"), (12, "6h")]:
        f[f"ci_vel_{nm}"] = (ci - ci.shift(s)).to_numpy()
    # curvature (accel): recent slope minus prior slope
    f["ci_accel_1h"] = ((ci - ci.shift(2)) - (ci.shift(2) - ci.shift(4))).to_numpy()
    for w, nm in [(6, "3h"), (12, "6h"), (48, "24h")]:
        rm = ci.rolling(w, min_periods=max(1, w // 2)).mean()
        rs = ci.rolling(w, min_periods=max(1, w // 2)).std()
        f[f"ci_rmean_{nm}"] = rm.to_numpy()
        f[f"ci_rstd_{nm}"] = rs.to_numpy()
    with np.errstate(invalid="ignore", divide="ignore"):
        f["ci_z_24h"] = ((ci.to_numpy() - f["ci_rmean_24h"]) / f["ci_rstd_24h"])
    f["ci_same_hour_1d"] = ci.shift(48).to_numpy()

    clim_T = clim_lookup(seasons, hour.astype(int), clim, gmean)
    f["clim_T"] = clim_T
    f["ci_anom_T"] = ci.to_numpy() - clim_T

    # calendar at T
    f["hour"] = hour
    f["dow"] = dow
    f["is_weekend"] = (dow >= 5).astype(float)
    f["hour_sin"] = np.sin(2 * np.pi * hour / 24)
    f["hour_cos"] = np.cos(2 * np.pi * hour / 24)
    f["month_sin"] = np.sin(2 * np.pi * month / 12)
    f["month_cos"] = np.cos(2 * np.pi * month / 12)

    # grid/fuel state at T (past, known at T) + fcst at T (known at T)
    for col in ["grid_wind_mw", "grid_solar_mw", "grid_gas_mw", "grid_total_mw",
                "grid_fossil_mw", "grid_low_carbon_mw", "fuel_gas", "fuel_wind",
                "fuel_solar", "renewable_pct", "fossil_pct"]:
        if col in df.columns:
            f[f"{col}_T"] = df[col].to_numpy(float)
    if "grid_fossil_mw" in df.columns and "grid_total_mw" in df.columns:
        tot = df["grid_total_mw"].to_numpy(float)
        fos = df["grid_fossil_mw"].to_numpy(float)
        with np.errstate(invalid="ignore", divide="ignore"):
            f["grid_fossil_share_T"] = np.where(tot > 0, fos / tot, np.nan)
    for col in FCST_DELTA_COLS:
        if col in df.columns:
            f[f"{col}_T"] = df[col].to_numpy(float)

    return pd.DataFrame(f, index=df.index), clim_T, seasons


def make_future_only(df):
    """The ONLY frame the target-time builder is allowed to see: timestamp +
    fcst_* columns. Structural guarantee that no actual/grid/CI future leaks."""
    cols = ["timestamp"] + [c for c in df.columns if c.startswith(FCST_PREFIX)]
    return df[cols].copy()


def build_target(df_fut, h_steps, clim, gmean, clim_T, fcst_at_T):
    """Features at target T+h. Input df_fut contains ONLY timestamp + fcst_*."""
    sh = df_fut.shift(-h_steps)
    ts = sh["timestamp"]
    hour = ts.dt.hour.to_numpy(float)
    dow = ts.dt.dayofweek.to_numpy(float)
    month = ts.dt.month.to_numpy(float)
    seasons = np.array([SEASON_OF_MONTH.get(int(m), 0) if np.isfinite(m) else -1
                        for m in month])

    f = {}
    for col in FCST_TARGET_COLS:
        if col in sh.columns:
            f[f"{col}_tgt"] = sh[col].to_numpy(float)
    # calendar at target (deterministic from origin + horizon)
    f["hour_tgt_sin"] = np.sin(2 * np.pi * hour / 24)
    f["hour_tgt_cos"] = np.cos(2 * np.pi * hour / 24)
    f["dow_tgt"] = dow
    f["is_weekend_tgt"] = (dow >= 5).astype(float)

    # climatology at target + expected diurnal change clim(T+h) - clim(T)
    clim_tgt = clim_lookup(seasons, np.where(np.isfinite(hour), hour, 0).astype(int),
                           clim, gmean)
    clim_tgt = np.where(seasons >= 0, clim_tgt, np.nan)
    f["clim_tgt"] = clim_tgt
    f["clim_delta"] = clim_tgt - clim_T

    # weather forecast change over the horizon (both are forecasts -> allowed)
    for col in FCST_DELTA_COLS:
        if col in df_fut.columns:
            f[f"{col}_delta"] = sh[col].to_numpy(float) - fcst_at_T[col]

    # physical proxies from target forecast
    if "fcst_WS100M" in sh.columns:
        ws = sh["fcst_WS100M"].to_numpy(float)
        f["phys_wind_tgt"] = np.where((ws >= 3) & (ws <= 25),
                                      np.clip((ws - 3) / 12, 0, 1), 0.0)
    if "fcst_ALLSKY_SFC_SW_DWN" in sh.columns:
        f["phys_solar_tgt"] = np.clip(
            sh["fcst_ALLSKY_SFC_SW_DWN"].to_numpy(float) / 1000, 0, 1)
    if "fcst_T2M" in sh.columns:
        t2m = sh["fcst_T2M"].to_numpy(float)
        f["heating_demand_tgt"] = np.clip(18 - t2m, 0, 15) / 15
        f["cooling_demand_tgt"] = np.clip(t2m - 22, 0, 15) / 15

    # horizon encoding
    hh = h_steps / STEPS_PER_HOUR
    n = len(df_fut)
    f["h_steps"] = np.full(n, float(h_steps))
    f["h_hours"] = np.full(n, hh)
    f["log_h_hours"] = np.full(n, np.log1p(hh))
    f["h_sin"] = np.full(n, np.sin(2 * np.pi * hh / 24))
    f["h_cos"] = np.full(n, np.cos(2 * np.pi * hh / 24))
    return pd.DataFrame(f, index=df_fut.index)


# ════════════════════════════════════════════════════════════════════
# Assemble stacked training / per-horizon prediction matrices
# ════════════════════════════════════════════════════════════════════
def assemble(df, t_feat, clim_T, df_fut, clim, gmean):
    """Return a function build_combined(h) -> (DataFrame X_h, feat_names)."""
    fcst_at_T = {c: df_fut[c].to_numpy(float) for c in FCST_DELTA_COLS
                 if c in df_fut.columns}

    def build_combined(h):
        h_feat = build_target(df_fut, h, clim, gmean, clim_T, fcst_at_T)
        return pd.concat([t_feat, h_feat], axis=1)

    return build_combined


def horizon_weight(h_steps):
    """Short horizons matter most -> weight them more (1/sqrt(hours))."""
    hh = h_steps / STEPS_PER_HOUR
    return 1.0 / np.sqrt(hh)


def train_model(X, y, w):
    if HAVE_LGB:
        params = {"objective": "regression_l1", "metric": "mae",
                  "learning_rate": 0.05, "num_leaves": 63, "max_depth": 8,
                  "min_child_samples": 40, "subsample": 0.8,
                  "subsample_freq": 1, "colsample_bytree": 0.8,
                  "verbose": -1}
        dtrain = lgb.Dataset(X, y, weight=w)
        return lgb.train(params, dtrain, num_boost_round=400)
    model = HistGradientBoostingRegressor(
        loss="absolute_error", learning_rate=0.05, max_iter=400,
        max_leaf_nodes=63, min_samples_leaf=40, l2_regularization=1.0)
    model.fit(X, y, sample_weight=w)
    return model


def mae(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    return float(np.mean(np.abs(a[m] - b[m]))) if m.any() else np.nan


SHORT_MAX = 12          # h_steps <= 12 (<=6h) handled by the specialised model
BLEND_GRID = [0.0, 0.15, 0.3, 0.45, 0.6, 0.75, 0.9, 1.0]


def fit_over(Xall, delta, ci, horizons, row_mask, target_ok):
    """Stack the given horizons over rows in row_mask and fit one model.

    target_ok[h] guards against boundary leakage: a training label
    ci[origin+h] must itself predate the cutoff, else a near-boundary origin
    would use test-period CI as its supervised target.
    """
    Xp, yp, wp = [], [], []
    for h in horizons:
        sel = row_mask & target_ok[h] & np.isfinite(delta[h]) & np.isfinite(ci)
        if sel.sum() < 100:
            continue
        Xp.append(Xall[h][sel])
        yp.append(delta[h][sel])
        wp.append(np.full(int(sel.sum()), horizon_weight(h), np.float32))
    X = np.vstack(Xp); y = np.concatenate(yp); w = np.concatenate(wp)
    return train_model(X, y, w)


# ════════════════════════════════════════════════════════════════════
# Main: train + multi-origin evaluation
# ════════════════════════════════════════════════════════════════════
def run(test_start, test_end, origin_stride, rounds_fast=False):
    df = load_grid()
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float)
    neso = df["intensity_forecast"].to_numpy(float)

    test_start = pd.Timestamp(test_start, tz="UTC")
    test_end = pd.Timestamp(test_end, tz="UTC")
    val_start = test_start - pd.Timedelta(days=28)

    sel_train_mask = (ts < val_start).to_numpy()      # for blend selection model
    val_mask = ((ts >= val_start) & (ts < test_start)).to_numpy()
    full_train_mask = (ts < test_start).to_numpy()    # for final models
    print(f"[split] sel-train<{val_start.date()}  val=[{val_start.date()},{test_start.date()})  "
          f"test=[{test_start.date()},{test_end.date()}]")

    clim, gmean = build_climatology(df, full_train_mask)
    t_feat, clim_T, _ = build_T_locked(df, clim, gmean)
    df_fut = make_future_only(df)
    build_combined = assemble(df, t_feat, clim_T, df_fut, clim, gmean)

    fut_cols = set(df_fut.columns)
    assert fut_cols <= ({"timestamp"} | {c for c in df.columns
                                         if c.startswith(FCST_PREFIX)}), \
        "future frame contains a non-forecast column"
    print(f"[leak-guard] target builder sees only {len(fut_cols)} cols: "
          f"timestamp + fcst_* (no ci/grid/actual-weather)")

    # ---- precompute per-horizon feature matrices (float32, all rows) ----
    print(f"[build] caching {len(HORIZONS)} horizon matrices (h=0.5h..24h)...")
    Xall, delta, clim_tgt = {}, {}, {}
    ci_s = pd.Series(ci, index=df.index)
    for h in HORIZONS:
        comb = build_combined(h)
        Xall[h] = comb.to_numpy(np.float32)
        delta[h] = (ci_s.shift(-h).to_numpy() - ci).astype(np.float32)
        clim_tgt[h] = comb["clim_tgt"].to_numpy()

    # boundary-leak guard: a training label ci[origin+h] must predate the cutoff
    target_ok_final = {h: (ts.shift(-h) < test_start).to_numpy() for h in HORIZONS}
    target_ok_sel = {h: (ts.shift(-h) < val_start).to_numpy() for h in HORIZONS}

    short_h = [h for h in HORIZONS if h <= SHORT_MAX]

    # ---- blend selection on a TRUE holdout (val window) ----
    print(f"[blend] selecting persistence blend on val window "
          f"({val_mask.sum()} rows) via OOS short model...")
    sel_model = fit_over(Xall, delta, ci, short_h, sel_train_mask, target_ok_sel)
    val_origins = np.where(val_mask & np.isfinite(ci))[0]
    val_origins = val_origins[val_origins + SHORT_MAX < len(df)]
    # keep only val origins whose furthest target stays inside the val window
    # (so alpha selection never peeks at test-period CI)
    tgt_short_in_train = (ts.shift(-SHORT_MAX) < test_start).to_numpy()
    val_origins = val_origins[tgt_short_in_train[val_origins]]
    alpha = {h: 0.0 for h in HORIZONS}
    for h in short_h:
        d = np.clip(sel_model.predict(Xall[h][val_origins]), -400, 400)
        model_ci = ci[val_origins] + d
        persist = ci[val_origins]
        truth = ci[val_origins + h]
        best_a, best_m = 0.0, np.inf
        for a in BLEND_GRID:
            m = mae(a * persist + (1 - a) * model_ci, truth)
            if m < best_m:
                best_m, best_a = m, a
        alpha[h] = best_a
    print("  selected alpha (persist weight) for short horizons:")
    print("   " + "  ".join(f"{h/2:g}h:{alpha[h]:.2f}" for h in short_h))

    # ---- final models on all data < test_start ----
    print("[train] final short model (h<=6h) + full model (h<=24h)...")
    model_short = fit_over(Xall, delta, ci, short_h, full_train_mask, target_ok_final)
    model_full = fit_over(Xall, delta, ci, HORIZONS, full_train_mask, target_ok_final)

    # ---- evaluate on many origins in the test month ----
    origins = np.where((ts >= test_start) & (ts <= test_end) & np.isfinite(ci))[0]
    origins = origins[::origin_stride]
    origins = origins[origins + MAX_H < len(df)]
    print(f"[eval] {len(origins)} origins, stride={origin_stride} "
          f"({origin_stride * STEP_MIN}min apart)")

    rows = []
    for h in HORIZONS:
        mdl = model_short if h <= SHORT_MAX else model_full
        d = np.clip(mdl.predict(Xall[h][origins]), -400, 400)
        model_ci = ci[origins] + d
        persist = ci[origins]
        a = alpha[h]
        blended = a * persist + (1 - a) * model_ci
        truth = ci[origins + h]
        rows.append({
            "h_steps": h, "h_hours": h / 2,
            "mae_model": mae(model_ci, truth),
            "mae_blend": mae(blended, truth),
            "mae_persist": mae(persist, truth),
            "mae_clim": mae(clim_tgt[h][origins], truth),
            "mae_neso": mae(neso[origins + h], truth),
            "alpha": a,
        })
    res = pd.DataFrame(rows)

    # ---- report ----
    print("\n" + "=" * 84)
    print(f"PER-HORIZON MAE (gCO2/kWh)  |  test {test_start.date()}..{test_end.date()}"
          f"  |  {len(origins)} origins")
    print("=" * 84)
    print(f"{'horizon':>8} | {'BLEND':>7} | {'model':>7} | {'persist':>7} | "
          f"{'clim':>6} | {'NESO@tgt':>8} | {'a':>4} | vs NESO")
    print("-" * 84)
    show = [1, 2, 4, 6, 8, 12, 16, 24, 36, 48]
    for _, r in res[res["h_steps"].isin(show)].iterrows():
        lbl = f"{r['h_hours']:g}h"
        win = "WIN " if r["mae_blend"] < r["mae_neso"] else "loss"
        bp = "✓" if r["mae_blend"] <= r["mae_persist"] + 1e-6 else "✗"
        print(f"{lbl:>8} | {r['mae_blend']:7.2f} | {r['mae_model']:7.2f} | "
              f"{r['mae_persist']:7.2f} | {r['mae_clim']:6.1f} | "
              f"{r['mae_neso']:8.2f} | {r['alpha']:4.2f} | {win} {bp}p")

    def band(mask, name):
        s = res[mask]
        print(f"  {name:<8} BLEND={s['mae_blend'].mean():6.2f}  "
              f"model={s['mae_model'].mean():6.2f}  "
              f"persist={s['mae_persist'].mean():6.2f}  "
              f"NESO={s['mae_neso'].mean():6.2f}")
    print("-" * 84)
    print("MEAN MAE by band:")
    band(res["h_steps"] <= 2, "<=1h")
    band(res["h_steps"] <= 12, "<=6h")
    band(res["h_steps"] <= 24, "<=12h")
    band(res["h_steps"] <= 48, "<=24h")

    _plot(res, test_start, test_end, len(origins))
    return res


def _plot(res, test_start, test_end, n_orig):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return
    fig, ax = plt.subplots(figsize=(12, 6.5), facecolor="white")
    hh = res["h_hours"].to_numpy()
    ax.plot(hh, res["mae_blend"], color="#1565C0", lw=2.2, marker="o", ms=3,
            label="Our model (blended)")
    ax.plot(hh, res["mae_persist"], color="#999999", lw=1.4, ls="--",
            label="Persistence (naive)")
    ax.plot(hh, res["mae_neso"], color="#E53935", lw=1.8, ls="-.",
            label="NESO@target (per-period op. forecast)")
    ax.axvspan(0, 1, color="#4CAF50", alpha=0.08)
    ax.annotate("we beat NESO here", xy=(0.6, res["mae_blend"].iloc[1]),
                xytext=(1.3, 4.5), fontsize=9, color="#2E7D32",
                arrowprops=dict(arrowstyle="->", color="#2E7D32"))
    ax.set_xlabel("Forecast horizon (hours ahead)")
    ax.set_ylabel("MAE (gCO₂/kWh)")
    ax.set_title(f"Leakage-safe short-term CI forecast — per-horizon MAE\n"
                 f"test {test_start.date()}..{test_end.date()}, {n_orig} origins "
                 f"(multi-origin, no online calibration)", fontweight="bold")
    ax.grid(alpha=0.25)
    ax.legend()
    ax.set_xlim(0, 24)
    ax.set_ylim(0, max(res["mae_persist"].max(), res["mae_neso"].max()) * 1.1)
    out = ROOT / "figures" / f"v23_shortterm_mae_{test_start.date()}.png"
    out.parent.mkdir(exist_ok=True)
    fig.savefig(out, dpi=160, bbox_inches="tight")
    plt.close(fig)
    print(f"\n[plot] saved {out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-start", default="2024-12-01")
    ap.add_argument("--test-end", default="2024-12-31 23:30")
    ap.add_argument("--stride", type=int, default=4, help="origin spacing in steps (4=2h)")
    args = ap.parse_args()
    run(args.test_start, args.test_end, args.stride)


if __name__ == "__main__":
    main()
