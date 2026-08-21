#!/usr/bin/env python3
"""Multi-origin CatBoost ablation for the leakage-safe 7-day forecaster.

A single Christmas/midsummer origin is too noisy to judge whether adding CatBoost
to the LGB+XGB ensemble actually helps (winter showed -0.80, summer showed +0.65 —
opposite signs). This driver averages the 7-day MAE over several origins per season,
with and without CatBoost, to get a robust net-gain estimate and a sign-consistency
check.

It reuses forecast_7day_v2.run_batch and toggles its module-level HAVE_CB flag
(the ensemble reads it at train time). Leakage is unchanged — run_batch's built-in
placebo leak-check is exercised once on the first origin; the rest skip it for speed
(disabling CatBoost only removes a booster, it cannot introduce leakage).

Run:  .venv/bin/python forecast/v23/_cb_ablation.py
"""
import importlib.util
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

# Origins chosen so each origin + 7 days stays inside the 2024 data range,
# spread across each season to dilute single-week noise.
SEASONS = {
    "winter": ["2024-12-01", "2024-12-08", "2024-12-15", "2024-12-22"],
    "summer": ["2024-06-03", "2024-06-10", "2024-06-17", "2024-06-24"],
}


def mae_7d(pred, actual):
    """Full 336-step (7-day) MAE."""
    m = np.isfinite(pred) & np.isfinite(actual)
    return float(np.mean(np.abs(pred[m] - actual[m]))) if m.any() else np.nan


def run_one(origin, cb_on, do_leakcheck):
    V2.HAVE_CB = cb_on
    pred, actual, _neso = V2.run_batch(origin, do_leakcheck=do_leakcheck)
    return mae_7d(pred, actual)


def main():
    rows = []
    first = True
    for season, origins in SEASONS.items():
        for origin in origins:
            nocb = run_one(origin, cb_on=False, do_leakcheck=first)
            first = False
            cb = run_one(origin, cb_on=True, do_leakcheck=False)
            rows.append(dict(season=season, origin=origin,
                             nocb=nocb, cb=cb, delta=cb - nocb))
            print(f"  >> {season} {origin}: LGB+XGB={nocb:.2f}  +CB={cb:.2f}  "
                  f"delta={cb - nocb:+.2f}")

    df = pd.DataFrame(rows)
    print("\n" + "=" * 64)
    print("MULTI-ORIGIN CATBOOST ABLATION — 7-day MAE (leakage-safe)")
    print("=" * 64)
    print(f"{'season':>7} | {'origin':>10} | {'LGB+XGB':>8} | {'+CB':>7} | {'delta':>7}")
    print("-" * 64)
    for _, r in df.iterrows():
        print(f"{r['season']:>7} | {r['origin']:>10} | {r['nocb']:8.2f} | "
              f"{r['cb']:7.2f} | {r['delta']:+7.2f}")
    print("-" * 64)
    for season in SEASONS:
        sub = df[df["season"] == season]
        n_better = int((sub["delta"] < 0).sum())
        print(f"{season:>7} | {'MEAN':>10} | {sub['nocb'].mean():8.2f} | "
              f"{sub['cb'].mean():7.2f} | {sub['delta'].mean():+7.2f}   "
              f"(CB better in {n_better}/{len(sub)} origins)")
    n_better = int((df["delta"] < 0).sum())
    print("-" * 64)
    print(f"{'ALL':>7} | {'MEAN':>10} | {df['nocb'].mean():8.2f} | "
          f"{df['cb'].mean():7.2f} | {df['delta'].mean():+7.2f}   "
          f"(CB better in {n_better}/{len(df)} origins)")
    print("=" * 64)
    verdict = ("ROBUST IMPROVEMENT" if df["delta"].mean() < -0.3 and n_better >= len(df) * 0.7
               else "WITHIN NOISE / NOT ROBUST")
    print(f"VERDICT: CatBoost net gain = {df['delta'].mean():+.2f} g/kWh  ->  {verdict}")

    out = ROOT / "data" / "output" / "cb_ablation_multiorigin.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    print(f"[out] -> {out}")


if __name__ == "__main__":
    main()
