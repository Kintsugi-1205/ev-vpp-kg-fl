#!/usr/bin/env python3
"""Leakage-safe, all-season walk-forward validation for the 7-day forecaster.

The only existing all-season walk-forward (walkforward.py) is LEAKY: its
online_seasonal_calibration corrects predictions using the future actual CI inside
the test window. This rebuilds the SAME 7 expanding-window seasons but drives them
through forecast_7day_v2's placebo-verified, leakage-safe pipeline instead — so the
cross-season numbers are trustworthy.

Per window:
  - train = rows with timestamp < test_start (expanding from 2022-01-01);
  - _fit_models cutoff = test_start, so every training label's target time is also
    < test_start (no boundary leak);
  - several origins are taken inside the test month (each with >=7 days of future
    left in the data); each forecasts all 336 half-hour steps;
  - the window's 7-day MAE is the mean over those origins (vs NESO, persistence).

The wind-bias map (train-only) and the recent-bias (residuals with target <= origin)
are inherited verbatim — both leakage-safe. A placebo leak-check runs once on the
first window/origin.

Modes:
  (default)   LGB+XGB across all 7 seasons — the trustworthy cross-season baseline.
  --cb        also train LGB+XGB+CB per window and report the per-season CatBoost
              delta, to test CatBoost robustness across ALL seasons (not just Dec/Jun).

Run:  PYTHONUNBUFFERED=1 .venv/bin/python forecast/v23/_walkforward_seasons.py [--cb]
"""
import argparse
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

# Same expanding-window seasons as walkforward.py (train always from 2022-01-01),
# but here only (name, test_start, test_end) are needed — train is < test_start.
WF_WINDOWS = [
    ("2023-summer", "2023-06-01", "2023-06-30"),
    ("2023-autumn", "2023-09-01", "2023-09-30"),
    ("2023-winter", "2023-12-01", "2023-12-31"),
    ("2024-spring", "2024-03-01", "2024-03-31"),
    ("2024-summer", "2024-06-01", "2024-06-30"),
    ("2024-autumn", "2024-09-01", "2024-09-30"),
    ("2024-winter", "2024-12-01", "2024-12-31"),
]
ORIGINS_PER_WINDOW = 5            # origins spread across the test month
HORIZON_STEPS = 336               # 7 days x 48 half-hours


def pick_origins(ts, test_start, test_end, data_end):
    """Origins inside the test month that still have >=7 days of future in the data."""
    last_ok = min(pd.Timestamp(test_end, tz="UTC"),
                  data_end - pd.Timedelta(minutes=30 * HORIZON_STEPS))
    lo = int(ts.searchsorted(pd.Timestamp(test_start, tz="UTC")))
    hi = int(ts.searchsorted(last_ok))
    if hi <= lo:
        return []
    return list(np.linspace(lo, hi, ORIGINS_PER_WINDOW, dtype=int))


