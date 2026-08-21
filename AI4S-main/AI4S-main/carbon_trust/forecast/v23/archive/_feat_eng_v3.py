#!/usr/bin/env python3
"""Feature-engineering experiment on top of forecast_7day_v3.

Tests three additive feature groups (all strictly leakage-safe):
  A  Fourier amplitude + projection
       ci_fourier_amp24 : amplitude of 24h CI oscillation (last 7d actual CI,
                          computed from before T — T-locked backward feature)
       ci_fourier_proj  : per-horizon projection  amp24 * cos(phase at T+h)
                          uses only current-hour + horizon (deterministic calendar)
  B  Temperature × hour interaction at target
       T2M_x_hour_sin/cos : fcst_T2M_tgt * hour_sin/cos at T+h
                            captures "cold evening → high demand → high CI"
  C  CI atlas p25 / p75 at target
       atlas_p25_tgt / atlas_p75_tgt : (season, hour) percentiles from
                                        TRAINING data only, looked up at T+h

Run:
    .venv/bin/python forecast/v23/_feat_eng_v3.py [--group A|B|C|ABC] [--t0 YYYY-MM-DD]

Defaults to all groups + 4-season eval.
"""
import argparse
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# ── import v3 machinery ────────────────────────────────────────────────────
_spec_v3 = importlib.util.spec_from_file_location(
    "f7v3", Path(__file__).resolve().parent / "forecast_7day_v3.py")
V3 = importlib.util.module_from_spec(_spec_v3)
_spec_v3.loader.exec_module(V3)

M = V3.M   # clean_forecast_st (base module)

SEASON_OF_MONTH = M.SEASON_OF_MONTH   # {1:0, 2:0, 3:1, 4:1, ...}

# ── Group-A: Fourier amplitude + per-horizon projection ───────────────────

def _fourier_amp24(df):
    """T-locked: amplitude of 24h CI oscillation, estimated from last 7d.

    Uses np.fft on a 336-step (7-day) window ending at row i.
    Period of interest: 48 steps = 24h → freq index 336/48 = 7.
    Returns float32 array, shape (n,).  NaN where insufficient history.
    """
    ci = df["ci_actual"].astype(float).to_numpy()
    n = len(ci)
    WIN = 336
    FREQ_IDX = 7   # WIN / 48 = 336 / 48 = 7
    amp = np.full(n, np.nan, dtype=np.float32)
    for i in range(WIN, n):
        seg = ci[i - WIN: i]
        if np.isfinite(seg).mean() < 0.85:
            continue
        seg = seg.copy()
        nan_mask = ~np.isfinite(seg)
        seg[nan_mask] = np.nanmean(seg)      # impute gaps with local mean
        seg_c = seg - seg.mean()
        X = np.fft.rfft(seg_c)
        amp[i] = float(2 * abs(X[FREQ_IDX]) / WIN)
    return amp


def _fourier_proj_at_h(amp24, hours_at_T, h_steps):
    """Projection of CI amplitude at T+h from recent 24h Fourier component.

    amp24       : float32 (n,)  — amplitude at each row
    hours_at_T  : float (n,)   — hour of day at origin T (0–23)
    h_steps     : int           — horizon in 30-min steps
    Returns float32 (n,).
    """
    phase_T   = 2 * np.pi * hours_at_T / 24.0
    delta_phi = 2 * np.pi * (h_steps / 2.0) / 24.0   # h_steps/2 = hours ahead
    return (amp24 * np.cos(phase_T + delta_phi)).astype(np.float32)


# ── Group-C: CI atlas p25 / p75 (training only) ───────────────────────────

