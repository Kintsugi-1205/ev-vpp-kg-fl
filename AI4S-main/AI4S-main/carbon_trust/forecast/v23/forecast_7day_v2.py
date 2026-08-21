#!/usr/bin/env python3
"""Enhanced, strictly-leakage-safe 7-day (336 x 30-min) carbon-intensity forecaster.

Adds the LEGITIMATE techniques the iteration report (docs/iteration-evolution-report.md)
credits, which the first forecast_7day.py omitted — but WITHOUT the leaky EMA
post-processing in forecast.py (which corrects predictions using the FUTURE actual
CI inside the forecast window; see _leak_test_ema.py for the proof):

  + U-shaped sample weights      : up-weight BOTH short and long horizons
                                   (forecast_7day.py used 1/sqrt(h), which decays
                                    monotonically and starves the long horizons).
  + LGB + CB + XGB ensemble      : mean of three gradient-boosters (vs single LGB).
  + (month,hour) wind-bias map   : correct fcst wind speed from TRAIN-ONLY bias
                                    (leak-safe: the map never sees post-cutoff actuals).
  + dense multi-output training  : per-horizon experts <=6h + one ensemble over a
                                    dense long-horizon grid, predicting all 336 steps.
  + light smoothing              : 75% raw + 25% size-3 box filter.
  + leakage-safe recent bias     : subtract the model's bias estimated ONLY from
                                    residuals whose target time <= cutoff.

Leakage discipline (HARD):
  - every target-time feature is a forecast (fcst_*) or calendar only — inherited
    from the placebo-verified builders in clean_forecast_st.py / _improve.py;
  - the wind-bias map and recent-bias both use ONLY data < cutoff;
  - a built-in placebo leak-check (--leak-check, on by default) destroys all
    post-origin non-forecast data and asserts the origin's features are unchanged.

Modes:
  (batch, default)  one forecast of all 336 steps from T0, trained on data < T0.
  --rolling         production simulation: re-forecast the next 24h each day using
                    data observed up to that day (yesterday's actuals ARE known),
                    concatenated into a 7-day curve — the LEGITIMATE way to get the
                    benefit the leaky EMA fakes.

Run:  .venv/bin/python forecast/v23/forecast_7day_v2.py [--rolling] [--t0 2024-12-24]
"""
import argparse
import importlib.util
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location(
    "cfimp", Path(__file__).resolve().parent / "clean_forecast_st_improve.py")
I = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(I)
M = I.M

import lightgbm as lgb  # noqa: E402
import xgboost as xgb   # noqa: E402
try:
    import catboost as cb
    # Set V2_DISABLE_CB=1 to ablate CatBoost (fall back to LGB+XGB) for A/B comparison.
    HAVE_CB = os.environ.get("V2_DISABLE_CB", "") != "1"
except Exception:
    HAVE_CB = False

# (month,hour) wind-forecast bias correction — INLINED from
# forecast/validate_v11_production.py (that module hard-imports catboost, which is
# unavailable offline here). Leakage-safe: the bias map is built on TRAIN rows only
# (bias = actual - forecast by month/hour); applying it to future rows uses only the
# historical map, never a post-cutoff actual.
FCST_WS_COLS = ["fcst_WS10M", "fcst_WS80M"]
MULTIPOINT_WS_COLS = ["fcst_WS10M_humber", "fcst_WS100M_humber",
                      "fcst_WS10M_highlands", "fcst_WS100M_highlands",
                      "fcst_WS10M_wales", "fcst_WS100M_wales"]
ACTUAL_WS_MAP = {"fcst_WS10M": "WS10M"}


def build_wind_bias_map(df, train_mask):
    """(month,hour) wind-forecast bias from TRAINING data only."""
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
    """Correct fcst wind columns using the train-only (month,hour) bias map."""
    df = df.copy()
    months = df["timestamp"].dt.month.values
    hours = df["timestamp"].dt.hour.values
    for fcst_col, bias_dict in bias_map.items():
        if fcst_col not in df.columns:
            continue
        corrected = df[fcst_col].values.copy()
        for (m, h), bias in bias_dict.items():
            corrected[(months == m) & (hours == h)] += bias
        df[fcst_col] = corrected
    for col in MULTIPOINT_WS_COLS:
        if col not in df.columns:
            continue
        base_col = "fcst_WS10M" if "WS10M" in col else "fcst_WS80M"
        if base_col in bias_map:
            corrected = df[col].values.copy()
            for (m, h), bias in bias_map[base_col].items():
                corrected[(months == m) & (hours == h)] += bias
            df[col] = corrected
    return df

