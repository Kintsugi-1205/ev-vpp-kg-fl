#!/usr/bin/env python3
"""Best-of-everything 7-day (336 × 30-min) carbon-intensity forecaster.

Improvements over forecast_7day_v2.py:
  + fuel-lag T-locked features : fuel_gas / fuel_wind / renewable_pct lags
                                  1h / 2h / 6h / 12h + velocity (already-known
                                  at T, absent from build_T_locked which only
                                  keeps the instantaneous _T value).
  + Elexon WINDFOR feature      : Elexon's own lead-matched wind-generation
                                  forecast at the target time, using the most
                                  recent publication ≤ T0 (leakage-safe).
                                  Gracefully skips if CSV absent.
  + long-regime extras (h > 12) : Fourier amp24 + per-horizon projection,
                                  T2M × hour interaction, CI atlas p25/p75.
                                  Gated so short experts (h ≤ 12) are unaffected.
  + quantile output (q10 / q90) : separate LGB models with quantile objective,
                                  same features + same horizon grid.
  + 4-season walk-forward eval  : batch runs at winter / spring / summer /
                                  autumn origins; MAE table + figure.

Leakage guarantees are inherited from v2:
  - all T-locked ops are backward w.r.t. origin;
  - target-time uses only fcst_* or elexon lead-matched (published before T0);
  - fuel lags are shifted backward from T0;
  - built-in placebo leak-check (--no-leakcheck to skip).

Run:
  .venv/bin/python forecast/v23/forecast_7day_v3.py [--t0 2024-12-24]
  .venv/bin/python forecast/v23/forecast_7day_v3.py --all-origins
"""
import argparse
import glob
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

try:
    from carbon_trust.forecast.v23 import clean_forecast_st_improve as I
    M = I.M
except ImportError:
    import importlib.util
    _spec_i = importlib.util.spec_from_file_location(
        "cfimp", Path(__file__).resolve().parent / "clean_forecast_st_improve.py")
    I = importlib.util.module_from_spec(_spec_i); _spec_i.loader.exec_module(I)
    M = I.M

import lightgbm as lgb   # noqa: E402
import xgboost as xgb    # noqa: E402
try:
    import catboost as cb
    HAVE_CB = os.environ.get("V3_DISABLE_CB", "") != "1"
except Exception:
    HAVE_CB = False

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    HAVE_PLT = True
except Exception:
    HAVE_PLT = False

# ── constants ──────────────────────────────────────────────────────────────
H_ALL      = list(range(1, 337))
SHORT_H    = list(range(1, 25))           # ≤12h per-horizon experts (was ≤6h)
MED_H      = list(range(13, 49))          # 6h-24h medium-range specialists
LONG_GRID  = (list(range(2, 49, 2)) +
              list(range(52, 146, 4)) +
              list(range(148, 337, 8)))
LONG_GRID_LONG = [h for h in LONG_GRID if h > 48]   # exclude SHORT_H+MED_H overlap
BIAS_WIN   = 672                          # 14-day window
ORIG_STRIDE = 3

FCST_WS_COLS     = ["fcst_WS10M", "fcst_WS80M"]
MULTIPOINT_COLS  = ["fcst_WS10M_humber", "fcst_WS100M_humber",
                    "fcst_WS10M_highlands", "fcst_WS100M_highlands",
                    "fcst_WS10M_wales", "fcst_WS100M_wales"]
ACTUAL_WS_MAP    = {"fcst_WS10M": "WS10M"}

WINDFOR_GLOB = str(ROOT / "data" / "uk_aligned" / "elexon_WINDFOR_*.csv")

SEASONS = {
    "winter": "2024-12-24",
    "spring": "2024-03-21",
    "summer": "2024-06-21",
    "autumn": "2024-09-21",
}