def _build_ci_atlas(df, train_mask):
    """Build (season, hour) → (p25, p75) from training CI only (no leak)."""
    ci      = df["ci_actual"].to_numpy(float)
    months  = df["timestamp"].dt.month.to_numpy()
    hours   = df["timestamp"].dt.hour.to_numpy()
    seasons = np.array([SEASON_OF_MONTH.get(int(m), 0) for m in months])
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
    seasons = np.array([SEASON_OF_MONTH.get(int(m), 0) if np.isfinite(m) else -1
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


# ── Augmented feature builder ─────────────────────────────────────────────

def _make_builders_v3_plus(df, train_mask, elexon_issues=None,
                            groups="ABC"):
    """Extend V3's build_combined with optional feature groups A/B/C."""
    # ── base v3 builder ──
    base_builder = V3._make_builders_v3(df, train_mask, elexon_issues)

    # ── pre-compute extras ──
    amp24       = None
    hours_at_T  = None
    atlas       = None
    gmean_p25   = None
    gmean_p75   = None

    if "A" in groups:
        print("[feat] computing Fourier amp24 ...")
        amp24      = _fourier_amp24(df)
        hours_at_T = df["timestamp"].dt.hour.to_numpy(float)

    if "C" in groups:
        print("[feat] building CI atlas (p25/p75, training-only) ...")
        atlas, gmean_p25, gmean_p75 = _build_ci_atlas(df, train_mask)

    # df_fut: future-only frame (fcst_* + timestamp) — for B and C
    df_fut = M.make_future_only(df)

    # B pre-compute: fcst_T2M shifted at each horizon (expensive to repeat)
    # We'll do it inside the closure since horizons vary.

    def build_combined_plus(h):
        base = base_builder(h)          # (n, f_base)

        # Gate: only add new features for the long ensemble (h > 12).
        # SHORT_H = [1..12] are trained independently with base features only.
        # LONG_GRID = [2,4,...,12, 14,16,...,48, 52,...,336] is stacked into
        # one model — must have uniform feature count, so all h > 12 get extras.
        if h <= 12:
            return base

        extras = []

        if "A" in groups:
            proj = _fourier_proj_at_h(amp24, hours_at_T, h)
            extras.append(proj.reshape(-1, 1))
            extras.append(amp24.reshape(-1, 1))

        if "B" in groups:
            sh = df_fut.shift(-h)
            if "fcst_T2M" in sh.columns:
                t2m = sh["fcst_T2M"].to_numpy(float).astype(np.float32)
                hour_tgt = sh["timestamp"].dt.hour.to_numpy(float)
                sin_h = np.sin(2 * np.pi * hour_tgt / 24).astype(np.float32)
                cos_h = np.cos(2 * np.pi * hour_tgt / 24).astype(np.float32)
                extras.append((t2m * sin_h).reshape(-1, 1))
                extras.append((t2m * cos_h).reshape(-1, 1))

        if "C" in groups:
            p25, p75 = _atlas_at_tgt(df_fut, h, atlas, gmean_p25, gmean_p75)
            extras.append(p25.reshape(-1, 1))
            extras.append(p75.reshape(-1, 1))

        if not extras:
            return base
        return np.hstack([base] + extras)

    return build_combined_plus


# ── evaluation ────────────────────────────────────────────────────────────

def run_one_plus(T0_str, groups="ABC", do_leakcheck=True,
                 elexon_issues=None, fit_quantile=False):
    df  = M.load_grid()
    T0  = pd.Timestamp(T0_str, tz="UTC")
    ts  = df["timestamp"]
    train_mask = (ts < T0).to_numpy()
    bias_map   = V3._build_wind_bias_map(df, train_mask)
    df         = V3._apply_wind_bias(df, bias_map)
    ts  = df["timestamp"]
    ci  = df["ci_actual"].to_numpy(float)
    ci_s = pd.Series(ci)
    neso = df["intensity_forecast"].to_numpy(float)
    T0_idx = int(np.where(ts == T0)[0][0])

    print(f"\n[v3+{groups}] T0={T0.date()}  train={train_mask.sum()}")

    build_comb = _make_builders_v3_plus(df, train_mask, elexon_issues,
                                        groups=groups)

    if do_leakcheck:
        def _bc_fn(d):
            _train_mask = (d["timestamp"] < T0).to_numpy()
            return _make_builders_v3_plus(d, _train_mask, elexon_issues,
                                          groups=groups)
        V3._leak_check(df, T0, _bc_fn)

    print("[train] fitting short + long ensemble ...")
    # LONG_GRID includes h ∈ {2,4,...,12} that overlap with SHORT_H.
    # Exclude them so the long ensemble has uniform feature count (all h > 12
    # get extra features, all h ≤ 12 are handled by short experts only).
    long_grid_gated = [h for h in V3.LONG_GRID if h > 12]
    short, long_pt, q10s, q90s, q10l, q90l = V3._fit_v3(
        df, ci, ci_s, build_comb, train_mask, T0, ts,
        long_grid=long_grid_gated, fit_quantile=fit_quantile)

    print("[predict] 336 steps ...")
    pred, q10, q90 = V3._forecast_v3(
        df, ci, ci_s, build_comb,
        short, long_pt, q10s, q90s, q10l, q90l,
        T0_idx, ts, V3.H_ALL, T0_idx)
    pred = V3._smooth(pred)

    actual   = ci[T0_idx + np.array(V3.H_ALL)]
    neso_f   = neso[T0_idx + np.array(V3.H_ALL)]
    return pred, actual, neso_f


def run_comparison(groups="ABC"):
    """4-season comparison: v3 baseline vs v3+groups."""
    ks = [(12, "6h"), (24, "12h"), (48, "1d"), (96, "2d"),
          (144, "3d"), (240, "5d"), (336, "7d")]

    # Load v3 baseline from existing CSVs
    baseline = {}
    for season, T0_str in V3.SEASONS.items():
        p = ROOT / "data" / "output" / f"v3-batch_{T0_str}.csv"
        if p.exists():
            df = pd.read_csv(p)
            baseline[season] = df["pred"].values, df["actual"].values
        else:
            baseline[season] = None

    results_plus = {}
    for season, T0_str in V3.SEASONS.items():
        print(f"\n{'='*60}\nSEASON: {season.upper()}  ({T0_str})\n{'='*60}")
        pred, actual, neso_f = run_one_plus(
            T0_str, groups=groups, do_leakcheck=(season == "winter"))
        results_plus[season] = (pred, actual, neso_f)

    # ── summary table ──
    print("\n" + "=" * 80)
    print(f"COMPARISON: v3-baseline  vs  v3+{groups}  (4 seasons)")
    print("=" * 80)
    hdr = "season   | " + " | ".join("%7s" % h for _, h in ks)
    print(hdr + "  (BASELINE)")
    print(hdr + "  (v3+" + groups + ")")
    print(hdr + "  (delta)")
    print("-" * 80)
    deltas_all = []
    for season in V3.SEASONS:
        pred_new, actual, _ = results_plus[season]
        row_base, row_new, row_delta = [], [], []
        for k, _ in ks:
            kk = min(k, len(pred_new))
            mae_new = V3._mae(pred_new[:kk], actual[:kk])
            row_new.append(mae_new)
            if baseline[season] is not None:
                pred_b, act_b = baseline[season]
                mae_b = V3._mae(pred_b[:kk], act_b[:kk])
                row_base.append(mae_b)
                row_delta.append(mae_new - mae_b)
            else:
                row_base.append(float("nan"))
                row_delta.append(float("nan"))
        deltas_all.append(row_delta)
        print("%8s | %s  (base)" % (season, " | ".join("%7.2f" % v for v in row_base)))
        print("%8s | %s  (new )" % (season, " | ".join("%7.2f" % v for v in row_new)))
        dstr = " | ".join(("%+7.2f" % v) if not np.isnan(v) else "    nan" for v in row_delta)
        print("%8s | %s  (Δ)" % (" ", dstr))
        print("-" * 80)

    # macro-average delta
    avg_delta = np.nanmean(deltas_all, axis=0)
    print("avg Δ    | " + " | ".join("%+7.2f" % v for v in avg_delta))
    overall = float(np.nanmean(avg_delta))
    print(f"\nOverall avg Δ across all horizons & seasons: {overall:+.3f} g/kWh")
    sign = "↓ better" if overall < 0 else "↑ worse"
    print(f"  → {sign}")


# ── main ──────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default="ABC",
                    help="Feature groups to test, e.g. A, B, C, AB, ABC (default: ABC)")
    ap.add_argument("--t0", default=None,
                    help="Single T0 date (skip 4-season eval)")
    args = ap.parse_args()
    groups = args.group.upper()

    if args.t0:
        pred, actual, neso_f = run_one_plus(
            args.t0, groups=groups, do_leakcheck=True)
        ks = [(12,"6h"),(24,"12h"),(48,"1d"),(96,"2d"),(144,"3d"),(240,"5d"),(336,"7d")]
        print("\n%-8s | %-7s | %-7s | %-7s | %-7s" % ("horizon","v3-base","v3+"+groups,"NESO","persist"))
        for k, lbl in ks:
            kk = min(k, len(pred))
            persist = np.full(kk, actual[0] if len(actual) else np.nan)
            base_csv = ROOT / "data" / "output" / f"v3-batch_{args.t0}.csv"
        mae_base = float("nan")
        if base_csv.exists():
            bdf = pd.read_csv(base_csv)
            mae_base = V3._mae(bdf["pred"].values[:kk], bdf["actual"].values[:kk])
        print("%-8s | %7.2f | %7.2f | %7.2f | %7.2f" % (
                lbl,
                mae_base,
                V3._mae(pred[:kk], actual[:kk]),
                V3._mae(neso_f[:kk], actual[:kk]),
                V3._mae(persist, actual[:kk]),
            ))
    else:
        run_comparison(groups=groups)


if __name__ == "__main__":
    main()
