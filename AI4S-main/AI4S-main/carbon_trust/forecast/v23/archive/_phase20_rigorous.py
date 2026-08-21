#!/usr/bin/env python3
"""Phase 20 RIGOROUS: is the same-hour anchor's 12-24h gain real or training noise?

The single-origin A/B (_phase20_ab.py) found the anchor's effect (~1-2 g/kWh) was the
SAME magnitude as boosting training noise: adding/removing the (NaN-padded) anchor
columns perturbs colsample_bytree=0.8 column subsampling -> different models -> the
SAME 18-24h segment moved 32.4 vs 34.8 between two ON variants. To separate signal
from noise:

  - PAIRED design: for each (origin, seed) train OFF and ON under the SAME seed and
    colsample_bytree=1.0 (NO column subsampling). With every column always used, the
    ON-OFF diff isolates the 2 anchor columns' contribution, free of column-sample
    randomness. Row subsampling (subsample=0.8) is the only randomness left, and the
    fixed seed pairs it across OFF/ON.
  - MULTIPLE seeds average the residual row-subsample randomness.
  - 6 CROSS-SEASON origins test generalization (winter benefited, summer was hurt).

Focuses on the gated region only (train horizons 13-24h, eval 12-24h pointwise steps
25-48) for speed; the anchor is leak-safe (proven in _phase20_ab.py's placebo check),
so this run skips the leak-check and measures signal significance only.

A robust improvement requires: global paired-diff mean << 0, 95% CI excluding 0, AND
consistent sign across the 6 origins. Otherwise the anchor is within noise.

Run:  PYTHONUNBUFFERED=1 .venv/bin/python forecast/v23/_phase20_rigorous.py
"""
import importlib.util
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location(
    "f7v2", Path(__file__).resolve().parent / "forecast_7day_v2.py")
V2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V2)

ORIGINS = ["2023-06-20", "2023-09-15", "2023-12-15",
           "2024-03-15", "2024-06-10", "2024-09-15"]
SEEDS = [0, 1, 2]
TRAIN_GRID = list(range(26, 49, 2))   # 13h..24h half-hour steps (even; odd eval steps
                                      # fall through to the long ensemble, as in production)
EVAL = list(range(25, 49))            # 12-24h pointwise eval steps
COLSAMPLE = 1.0                       # no column subsampling -> clean paired diff


def _stack(df, ci, ci_s, bc, train_mask, T0, ts):
    n = len(df)
    Xs, ys, ws = [], [], []
    for h in TRAIN_GRID:
        comb = bc(h)
        d = ci_s.shift(-h).to_numpy() - ci
        sel = train_mask & (ts.shift(-h) < T0).to_numpy() & np.isfinite(d) & np.isfinite(ci)
        sel = sel & (np.arange(n) % V2.ORIGIN_STRIDE == 0)
        if sel.sum() < 100:
            continue
        Xs.append(comb[sel])
        ys.append(d[sel].astype(np.float32))
        ws.append(np.full(int(sel.sum()), 0, np.float32) + V2.u_shaped_weight(h))
    return np.vstack(Xs), np.concatenate(ys), np.concatenate(ws)


def _run(df0, T0s, seed, use_anchor):
    os.environ["V2_SAMEHH"] = "1" if use_anchor else "0"
    T0 = pd.Timestamp(T0s, tz="UTC")
    train_mask = (df0["timestamp"] < T0).to_numpy()
    df = V2.apply_wind_bias_correction(df0.copy(), V2.build_wind_bias_map(df0, train_mask))
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float)
    ci_s = pd.Series(ci)
    T0_idx = int(np.where(ts == T0)[0][0])
    bc = V2._make_builders(df, train_mask)
    X, y, w = _stack(df, ci, ci_s, bc, train_mask, T0, ts)
    models = V2._boosters(X, y, w, seed=seed, colsample=COLSAMPLE)
    pred = np.array([ci[T0_idx] + V2._ens_predict(models, bc(h))[T0_idx] for h in EVAL])
    actual = ci[T0_idx + np.array(EVAL)]
    return V2.mae(pred, actual)


def main():
    df0 = V2.M.load_grid()
    rows = []
    for origin in ORIGINS:
        for seed in SEEDS:
            off = _run(df0, origin, seed, False)
            on = _run(df0, origin, seed, True)
            rows.append(dict(origin=origin, seed=seed, off=off, on=on, diff=on - off))
            print(f"  {origin} seed{seed}: OFF={off:6.2f}  ON={on:6.2f}  "
                  f"diff={on - off:+6.2f}", flush=True)
    df = pd.DataFrame(rows)

    print("\n" + "=" * 68)
    print("PHASE-20 RIGOROUS — 12-24h MAE, paired OFF/ON (colsample=1.0, multi-seed)")
    print("=" * 68)
    for origin in ORIGINS:
        sub = df[df.origin == origin]
        nb = int((sub["diff"] < 0).sum())
        print(f"{origin:>12}: diff mean={sub['diff'].mean():+6.2f}  "
              f"(ON better {nb}/{len(sub)})   OFF={sub['off'].mean():6.2f}  "
              f"ON={sub['on'].mean():6.2f}")
    print("-" * 68)
    d = df["diff"].to_numpy()
    nb = int((d < 0).sum())
    mean, std = float(d.mean()), float(d.std())
    se = std / np.sqrt(len(d))
    sig = abs(mean) > 2 * se
    n_origin_neg = sum(df[df.origin == o]["diff"].mean() < 0 for o in ORIGINS)
    print(f"GLOBAL paired diff (ON-OFF): mean={mean:+.2f}  std={std:.2f}  "
          f"SE={se:.2f}  n={len(d)}  ON better {nb}/{len(d)}  "
          f"origins-improved {n_origin_neg}/{len(ORIGINS)}")
    if mean < -0.5 and sig and n_origin_neg >= 5:
        verdict = "ROBUST IMPROVEMENT -> adopt"
    elif mean > 0.5 and sig:
        verdict = "ROBUST REGRESSION -> reject"
    else:
        verdict = "WITHIN NOISE / NOT ROBUST -> reject"
    print(f"VERDICT: {verdict}   (mean {mean:+.2f} +/- {2 * se:.2f}, 95% CI)")

    out = ROOT / "data" / "output" / "phase20_rigorous.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    print(f"[out] -> {out}")


if __name__ == "__main__":
    main()