H_ALL = list(range(1, 337))                 # 336 half-hour steps = 7 days
SHORT_H = list(range(1, 13))                # <=6h per-horizon experts
LONG_GRID = (list(range(2, 49, 2)) + list(range(52, 146, 4)) +
             list(range(148, 337, 8)))      # dense-ish long-horizon training grid
BIAS_WIN = 672                              # 14d window for leak-safe recent bias
ORIGIN_STRIDE = 3                           # subsample training origins (speed)


def mae(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    return float(np.mean(np.abs(a[m] - b[m]))) if m.any() else np.nan


def u_shaped_weight(h_steps):
    """U-shaped horizon weight: high at short AND long horizons, low in the middle.
    Pure function of the horizon -> cannot leak."""
    hh = np.asarray(h_steps, float) / 2.0                 # hours
    short = 1.0 / (1.0 + np.log1p(hh))                    # decays from ~1
    long = 0.5 + 0.5 * np.sqrt(hh / 168.0)                # rises toward ~1
    return (short + 0.5 * long).astype(np.float32)


def _boosters(X, y, w, seed=None, colsample=0.8):
    """Train LGB + XGB (+ CB) on one stacked (origin x horizon) training set.
    `seed` / `colsample` are exposed for ablation experiments (e.g. _phase20_rigorous.py
    pairs OFF/ON under a FIXED seed and colsample=1.0 to isolate a feature's effect from
    column-subsample noise). Production callers keep the defaults (behaviour unchanged)."""
    models = []
    lgb_params = dict(objective="regression_l1", metric="mae", learning_rate=0.05,
                      num_leaves=63, max_depth=8, min_child_samples=40,
                      subsample=0.8, subsample_freq=1, colsample_bytree=colsample,
                      verbose=-1, num_threads=0)
    if seed is not None:
        lgb_params["seed"] = seed
    models.append(("lgb", lgb.train(lgb_params, lgb.Dataset(X, y, weight=w),
                                     num_boost_round=400)))
    xgb_kw = dict(n_estimators=400, learning_rate=0.05, max_depth=7, subsample=0.8,
                  colsample_bytree=colsample, objective="reg:absoluteerror", n_jobs=0,
                  verbosity=0)
    if seed is not None:
        xgb_kw["random_state"] = seed
    models.append(("xgb", xgb.XGBRegressor(**xgb_kw).fit(X, y, sample_weight=w)))
    if HAVE_CB:
        # CatBoost uses thread_count=-1 (not 0) to mean "all cores"; 0 triggers
        # an unsigned-conversion error inside the C++ core.
        cb_kw = dict(iterations=400, learning_rate=0.05, depth=8, loss_function="MAE",
                     verbose=False, thread_count=-1)
        if seed is not None:
            cb_kw["random_seed"] = seed
        if colsample != 0.8:
            cb_kw["rsm"] = colsample
        models.append(("cb", cb.CatBoostRegressor(**cb_kw).fit(X, y, sample_weight=w)))
    return models


def _ens_predict(models, X):
    """Mean of the boosters' predictions (clip to a sane delta range)."""
    ps = [m.predict(X) for _, m in models]
    return np.clip(np.mean(ps, axis=0), -400, 400)


def _build_frames(df):
    """Leakage-safe feature frames (shared by all horizons). Identical builders to
    the placebo-verified clean_forecast_st / _improve pipeline."""
    return df


def _make_builders(df, train_mask):
    clim, gmean = M.build_climatology(df, train_mask)
    t_feat, clim_T, _ = M.build_T_locked(df, clim, gmean)
    df_fut = M.make_future_only(df)
    fcst_at_T = {c: df_fut[c].to_numpy(float) for c in M.FCST_DELTA_COLS
                 if c in df_fut.columns}
    ex_T, slope1h, slope3h, windpowT = I.extra_T_locked(df)

    # --- Phase 20: target-aligned same-hour-yesterday anchor -------------------
    # For a forecast of T0+h, the value CI(T0+h-24h) is a REAL, already-observed
    # measurement whenever h<=48 (24h), because T0+h-24h <= T0. A two-origin A/B
    # (_phase20_ab.py, winter 2024-12-24 + summer 2024-06-10) showed the anchor only
    # helps CONSISTENTLY in the 12-24h hours band (steps 25..48): there it cut the
    # 18-24h pointwise MAE by 2.0 (winter) / 1.1 (summer). Below 12h it injected
    # yesterday's noise into the already-strong <=6h experts (summer 0-6h +0.8), and
    # >24h is unaffected by construction. So the anchor is GATED to 24<h<=48. For
    # h>48 it would reference post-origin actuals -> NaN (the built-in placebo
    # leak-check at h=144/336 enforces this; boosters treat all-NaN as missing).
    # Two columns: the raw lagged level and its delta vs the origin CI (matched to the
    # ensemble's delta target). Kept local to this module — shared builders untouched.
    ci_arr = pd.Series(df["ci_actual"].to_numpy(float))
    ci_np = ci_arr.to_numpy(np.float32)
    n = len(df)

    def _samehh(h):
        if 24 < h <= 48:
            lag = ci_arr.shift(48 - h).to_numpy(np.float32)   # CI(i+h-48) = CI(T+h-24h)
            return np.column_stack([lag, lag - ci_np]).astype(np.float32)
        return np.full((n, 2), np.nan, np.float32)

    def build_combined(h):
        base = pd.concat(
            [t_feat, M.build_target(df_fut, h, clim, gmean, clim_T, fcst_at_T),
             ex_T, I.extra_target(df_fut, df, h, slope1h, slope3h, windpowT)],
            axis=1).to_numpy(np.float32)
        # Phase 20 same-hour anchor: rigorously validated as NOT ROBUST
        # (_phase20_rigorous.py — paired multi-seed/multi-origin diff mean -0.77 g/kWh
        # but 95% CI [-2.06, +0.52] includes 0, and origin 2024-09-15 REGRESSED +4.24
        # at 0-of-3 seeds). DISABLED by default; set V2_SAMEHH=1 to reproduce the A/B.
        # Production forecasts use the baseline (no anchor).
        if os.environ.get("V2_SAMEHH", "") != "1":
            return base
        return np.hstack([base, _samehh(h)])
    return build_combined


def _fit_models(df, ci, ci_s, build_combined, train_mask, cutoff, ts, long_grid=LONG_GRID):
    """Per-horizon short experts (<=6h) + a dense long ensemble. All training
    labels have target time < cutoff (no boundary leak). `long_grid` lets the
    rolling mode train only the horizons it needs (<=24h)."""
    target_ok = {h: (ts.shift(-h) < cutoff).to_numpy() for h in set(SHORT_H) | set(long_grid)}

    def stack(horizons):
        Xs, ys, ws = [], [], []
        for h in horizons:
            comb = build_combined(h)
            d = ci_s.shift(-h).to_numpy() - ci
            sel = train_mask & target_ok[h] & np.isfinite(d) & np.isfinite(ci)
            sel = sel & (np.arange(len(df)) % ORIGIN_STRIDE == 0)
            if sel.sum() < 100:
                continue
            Xs.append(comb[sel]); ys.append(d[sel].astype(np.float32))
            ws.append(np.full(int(sel.sum()), 0, np.float32) + u_shaped_weight(h))
        return np.vstack(Xs), np.concatenate(ys), np.concatenate(ws)

    short = {}
    for h in SHORT_H:
        Xh, yh, wh = stack([h])
        short[h] = _boosters(Xh, yh, wh)
    Xl, yl, wl = stack(long_grid)
    long = _boosters(Xl, yl, wl)
    return short, long


def _forecast_from(df, ci, ci_s, build_combined, short, long, T0_idx, ts,
                   horizons, cutoff_idx):
    """Predict CI at T0+h for h in `horizons`; subtract leak-safe recent bias
    (residuals from origins fully observed by `cutoff_idx`). Returns pred array."""
    lo = max(0, T0_idx - BIAS_WIN)
    hol, low = I._is_holiday(ts)
    stable = 1.0 - float(np.clip(hol[T0_idx] + low[T0_idx], 0, 1))
    preds = []
    for h in horizons:
        comb = build_combined(h)
        models = short[h] if h in short else long
        d_full = _ens_predict(models, comb)
        pred_full = ci + d_full
        # recent bias from origins j with j+h <= cutoff (fully observed)
        resid = pred_full - ci_s.shift(-h).to_numpy()
        seg = resid[lo:cutoff_idx - h + 1]
        seg = seg[np.isfinite(seg)]
        bias = 0.6 * np.median(seg) * stable if seg.size >= 5 else 0.0
        preds.append(pred_full[T0_idx] - bias)
    return np.array(preds)


def _smooth(x):
    """Light smoothing: 75% raw + 25% size-3 box (edge-safe)."""
    k = np.convolve(x, np.ones(3) / 3.0, mode="same")
    k[0], k[-1] = x[0], x[-1]
    return 0.75 * x + 0.25 * k


def leak_check(df, ts, ci, T0_idx, build_combined_fn):
    """Placebo: destroy ALL post-T0 non-forecast data, rebuild the origin's feature
    vectors; they MUST be unchanged (=> prediction depends only on <=T0 + fcst_*)."""
    nonfcst = [c for c in df.columns if c != "timestamp"
               and not c.startswith(M.FCST_PREFIX)]
    bc_ref = build_combined_fn(df)
    dfc = df.copy()
    dfc.loc[np.arange(len(df)) > T0_idx, nonfcst] = np.nan
    bc_cor = build_combined_fn(dfc)
    bad = 0
    for h in [1, 12, 48, 144, 336]:
        a, b = bc_ref(h)[T0_idx], bc_cor(h)[T0_idx]
        both_nan = np.isnan(a) & np.isnan(b)
        if not (both_nan | np.isclose(a, b, equal_nan=False)).all():
            bad += 1
    if bad:
        print(f"[leak-check] ❌ {bad} horizons changed — LEAK!"); raise SystemExit(1)
    print("[leak-check] ✅ origin features unchanged when post-T0 non-forecast "
          "data destroyed (5 horizons) — leakage-safe.")


def run_batch(T0, do_leakcheck=True):
    df = M.load_grid()
    ts0 = df["timestamp"]
    T0 = pd.Timestamp(T0, tz="UTC")
    train_mask = (ts0 < T0).to_numpy()
    # leak-safe wind-bias correction (map built on train only)
    bias_map = build_wind_bias_map(df, train_mask)
    df = apply_wind_bias_correction(df, bias_map)
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float); ci_s = pd.Series(ci)
    neso = df["intensity_forecast"].to_numpy(float)
    T0_idx = int(np.where(ts == T0)[0][0])
    print(f"[v2-batch] T0={T0}  train rows={train_mask.sum()}  "
          f"wind-bias cols corrected={len(bias_map)}  catboost={HAVE_CB}")

    if do_leakcheck:
        def bc_fn(d):
            return _make_builders(d, (d['timestamp'] < T0).to_numpy())
        leak_check(df, ts, ci, T0_idx, bc_fn)

    build_combined = _make_builders(df, train_mask)
    print("[train] U-weighted per-horizon experts + long ensemble (LGB+XGB"
          + ("+CB" if HAVE_CB else "") + ")...")
    short, long = _fit_models(df, ci, ci_s, build_combined, train_mask, T0, ts)
    print("[predict] 336 steps + leak-safe recent bias + light smoothing...")
    pred = _forecast_from(df, ci, ci_s, build_combined, short, long, T0_idx, ts,
                          H_ALL, T0_idx)
    pred = _smooth(pred)
    actual = ci[T0_idx + np.array(H_ALL)]
    neso_f = neso[T0_idx + np.array(H_ALL)]
    persist = np.full(len(H_ALL), ci[T0_idx])
    _report(pred, actual, neso_f, persist, ts, T0_idx, T0, tag="v2-batch")
    return pred, actual, neso_f