# ── Elexon lead-matched feature ────────────────────────────────────────────
def _load_elexon_windfor():
    """Return (wf_issues dict, grid_epoch→hour_key fn) or None if absent."""
    files = sorted(glob.glob(WINDFOR_GLOB))
    if not files:
        return None
    dfs = [pd.read_csv(f) for f in files]
    wf = pd.concat(dfs, ignore_index=True)
    wf = wf.drop_duplicates(subset=["publishTime", "startTime"], keep="first")
    t   = pd.to_datetime(wf["startTime"],  utc=True).dt.floor("h")
    pub = pd.to_datetime(wf["publishTime"], utc=True)
    tgt = (t.astype("int64")   // 10**9).to_numpy()
    pub_e = (pub.astype("int64") // 10**9).to_numpy()
    val = wf["generation"].to_numpy(float)
    order = np.lexsort((pub_e, tgt))
    tgt, pub_e, val = tgt[order], pub_e[order], val[order]
    issues = {}
    bounds = np.where(np.diff(tgt) != 0)[0] + 1
    for grp in np.split(np.arange(len(tgt)), bounds):
        if grp.size:
            issues[int(tgt[grp[0]])] = (pub_e[grp], val[grp])
    print(f"[elexon] loaded {len(files)} WINDFOR file(s); "
          f"{len(issues)} target-hours indexed")
    return issues


def _leadmatched_col(grid_epoch, hour_key, issues, h_steps, rows):
    """Elexon forecast for target ts[i+h], published ≤ ts[i]. Compact loop."""
    n  = len(grid_epoch)
    tk = pd.Series(hour_key, dtype="int64").shift(-h_steps).to_numpy()
    out = np.full(n, np.nan, dtype=np.float32)
    for i in rows:
        k = tk[i]
        if not np.isfinite(float(k)):
            continue
        ent = issues.get(int(k))
        if ent is None:
            continue
        pubs, vals = ent
        j = np.searchsorted(pubs, grid_epoch[i], side="right") - 1
        if j >= 0:
            out[i] = vals[j]
    return out


# ── wind-bias correction (identical to v2) ─────────────────────────────────
def _build_wind_bias_map(df, train_mask):
    train = df[train_mask].copy()
    train["month"] = train["timestamp"].dt.month
    train["hour"]  = train["timestamp"].dt.hour
    bias_map = {}
    for fcst_col in FCST_WS_COLS:
        act = ACTUAL_WS_MAP.get(fcst_col)
        if act not in df.columns or fcst_col not in df.columns:
            continue
        valid = np.isfinite(train[fcst_col].values) & np.isfinite(train[act].values)
        if valid.sum() < 50:
            continue
        sub = train[valid].copy()
        sub["_b"] = sub[act].values - sub[fcst_col].values
        grp = sub.groupby(["month", "hour"])["_b"].agg(["mean", "count"])
        grp = grp[grp["count"] >= 5]
        bias_map[fcst_col] = grp["mean"].to_dict()
    return bias_map


def _apply_wind_bias(df, bias_map):
    df = df.copy()
    months = df["timestamp"].dt.month.values
    hours  = df["timestamp"].dt.hour.values
    for fc, bdict in bias_map.items():
        if fc not in df.columns:
            continue
        corr = df[fc].values.copy()
        for (m, h), b in bdict.items():
            corr[(months == m) & (hours == h)] += b
        df[fc] = corr
    for col in MULTIPOINT_COLS:
        if col not in df.columns:
            continue
        base = "fcst_WS10M" if "WS10M" in col else "fcst_WS80M"
        if base in bias_map:
            corr = df[col].values.copy()
            for (m, h), b in bias_map[base].items():
                corr[(months == m) & (hours == h)] += b
            df[col] = corr
    return df


# ── fuel-lag T-locked features (NEW in v3) ─────────────────────────────────
def _extra_fuel_lags(df):
    """fuel_gas / fuel_wind / renewable_pct lags + velocity, all ≤ T."""
    cols = ["fuel_gas", "fuel_wind", "renewable_pct"]
    f = {}
    for col in cols:
        if col not in df.columns:
            continue
        s = df[col].astype(float)
        for steps, nm in [(2, "1h"), (4, "2h"), (12, "6h"), (24, "12h")]:
            f[f"{col}_lag_{nm}"] = s.shift(steps).to_numpy()
        f[f"{col}_vel_1h"] = (s - s.shift(2)).to_numpy()
    return pd.DataFrame(f, index=df.index)


# ── Fourier + Atlas features (long-regime only, gated at h > 12) ──────────
def _fourier_amp24(df):
    """T-locked: amplitude of 24h CI oscillation from last 7d backward window.

    Uses np.fft on a 336-step (7-day) window ending at row i.
    Period of interest: 48 steps = 24h → freq index 336/48 = 7.
    Returns float32 array, shape (n,).  NaN where insufficient history.
    """
    ci = df["ci_actual"].astype(float).to_numpy()
    n = len(ci)
    WIN = 336
    FREQ_IDX = 7   # WIN / 48
    amp = np.full(n, np.nan, dtype=np.float32)
    for i in range(WIN, n):
        seg = ci[i - WIN: i]
        if np.isfinite(seg).mean() < 0.85:
            continue
        seg = seg.copy()
        nan_mask = ~np.isfinite(seg)
        seg[nan_mask] = np.nanmean(seg)
        seg_c = seg - seg.mean()
        X = np.fft.rfft(seg_c)
        amp[i] = float(2 * abs(X[FREQ_IDX]) / WIN)
    return amp


def _fourier_proj_at_h(amp24, hours_at_T, h_steps):
    """Projection of CI amplitude at T+h from recent 24h Fourier component."""
    phase_T   = 2 * np.pi * hours_at_T / 24.0
    delta_phi = 2 * np.pi * (h_steps / 2.0) / 24.0
    return (amp24 * np.cos(phase_T + delta_phi)).astype(np.float32)


def _build_ci_atlas(df, train_mask):
    """Build (season, hour) → (p25, p75) from training CI only (no leak)."""
    ci      = df["ci_actual"].to_numpy(float)
    months  = df["timestamp"].dt.month.to_numpy()
    hours   = df["timestamp"].dt.hour.to_numpy()
    seasons = np.array([M.SEASON_OF_MONTH.get(int(m), 0) for m in months])
    atlas   = {}
    for s in range(4):
        for h in range(24):
            sel = train_mask & (seasons == s) & (hours == h) & np.isfinite(ci)
            if sel.sum() >= 10:
                atlas[(s, h)] = (
                    float(np.percentile(ci[sel], 25)),
                    float(np.percentile(ci[sel], 75)),
                )
    gmean_p25 = float(np.nanpercentile(ci[train_mask & np.isfinite(ci)], 25))
    gmean_p75 = float(np.nanpercentile(ci[train_mask & np.isfinite(ci)], 75))
    return atlas, gmean_p25, gmean_p75


def _atlas_at_tgt(df_fut, h_steps, atlas, gmean_p25, gmean_p75):
    """Look up p25/p75 at target time T+h.  Uses only calendar → no leak."""
    sh      = df_fut.shift(-h_steps)
    months  = sh["timestamp"].dt.month.to_numpy()
    hours   = sh["timestamp"].dt.hour.to_numpy()
    seasons = np.array([M.SEASON_OF_MONTH.get(int(m), 0) if np.isfinite(m) else -1
                        for m in months])
    n = len(sh)
    p25 = np.full(n, np.nan, dtype=np.float32)
    p75 = np.full(n, np.nan, dtype=np.float32)
    for i in range(n):
        s, h = int(seasons[i]), int(hours[i]) if np.isfinite(hours[i]) else -1
        if s < 0 or h < 0:
            continue
        entry = atlas.get((s, h))
        if entry:
            p25[i], p75[i] = entry
        else:
            p25[i], p75[i] = gmean_p25, gmean_p75
    return p25, p75


# ── U-shaped sample weight (identical to v2) ──────────────────────────────
def _u_weight(h_steps):
    hh    = np.asarray(h_steps, float) / 2.0
    short = 1.0 / (1.0 + np.log1p(hh))
    long  = 0.5 + 0.5 * np.sqrt(hh / 168.0)
    return (short + 0.5 * long).astype(np.float32)


# ── model training ─────────────────────────────────────────────────────────
def _boosters(X, y, w):
    """LGB + XGB (+ CB) point-forecast ensemble."""
    params_l = dict(objective="regression_l1", metric="mae", learning_rate=0.05,
                    num_leaves=63, max_depth=8, min_child_samples=40,
                    subsample=0.8, subsample_freq=1, colsample_bytree=0.8,
                    verbose=-1, num_threads=0)
    models = [("lgb", lgb.train(params_l, lgb.Dataset(X, y, weight=w),
                                num_boost_round=400))]
    models.append(("xgb", xgb.XGBRegressor(
        n_estimators=400, learning_rate=0.05, max_depth=7, subsample=0.8,
        colsample_bytree=0.8, objective="reg:absoluteerror", n_jobs=0,
        verbosity=0).fit(X, y, sample_weight=w)))
    if HAVE_CB:
        models.append(("cb", cb.CatBoostRegressor(
            iterations=400, learning_rate=0.05, depth=8,
            loss_function="MAE", verbose=False,
            thread_count=-1).fit(X, y, sample_weight=w)))
    return models


def _quantile_booster(X, y, w, alpha):
    """Single LGB quantile model."""
    p = dict(objective="quantile", alpha=alpha, metric="quantile",
             learning_rate=0.05, num_leaves=63, max_depth=8,
             min_child_samples=40, subsample=0.8, subsample_freq=1,
             colsample_bytree=0.8, verbose=-1, num_threads=0)
    return lgb.train(p, lgb.Dataset(X, y, weight=w), num_boost_round=300)


def _ens_predict(models, X):
    ps = [m.predict(X) for _, m in models]
    return np.clip(np.mean(ps, axis=0), -400, 400)


# ── feature builder ────────────────────────────────────────────────────────
def _make_builders_v3(df, train_mask, elexon_issues=None):
    """Extend v2 builders with fuel lags + Elexon WINDFOR + long-regime extras.

    Long-regime extras (h > 12 only, gated):
      A: Fourier amp24 + per-horizon projection (captures 24h CI periodicity)
      B: T2M × hour interaction at target (cold-evening demand proxy)
      C: CI atlas p25/p75 at target (robust seasonality quantiles)
    """
    clim, gmean = M.build_climatology(df, train_mask)
    t_feat, clim_T, _ = M.build_T_locked(df, clim, gmean)
    df_fut   = M.make_future_only(df)
    fcst_at_T = {c: df_fut[c].to_numpy(float)
                 for c in M.FCST_DELTA_COLS if c in df_fut.columns}
    ex_T, slope1h, slope3h, windpowT = I.extra_T_locked(df)
    fuel_f   = _extra_fuel_lags(df)
    t_all    = pd.concat([t_feat, ex_T, fuel_f], axis=1)

    # Pre-compute long-regime extras
    print("[v3] computing long-regime features (Fourier + Atlas) ...")
    amp24      = _fourier_amp24(df)
    hours_at_T = df["timestamp"].dt.hour.to_numpy(float)
    atlas, gmean_p25, gmean_p75 = _build_ci_atlas(df, train_mask)

    # Elexon: pre-compute grid epoch + hour key once
    elexon_cols = {}
    if elexon_issues is not None:
        ts       = df["timestamp"]
        grid_ep  = (ts.astype("int64") // 10**9).to_numpy()
        hour_key = (ts.dt.floor("h").astype("int64") // 10**9).to_numpy()
        all_rows = np.arange(len(df))
        print("[v3] pre-computing Elexon lead-matched cols ...")
        for h in set(SHORT_H) | set(LONG_GRID):
            elexon_cols[h] = _leadmatched_col(
                grid_ep, hour_key, elexon_issues, h, all_rows)
        cov_h6 = np.isfinite(elexon_cols[12]).mean()
        print(f"  WINDFOR coverage (h=6h): {cov_h6:.1%}")

    _n = len(df)
    _nan_col = np.full(_n, np.nan, dtype=np.float32)

    def build_combined(h):
        base = pd.concat(
            [t_all,
             M.build_target(df_fut, h, clim, gmean, clim_T, fcst_at_T),
             I.extra_target(df_fut, df, h, slope1h, slope3h, windpowT)],
            axis=1).to_numpy(np.float32)
        if elexon_cols:
            # Always append one column; NaN if horizon was not pre-computed.
            # This guarantees consistent feature count across all horizons.
            ec = elexon_cols.get(h, _nan_col)
            base = np.hstack([base, ec.reshape(-1, 1)])

        # Long-regime extras: only for h > 12 (long ensemble, not short experts)
        if h > 12:
            extras = []
            # A: Fourier
            proj = _fourier_proj_at_h(amp24, hours_at_T, h)
            extras.append(proj.reshape(-1, 1))
            extras.append(amp24.reshape(-1, 1))
            # B: T2M × hour interaction at target
            sh = df_fut.shift(-h)
            if "fcst_T2M" in sh.columns:
                t2m = sh["fcst_T2M"].to_numpy(float).astype(np.float32)
                hour_tgt = sh["timestamp"].dt.hour.to_numpy(float)
                sin_h = np.sin(2 * np.pi * hour_tgt / 24).astype(np.float32)
                cos_h = np.cos(2 * np.pi * hour_tgt / 24).astype(np.float32)
                extras.append((t2m * sin_h).reshape(-1, 1))
                extras.append((t2m * cos_h).reshape(-1, 1))
            # C: CI atlas p25/p75
            p25, p75 = _atlas_at_tgt(df_fut, h, atlas, gmean_p25, gmean_p75)
            extras.append(p25.reshape(-1, 1))
            extras.append(p75.reshape(-1, 1))
            base = np.hstack([base] + extras)
        return base

    return build_combined


# ── training loop ──────────────────────────────────────────────────────────
def _fit_v3(df, ci, ci_s, build_combined, train_mask, cutoff, ts,
            long_grid=LONG_GRID_LONG, fit_quantile=True):
    """Per-horizon short experts + medium-range specialists + long ensemble.

    Routing:
      h ≤ 24 (≤12h)  → SHORT_H per-horizon expert
      13 ≤ h ≤ 48 (6-24h) → MED_H per-horizon specialist (overlap OK, MED wins in forecast)
      h > 48          → long ensemble
    """
    all_h = set(SHORT_H) | set(MED_H) | set(long_grid)
    target_ok = {h: (ts.shift(-h) < cutoff).to_numpy() for h in all_h}

    def stack(horizons):
        Xs, ys, ws = [], [], []
        for h in horizons:
            comb = build_combined(h)
            d    = ci_s.shift(-h).to_numpy() - ci
            sel  = (train_mask & target_ok[h] & np.isfinite(d) & np.isfinite(ci)
                    & (np.arange(len(df)) % ORIG_STRIDE == 0))
            if sel.sum() < 100:
                continue
            Xs.append(comb[sel]); ys.append(d[sel].astype(np.float32))
            ws.append(np.full(int(sel.sum()), _u_weight(h), dtype=np.float32))
        return np.vstack(Xs), np.concatenate(ys), np.concatenate(ws)

    short, q10_short, q90_short = {}, {}, {}
    for h in SHORT_H:
        Xh, yh, wh = stack([h])
        short[h] = _boosters(Xh, yh, wh)
        if fit_quantile:
            q10_short[h] = _quantile_booster(Xh, yh, wh, 0.10)
            q90_short[h] = _quantile_booster(Xh, yh, wh, 0.90)

    # Medium-range per-horizon specialists (6h-24h)
    med, q10_med, q90_med = {}, {}, {}
    print("[v3] fitting medium-range specialists (6h-24h) ...")
    for h in MED_H:
        if h in short:
            continue  # already covered by SHORT_H
        Xh, yh, wh = stack([h])
        med[h] = _boosters(Xh, yh, wh)
        if fit_quantile:
            q10_med[h] = _quantile_booster(Xh, yh, wh, 0.10)
            q90_med[h] = _quantile_booster(Xh, yh, wh, 0.90)

    Xl, yl, wl = stack(long_grid)
    long_pt  = _boosters(Xl, yl, wl)
    q10_long = _quantile_booster(Xl, yl, wl, 0.10) if fit_quantile else None
    q90_long = _quantile_booster(Xl, yl, wl, 0.90) if fit_quantile else None

    return short, med, long_pt, q10_short, q10_med, q90_short, q90_med, q10_long, q90_long


# ── inference ──────────────────────────────────────────────────────────────
def _forecast_v3(df, ci, ci_s, build_combined,
                 short, med, long_pt, q10_short, q10_med, q90_short, q90_med,
                 q10_long, q90_long,
                 T0_idx, ts, horizons, cutoff_idx):
    lo  = max(0, T0_idx - BIAS_WIN)
    hol, low = I._is_holiday(ts)
    stable = 1.0 - float(np.clip(hol[T0_idx] + low[T0_idx], 0, 1))
    pts, q10s, q90s = [], [], []
    for h in horizons:
        comb = build_combined(h)
        # Routing: short experts → medium specialists → long ensemble
        if h in short:
            mpt  = short[h]
            mq10 = q10_short.get(h, q10_long)
            mq90 = q90_short.get(h, q90_long)
        elif h in med:
            mpt  = med[h]
            mq10 = q10_med.get(h, q10_long)
            mq90 = q90_med.get(h, q90_long)
        else:
            mpt  = long_pt
            mq10 = q10_long
            mq90 = q90_long

        d_full   = _ens_predict(mpt, comb)
        pred_raw = ci + d_full
        resid    = pred_raw - ci_s.shift(-h).to_numpy()
        seg      = resid[lo:cutoff_idx - h + 1]
        seg      = seg[np.isfinite(seg)]
        bias     = 0.6 * np.median(seg) * stable if seg.size >= 5 else 0.0

        pts.append(pred_raw[T0_idx] - bias)
        if mq10 is not None:
            q10s.append(ci[T0_idx] + mq10.predict(comb)[T0_idx] - bias)
            q90s.append(ci[T0_idx] + mq90.predict(comb)[T0_idx] - bias)
        else:
            q10s.append(np.nan); q90s.append(np.nan)

    return np.array(pts), np.array(q10s), np.array(q90s)


def _smooth(x):
    k = np.convolve(x, np.ones(3) / 3.0, mode="same")
    k[0], k[-1] = x[0], x[-1]
    return 0.75 * x + 0.25 * k


# ── leak check (identical to v2) ──────────────────────────────────────────
def _leak_check(df, T0, build_combined_fn):
    nonfcst = [c for c in df.columns
               if c != "timestamp" and not c.startswith(M.FCST_PREFIX)]
    bc_ref = build_combined_fn(df)
    dfc = df.copy(); ts = df["timestamp"]
    T0_idx = int(np.where(ts == T0)[0][0])
    dfc.loc[np.arange(len(df)) > T0_idx, nonfcst] = np.nan
    bc_cor = build_combined_fn(dfc)
    bad = 0
    for h in [1, 12, 48, 144, 336]:
        a, b = bc_ref(h)[T0_idx], bc_cor(h)[T0_idx]
        both = np.isnan(a) & np.isnan(b)
        if not (both | np.isclose(a, b, equal_nan=False)).all():
            bad += 1
    if bad:
        print(f"[leak-check] ❌ {bad} horizons changed — LEAK!"); raise SystemExit(1)
    print("[leak-check] ✅ origin features unchanged (5 horizons) — leakage-safe.")


# ── MAE helper ────────────────────────────────────────────────────────────
def _mae(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    return float(np.mean(np.abs(a[m] - b[m]))) if m.any() else np.nan


def _coverage(actual, q10, q90):
    m = np.isfinite(actual) & np.isfinite(q10) & np.isfinite(q90)
    if not m.any():
        return np.nan
    return float(np.mean((actual[m] >= q10[m]) & (actual[m] <= q90[m])))


# ── single-origin batch run ────────────────────────────────────────────────
def run_one(T0_str, do_leakcheck=True, elexon_issues=None, fit_quantile=True):
    df = M.load_grid()
    T0 = pd.Timestamp(T0_str, tz="UTC")
    ts = df["timestamp"]
    train_mask = (ts < T0).to_numpy()
    bias_map   = _build_wind_bias_map(df, train_mask)
    df         = _apply_wind_bias(df, bias_map)
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float); ci_s = pd.Series(ci)
    neso = df["intensity_forecast"].to_numpy(float)
    T0_idx = int(np.where(ts == T0)[0][0])
    print(f"\n[v3] T0={T0.date()}  train={train_mask.sum()}  "
          f"wind-bias={len(bias_map)}  catboost={HAVE_CB}  "
          f"elexon={elexon_issues is not None}")

    if do_leakcheck:
        def _bc_fn(d):
            return _make_builders_v3(
                d, (d["timestamp"] < T0).to_numpy(), elexon_issues)
        _leak_check(df, T0, _bc_fn)

    build_comb = _make_builders_v3(df, train_mask, elexon_issues)
    print("[train] short experts + medium specialists + long ensemble (+ quantile) ...")
    short, med, long_pt, q10s, q10m, q90s, q90m, q10l, q90l = _fit_v3(
        df, ci, ci_s, build_comb, train_mask, T0, ts,
        fit_quantile=fit_quantile)
    print("[predict] 336 steps ...")
    pred, q10, q90 = _forecast_v3(
        df, ci, ci_s, build_comb,
        short, med, long_pt, q10s, q10m, q90s, q90m, q10l, q90l,
        T0_idx, ts, H_ALL, T0_idx)
    pred = _smooth(pred)
    q10  = _smooth(q10)
    q90  = _smooth(q90)

    actual   = ci[T0_idx + np.array(H_ALL)]
    neso_f   = neso[T0_idx + np.array(H_ALL)]
    persist  = np.full(len(H_ALL), ci[T0_idx])
    tstamp   = ts.iloc[T0_idx + np.arange(1, len(pred) + 1)].reset_index(drop=True)

    # ── report ──
    print("\n" + "=" * 65)
    print(f"V3-BATCH  |  T0={T0:%Y-%m-%d}  |  336 × 30-min")
    print("=" * 65)
    print(f"{'horizon':>8} | {'V3':>7} | {'persist':>8} | {'NESO':>7}")
    print("-" * 65)
    for hh, lbl in [(12,"6h"),(24,"12h"),(48,"1d"),(96,"2d"),
                    (144,"3d"),(240,"5d"),(336,"7d")]:
        k = min(hh, len(pred))
        print(f"{lbl:>8} | {_mae(pred[:k],actual[:k]):7.2f} | "
              f"{_mae(persist[:k],actual[:k]):8.2f} | "
              f"{_mae(neso_f[:k],actual[:k]):7.2f}")
    print("-" * 65)
    print(f"{'OVERALL':>8} | {_mae(pred,actual):7.2f} | "
          f"{_mae(persist,actual):8.2f} | {_mae(neso_f,actual):7.2f}"
          f"   (avg CI {np.nanmean(actual):.1f})")
    cov = _coverage(actual, q10, q90)
    print(f"  q10/q90 coverage: {cov:.1%}  (target ~80%)")

    # ── save CSV ──
    out = pd.DataFrame({
        "timestamp": pd.to_datetime(tstamp).values,
        "horizon_h": np.arange(1, len(pred) + 1) / 2,
        "pred": pred, "q10": q10, "q90": q90,
        "actual": actual, "neso": neso_f,
    })
    csv = ROOT / "data" / "output" / f"v3-batch_{T0:%Y-%m-%d}.csv"
    csv.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(csv, index=False)
    print(f"[out] -> {csv}")
    return pred, q10, q90, actual, neso_f, tstamp


# ── 4-season walk-forward ──────────────────────────────────────────────────
def run_all_origins(elexon_issues=None):
    results = {}
    for season, T0_str in SEASONS.items():
        print(f"\n{'='*65}\nSEASON: {season.upper()}  ({T0_str})\n{'='*65}")
        pred, q10, q90, actual, neso_f, tstamp = run_one(
            T0_str, do_leakcheck=False,
            elexon_issues=elexon_issues, fit_quantile=True)
        results[season] = dict(
            T0=T0_str, pred=pred, q10=q10, q90=q90,
            actual=actual, neso_f=neso_f, tstamp=tstamp)

    # ── summary table ──
    print("\n" + "=" * 75)
    print("4-SEASON MAE SUMMARY   (v3-batch, leakage-safe)")
    print("=" * 75)
    hdrs = ["6h", "12h", "1d", "2d", "3d", "5d", "7d", "overall"]
    ks   = [12,   24,    48,   96,   144,  240,  336,  336]
    print(f"{'season':>8} | " + " | ".join(f"{h:>7}" for h in hdrs))
    print("-" * 75)
    for season, r in results.items():
        vals = []
        for k in ks:
            kk = min(k, len(r["pred"]))
            vals.append(_mae(r["pred"][:kk], r["actual"][:kk]))
        print(f"{season:>8} | " + " | ".join(f"{v:7.2f}" for v in vals))
    # coverage
    print("-" * 75)
    for season, r in results.items():
        cov = _coverage(r["actual"], r["q10"], r["q90"])
        print(f"  {season} q10/q90 coverage: {cov:.1%}")

    _plot_all(results)
    return results


# ── figure ────────────────────────────────────────────────────────────────
def _plot_all(results):
    if not HAVE_PLT:
        print("[plot] matplotlib unavailable — skipping figure.")
        return
    fig, axes = plt.subplots(2, 2, figsize=(16, 10), sharex=False)
    axes = axes.flatten()
    colors = {"winter": "#2166ac", "spring": "#4dac26",
               "summer": "#d01c8b", "autumn": "#f1a340"}
    for ax, (season, r) in zip(axes, results.items()):
        h_axis = np.arange(1, len(r["pred"]) + 1) / 2   # hours ahead
        col    = colors.get(season, "steelblue")
        ax.fill_between(h_axis, r["q10"], r["q90"],
                        alpha=0.25, color=col, label="q10–q90")
        ax.plot(h_axis, r["pred"],   color=col,    lw=1.8, label="v3 forecast")
        ax.plot(h_axis, r["actual"], color="black", lw=1.2, alpha=0.85,
                label="actual CI")
        ax.plot(h_axis, r["neso_f"], color="darkorange", lw=1.0, ls="--",
                alpha=0.7, label="NESO")
        mae_7d = _mae(r["pred"], r["actual"])
        cov    = _coverage(r["actual"], r["q10"], r["q90"])
        ax.set_title(f"{season.capitalize()} {r['T0']}  "
                     f"MAE={mae_7d:.1f} g/kWh  cov={cov:.0%}",
                     fontsize=10)
        ax.set_xlabel("Hours ahead"); ax.set_ylabel("CI (g CO₂/kWh)")
        ax.legend(fontsize=7, loc="upper right")
        ax.set_xlim(0, 168)
        ax.grid(alpha=0.3)
    fig.suptitle("UK Carbon Intensity — 7-Day Forecast (v3, leakage-safe)",
                 fontsize=13, y=1.01)
    fig.tight_layout()
    out_fig = ROOT / "figures" / "forecast_7day_v3_4seasons.png"
    out_fig.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_fig, dpi=150, bbox_inches="tight")
    print(f"[fig] -> {out_fig}")
    plt.close(fig)


# ── main ──────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--t0", default="2024-12-24")
    ap.add_argument("--all-origins", action="store_true")
    ap.add_argument("--no-leakcheck", action="store_true")
    ap.add_argument("--no-quantile", action="store_true")
    args = ap.parse_args()

    elexon = _load_elexon_windfor()
    if elexon is None:
        print("[v3] Elexon WINDFOR not found — running without it.")

    if args.all_origins:
        run_all_origins(elexon_issues=elexon)
    else:
        run_one(args.t0,
                do_leakcheck=not args.no_leakcheck,
                elexon_issues=elexon,
                fit_quantile=not args.no_quantile)


if __name__ == "__main__":
    main()
