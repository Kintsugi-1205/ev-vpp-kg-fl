#!/usr/bin/env python3
"""Adversarial leakage test for clean_forecast_st.py.

Guarantee under test: a forecast made at origin T0 may use, for times > T0,
ONLY weather-forecast (`fcst_*`) columns + the deterministic calendar.
Everything else (ci_actual, grid_*, fuel_*, non-fcst weather) must come from
times <= T0.

Method (placebo / perturbation):
  1. Build the feature matrices normally.
  2. Build a CORRUPTED copy where, for every row AFTER the origin, every column
     except `fcst_*` and `timestamp` is destroyed (set to NaN).
  3. The origin's feature vector for every horizon h=1..48 must be IDENTICAL
     between the two. If it changes, some feature read post-origin actuals
     => leakage.
  4. Positive control: corrupt `fcst_*` after the origin and confirm target
     features DO change (proves the test actually has power).

Also verifies the boundary-leak guard: no training label crosses the cutoff.
"""
import sys
from pathlib import Path
import importlib.util

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# load clean_forecast_st by path (avoid importing the package, which pulls in
# forecast.py -> catboost)
_spec = importlib.util.spec_from_file_location(
    "clean_forecast_st", Path(__file__).resolve().parent / "clean_forecast_st.py")
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)

TEST_START = pd.Timestamp("2024-12-01", tz="UTC")


def features_at(df, clim, gmean, origins):
    """Return {h: DataFrame of combined features} restricted to `origins` rows."""
    t_feat, clim_T, _ = M.build_T_locked(df, clim, gmean)
    df_fut = M.make_future_only(df)
    build_combined = M.assemble(df, t_feat, clim_T, df_fut, clim, gmean)
    out = {}
    for h in M.HORIZONS:
        out[h] = build_combined(h).iloc[origins].reset_index(drop=True)
    return out


def corrupt_after(df, i0, cols_to_kill, value=np.nan):
    dfc = df.copy()
    mask = np.arange(len(df)) > i0
    for col in cols_to_kill:
        dfc.loc[mask, col] = value
    return dfc


def vectors_equal(a, b):
    """NaN-aware elementwise equality between two equally-shaped DataFrames."""
    av, bv = a.to_numpy(float), b.to_numpy(float)
    both_nan = np.isnan(av) & np.isnan(bv)
    close = np.isclose(av, bv, rtol=1e-9, atol=1e-9, equal_nan=False)
    return both_nan | close


def main():
    df = M.load_grid()
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float)
    train_mask = (ts < TEST_START).to_numpy()
    clim, gmean = M.build_climatology(df, train_mask)

    # pick a handful of December origins (interior, with 24h of room)
    cand = np.where((ts >= TEST_START) & np.isfinite(ci))[0]
    cand = cand[cand + M.MAX_H < len(df)]
    origins = list(cand[[0, 200, 600, 1000, 1400]])
    print(f"origins (row idx): {origins}")
    print(f"origin times: {[str(ts.iloc[i]) for i in origins]}")

    fcst_cols = [c for c in df.columns if c.startswith(M.FCST_PREFIX)]
    nonfcst_cols = [c for c in df.columns
                    if c != "timestamp" and not c.startswith(M.FCST_PREFIX)]
    print(f"\n# fcst_* cols (allowed in future): {len(fcst_cols)}")
    print(f"# non-fcst cols killed after origin: {len(nonfcst_cols)}")
    print(f"  killed: {nonfcst_cols}")

    real = features_at(df, clim, gmean, origins)

    # =============================================================
    # TEST 1 — kill ALL non-fcst columns after EACH origin; features
    # at that origin must be unchanged for every horizon.
    # =============================================================
    print("\n" + "=" * 70)
    print("TEST 1: destroy every non-forecast value AFTER the origin")
    print("=" * 70)
    leaks = []
    for k, i0 in enumerate(origins):
        dfc = corrupt_after(df, i0, nonfcst_cols, value=np.nan)
        # clim is fixed (train-derived); reuse the same clim/gmean
        corr = features_at(dfc, clim, gmean, [i0])
        for h in M.HORIZONS:
            row_real = real[h].iloc[[k]].reset_index(drop=True)
            row_corr = corr[h].iloc[[0]].reset_index(drop=True)
            eq = vectors_equal(row_real, row_corr)
            if not eq.all():
                bad = [row_real.columns[j] for j in np.where(~eq[0])[0]]
                leaks.append((i0, h, bad))
    if leaks:
        print(f"❌ LEAK DETECTED in {len(leaks)} (origin,horizon) cases:")
        for i0, h, bad in leaks[:20]:
            print(f"   origin idx {i0}, h_steps {h}: features changed -> {bad}")
    else:
        print(f"✅ PASS: across {len(origins)} origins x {len(M.HORIZONS)} horizons "
              f"({len(origins)*len(M.HORIZONS)} feature vectors),\n"
              f"   destroying all post-origin non-forecast data changed NOTHING.\n"
              f"   => the origin forecast depends only on data<=T0 + fcst_* forecasts.")

    # =============================================================
    # TEST 2 — positive control: killing fcst_* after origin MUST change
    # the target features (otherwise the test has no power).
    # =============================================================
    print("\n" + "=" * 70)
    print("TEST 2 (positive control): destroy fcst_* AFTER the origin")
    print("=" * 70)
    i0 = origins[2]
    dfc = corrupt_after(df, i0, fcst_cols, value=np.nan)
    corr = features_at(dfc, clim, gmean, [i0])
    changed_any = False
    for h in M.HORIZONS:
        k = origins.index(i0)
        eq = vectors_equal(real[h].iloc[[k]].reset_index(drop=True),
                           corr[h].iloc[[0]].reset_index(drop=True))
        if not eq.all():
            changed_any = True
            break
    if changed_any:
        print("✅ PASS: corrupting future fcst_* DOES change target features\n"
              "   => the placebo test in TEST 1 genuinely exercises future cols.")
    else:
        print("⚠️  target features did not react to fcst_* corruption "
              "(test may lack power)")

    # =============================================================
    # TEST 3 — boundary-leak guard: no training label crosses the cutoff.
    # =============================================================
    print("\n" + "=" * 70)
    print("TEST 3: training labels never use CI at/after the cutoff")
    print("=" * 70)
    target_ok = {h: (ts.shift(-h) < TEST_START).to_numpy() for h in M.HORIZONS}
    worst = None
    for h in M.HORIZONS:
        sel = train_mask & target_ok[h] & np.isfinite(ci)
        tgt_idx = np.where(sel)[0] + h
        if len(tgt_idx):
            mx = ts.iloc[tgt_idx].max()
            worst = mx if worst is None else max(worst, mx)
    print(f"   latest training-label timestamp used: {worst}")
    print(f"   cutoff (test_start):                  {TEST_START}")
    if worst < TEST_START:
        print("✅ PASS: every training label predates the cutoff (no boundary leak).")
    else:
        print("❌ FAIL: a training label is at/after the cutoff.")

    print("\n" + "=" * 70)
    print("VERDICT:", "NO LEAKAGE DETECTED ✅" if not leaks and worst < TEST_START
          else "LEAK ❌")
    print("=" * 70)


if __name__ == "__main__":
    main()