def run_rolling(T0, days=7):
    """Production simulation: each day d, retrain on data < (T0 + d days) and
    forecast the next 24h. Concatenate into a 7-day curve. Leakage-safe BY
    CONSTRUCTION — at day d, days 0..d-1 actuals are genuinely observed."""
    df0 = M.load_grid()
    ts0 = df0["timestamp"]
    T0 = pd.Timestamp(T0, tz="UTC")
    preds, actuals, nesos = [], [], []
    for d in range(days):
        cutoff = T0 + pd.Timedelta(days=d)
        train_mask = (ts0 < cutoff).to_numpy()
        df = apply_wind_bias_correction(df0.copy(), build_wind_bias_map(df0, train_mask))
        ts = df["timestamp"]; ci = df["ci_actual"].to_numpy(float); ci_s = pd.Series(ci)
        neso = df["intensity_forecast"].to_numpy(float)
        c_idx = int(np.where(ts == cutoff)[0][0])
        build_combined = _make_builders(df, train_mask)
        short, long = _fit_models(df, ci, ci_s, build_combined, train_mask, cutoff, ts,
                                  long_grid=list(range(14, 49, 2)))  # rolling only needs <=24h
        day_h = list(range(1, 49))  # next 24h at this origin
        p = _forecast_from(df, ci, ci_s, build_combined, short, long, c_idx, ts,
                           day_h, c_idx)
        p = _smooth(p)
        preds.append(p); actuals.append(ci[c_idx + np.array(day_h)])
        nesos.append(neso[c_idx + np.array(day_h)])
        print(f"[rolling] day {d}: origin {cutoff.date()}  24h MAE={mae(p, actuals[-1]):.2f}")
    pred = np.concatenate(preds); actual = np.concatenate(actuals); neso_f = np.concatenate(nesos)
    persist = pred * 0 + df0['ci_actual'].to_numpy(float)[int(np.where(ts0 == T0)[0][0])]
    ts_full = pd.Series(pd.date_range(T0 + pd.Timedelta(minutes=30), periods=len(pred), freq="30min", tz="UTC"))
    print("\n[rolling] full 7-day stitched from 7 daily 24h forecasts:")
    _report(pred, actual, neso_f, persist.values if hasattr(persist, "values") else persist,
            ts_full, 0, T0, tag="v2-rolling", ts_is_series=True)
    return pred, actual, neso_f