def run_window(df0, name, test_start, test_end, cb_on, do_leakcheck):
    V2.HAVE_CB = cb_on
    ts0 = df0["timestamp"]
    cutoff = pd.Timestamp(test_start, tz="UTC")
    train_mask = (ts0 < cutoff).to_numpy()
    bias_map = V2.build_wind_bias_map(df0, train_mask)
    df = V2.apply_wind_bias_correction(df0.copy(), bias_map)
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float); ci_s = pd.Series(ci)
    neso = df["intensity_forecast"].to_numpy(float)
    data_end = ts.max()
    origins = pick_origins(ts, test_start, test_end, data_end)

    if do_leakcheck and origins:
        def bc_fn(d):
            return V2._make_builders(d, (d["timestamp"] < cutoff).to_numpy())
        V2.leak_check(df, ts, ci, origins[0], bc_fn)

    build_combined = V2._make_builders(df, train_mask)
    short, long = V2._fit_models(df, ci, ci_s, build_combined, train_mask, cutoff, ts)

    H = np.arange(1, HORIZON_STEPS + 1)
    MIN_COVER = 0.9   # require >=90% of the 7-day horizon observed to score an origin
    maes, nesos, persists = [], [], []
    for oi in origins:
        actual = ci[oi + H]
        if np.isfinite(actual).mean() < MIN_COVER:
            continue  # origin's 7-day future falls in a CI data gap (e.g. 2024-03-25..04-07)
        pred = V2._smooth(V2._forecast_from(
            df, ci, ci_s, build_combined, short, long, oi, ts, list(H), oi))
        maes.append(V2.mae(pred, actual))
        nesos.append(V2.mae(neso[oi + H], actual))
        persists.append(V2.mae(np.full(len(H), ci[oi]), actual))
    if not maes:
        return (float("nan"), float("nan"), float("nan"), 0)
    return (float(np.mean(maes)), float(np.mean(nesos)),
            float(np.mean(persists)), len(maes))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cb", action="store_true", help="also run +CatBoost per window")
    ap.add_argument("--season", default=None,
                    help="run only this season (e.g. 2024-spring); default = all 7")
    args = ap.parse_args()

    df0 = V2.M.load_grid()
    windows = ([w for w in WF_WINDOWS if w[0] == args.season]
               if args.season else WF_WINDOWS)
    rows = []
    first = True
    for name, ts_start, ts_end in windows:
        model_mae, neso, persist, n = run_window(
            df0, name, ts_start, ts_end, cb_on=False, do_leakcheck=first)
        first = False
        rec = dict(season=name, n=n, lgbxgb=model_mae, neso=neso, persist=persist)
        if args.cb:
            cb_mae, _, _, _ = run_window(df0, name, ts_start, ts_end,
                                         cb_on=True, do_leakcheck=False)
            rec["cb"] = cb_mae
            rec["cb_delta"] = cb_mae - model_mae
            print(f"  >> {name}: LGB+XGB={model_mae:.2f}  +CB={cb_mae:.2f}  "
                  f"delta={cb_mae - model_mae:+.2f}  NESO={neso:.2f}  (n={n})", flush=True)
        else:
            print(f"  >> {name}: LGB+XGB={model_mae:.2f}  NESO={neso:.2f}  "
                  f"persist={persist:.2f}  (n={n})", flush=True)
        rows.append(rec)

    df = pd.DataFrame(rows)
    print("\n" + "=" * 72)
    print("ALL-SEASON WALK-FORWARD — 7-day MAE (leakage-safe, multi-origin/window)")
    print("=" * 72)
    cb_hdr = f" | {'+CB':>6} | {'dCB':>6}" if args.cb else ""
    print(f"{'season':>12} | {'n':>2} | {'LGB+XGB':>7} | {'NESO':>6} | {'persist':>7}{cb_hdr}")
    print("-" * 72)
    for _, r in df.iterrows():
        cb_cells = (f" | {r['cb']:6.2f} | {r['cb_delta']:+6.2f}") if args.cb else ""
        print(f"{r['season']:>12} | {r['n']:>2.0f} | {r['lgbxgb']:7.2f} | "
              f"{r['neso']:6.2f} | {r['persist']:7.2f}{cb_cells}")
    print("-" * 72)
    cb_cells = (f" | {df['cb'].mean():6.2f} | {df['cb_delta'].mean():+6.2f}") if args.cb else ""
    print(f"{'MEAN':>12} | {'':>2} | {df['lgbxgb'].mean():7.2f} | "
          f"{df['neso'].mean():6.2f} | {df['persist'].mean():7.2f}{cb_cells}")
    print("=" * 72)
    print(f"cross-season 7d MAE spread: {df['lgbxgb'].min():.2f} – {df['lgbxgb'].max():.2f}  "
          f"(std {df['lgbxgb'].std():.2f})")
    if args.cb:
        n_better = int((df["cb_delta"] < 0).sum())
        verdict = ("ROBUST" if df["cb_delta"].mean() < -0.3 and n_better >= 5
                   else "WITHIN NOISE / NOT ROBUST")
        print(f"CatBoost net gain across 7 seasons = {df['cb_delta'].mean():+.2f} g/kWh "
              f"(better in {n_better}/7) -> {verdict}")

    tag = "cb" if args.cb else "lgbxgb"
    out = ROOT / "data" / "output" / f"walkforward_seasons_{tag}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    print(f"[out] -> {out}")


if __name__ == "__main__":
    main()
