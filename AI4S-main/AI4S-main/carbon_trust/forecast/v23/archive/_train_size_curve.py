#!/usr/bin/env python3
"""Training-size learning curve for the leakage-safe 7-day forecaster.

Question: would training on MORE history (e.g. 5 years) improve the 7-day forecast?
The dataset only covers 2022-2024 (3 yr) and the fcst_* forecast features start in
2022, so 5 years cannot be tested directly without fetching 2020-2021 data (which
also straddles COVID grid anomalies and lacks lead-matched forecast weather).

Instead, measure the MARGINAL value of training data WITHIN the clean 3-year window:
train on the most-recent 1 / 2 / 3 years before each origin and compare 7-day MAE.
If the curve has flattened by 3 years, extrapolating to 5 years promises little —
and we avoid contaminating the model with anomalous COVID-era data. If it is still
descending, fetching 2020-2021 is worth it.

Uses forecast_7day_v2 internals with HAVE_CB=False (LGB+XGB) for speed and to keep
this decoupled from the (separately-evaluated) CatBoost question. Leakage discipline
is unchanged: only the train-window START moves; the future-only builders, the
train-only wind-bias map, and the <=cutoff recent-bias are all inherited verbatim.

Run:  PYTHONUNBUFFERED=1 .venv/bin/python forecast/v23/_train_size_curve.py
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
V2.HAVE_CB = False  # two-way LGB+XGB: fast + decoupled from CatBoost ablation

TRAIN_YEARS = [1.0, 2.0, 3.0]
ORIGINS = ["2024-12-08", "2024-12-22", "2024-06-10", "2024-06-24"]


def run(df0, origin, years):
    ts0 = df0["timestamp"]
    T0 = pd.Timestamp(origin, tz="UTC")
    start = T0 - pd.Timedelta(days=int(round(years * 365)))
    train_mask = ((ts0 >= start) & (ts0 < T0)).to_numpy()
    bias_map = V2.build_wind_bias_map(df0, train_mask)
    df = V2.apply_wind_bias_correction(df0.copy(), bias_map)
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float); ci_s = pd.Series(ci)
    T0_idx = int(np.where(ts == T0)[0][0])
    build_combined = V2._make_builders(df, train_mask)
    short, long = V2._fit_models(df, ci, ci_s, build_combined, train_mask, T0, ts)
    pred = V2._smooth(V2._forecast_from(
        df, ci, ci_s, build_combined, short, long, T0_idx, ts, V2.H_ALL, T0_idx))
    actual = ci[T0_idx + np.array(V2.H_ALL)]
    return V2.mae(pred, actual), int(train_mask.sum())


def main():
    df0 = V2.M.load_grid()
    rows = []
    for origin in ORIGINS:
        for years in TRAIN_YEARS:
            m, n = run(df0, origin, years)
            rows.append(dict(origin=origin, years=years, mae7d=m, train_rows=n))
            print(f"  >> {origin}  {years:.0f}yr  (train_rows={n:6d})  7d MAE={m:.2f}",
                  flush=True)

    df = pd.DataFrame(rows)
    print("\n" + "=" * 60)
    print("TRAINING-SIZE LEARNING CURVE — 7-day MAE (leakage-safe, LGB+XGB)")
    print("=" * 60)
    piv = df.pivot(index="origin", columns="years", values="mae7d")
    hdr = "  ".join(f"{y:.0f}yr" for y in TRAIN_YEARS)
    print(f"{'origin':>12} | {hdr}")
    print("-" * 60)
    for origin in ORIGINS:
        cells = "  ".join(f"{piv.loc[origin, y]:5.2f}" for y in TRAIN_YEARS)
        print(f"{origin:>12} | {cells}")
    print("-" * 60)
    means = {y: df[df["years"] == y]["mae7d"].mean() for y in TRAIN_YEARS}
    cells = "  ".join(f"{means[y]:5.2f}" for y in TRAIN_YEARS)
    print(f"{'MEAN':>12} | {cells}")
    print("=" * 60)
    d_1_2 = means[2.0] - means[1.0]
    d_2_3 = means[3.0] - means[2.0]
    print(f"marginal: 1->2yr = {d_1_2:+.2f} g/kWh   2->3yr = {d_2_3:+.2f} g/kWh")
    saturated = abs(d_2_3) < 0.3
    if saturated:
        print("VERDICT: curve has FLATTENED by 3 yr (|2->3yr| < 0.3) -> "
              "5 yr unlikely to help; not worth fetching COVID-era 2020-2021.")
    else:
        print("VERDICT: curve STILL DESCENDING at 3 yr -> fetching 2020-2021 "
              "(5 yr) may help; worth the effort despite COVID/forecast-archive caveats.")

    out = ROOT / "data" / "output" / "train_size_curve.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    print(f"[out] -> {out}")


if __name__ == "__main__":
    main()