def _report(pred, actual, neso_f, persist, ts, T0_idx, T0, tag, ts_is_series=False):
    print("\n" + "=" * 60)
    print(f"{tag.upper()}  |  origin {T0:%Y-%m-%d %H:%M}  |  {len(pred)} x 30-min")
    print("=" * 60)
    print(f"{'horizon':>8} | {'MODEL':>7} | {'persist':>8} | {'NESO':>7}")
    print("-" * 60)
    for hh, lbl in [(6, "6h"), (12, "12h"), (24, "1d"), (48, "2d"),
                    (72, "3d"), (120, "5d"), (168, "7d")]:
        k = min(hh * 2, len(pred))
        print(f"{lbl:>8} | {mae(pred[:k], actual[:k]):7.2f} | "
              f"{mae(persist[:k], actual[:k]):8.2f} | {mae(neso_f[:k], actual[:k]):7.2f}")
    print("-" * 60)
    print(f"{'OVERALL':>8} | {mae(pred, actual):7.2f} | {mae(persist, actual):8.2f} | "
          f"{mae(neso_f, actual):7.2f}   (avg CI {np.nanmean(actual):.1f})")
    tstamp = ts if ts_is_series else ts.iloc[T0_idx + np.arange(1, len(pred) + 1)].reset_index(drop=True)
    out = pd.DataFrame({"timestamp": pd.to_datetime(tstamp).values,
                        "horizon_h": np.arange(1, len(pred) + 1) / 2,
                        "pred": pred, "actual": actual, "neso": neso_f})
    csv = ROOT / "data" / "output" / f"{tag}_{T0:%Y-%m-%d}.csv"
    csv.parent.mkdir(parents=True, exist_ok=True); out.to_csv(csv, index=False)
    print(f"[out] -> {csv}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--t0", default="2024-12-24")
    ap.add_argument("--rolling", action="store_true")
    ap.add_argument("--no-leakcheck", action="store_true")
    args = ap.parse_args()
    if args.rolling:
        run_rolling(args.t0)
    else:
        run_batch(args.t0, do_leakcheck=not args.no_leakcheck)


if __name__ == "__main__":
    main()
