#!/usr/bin/env python3
"""Phase 20 A/B: does the target-aligned same-hour anchor improve the <=24h band?

Runs forecast_7day_v2.run_batch with the new CI(T0+h-24h) anchor OFF vs ON
(toggled via V2_SAMEHH) on a winter (high-volatility Christmas) and a summer
origin, and compares both the cumulative MAE@horizon (as _report prints) and the
NON-cumulative pointwise segment MAE — the latter is where the 12-24h weakness was
diagnosed. The leak-check is exercised on the ON variant of each origin.

Run:  PYTHONUNBUFFERED=1 .venv/bin/python forecast/v23/_phase20_ab.py
"""
import importlib.util
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location(
    "f7v2", Path(__file__).resolve().parent / "forecast_7day_v2.py")
V2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V2)

ORIGINS = ["2024-12-24", "2024-06-10"]
SEG_BINS = [(0, 6), (6, 12), (12, 18), (18, 24), (24, 48), (48, 72), (72, 120), (120, 168)]
CUM = [(6, "6h"), (12, "12h"), (24, "24h"), (48, "2d"), (72, "3d"), (120, "5d"), (168, "7d")]


def cum_mae(p, a, hh):
    k = min(hh * 2, len(p))
    m = np.isfinite(a[:k]) & np.isfinite(p[:k])
    return float(np.abs(p[:k][m] - a[:k][m]).mean()) if m.any() else np.nan


def seg_mae(p, a):
    h = np.arange(1, len(p) + 1) / 2.0
    ok = np.isfinite(a) & np.isfinite(p)
    out = {}
    for lo, hi in SEG_BINS:
        m = ok & (h > lo) & (h <= hi)
        if m.any():
            out[f"{lo}-{hi}h"] = float(np.abs(p[m] - a[m]).mean())
    return out


def main():
    for T0 in ORIGINS:
        res = {}
        for tag, sw in [("OFF", "0"), ("ON", "1")]:
            os.environ["V2_SAMEHH"] = sw
            print(f"\n>>> {T0}  same-hour-anchor={tag}")
            p, a, _ = V2.run_batch(T0, do_leakcheck=(tag == "ON"))
            res[tag] = (p, a)

        print("\n" + "=" * 60)
        print(f"PHASE-20 A/B  |  origin {T0}  |  cumulative MAE@horizon")
        print("=" * 60)
        print(f"{'horizon':>8} | {'OFF':>7} | {'ON':>7} | {'delta':>7}")
        print("-" * 60)
        for hh, lbl in CUM:
            o = cum_mae(*res["OFF"], hh)
            n = cum_mae(*res["ON"], hh)
            print(f"{lbl:>8} | {o:7.2f} | {n:7.2f} | {n - o:+7.2f}")
        print("-" * 60)
        so, sn = seg_mae(*res["OFF"]), seg_mae(*res["ON"])
        print("pointwise segment MAE (OFF -> ON):")
        for k in so:
            print(f"  {k:>8}: {so[k]:6.2f} -> {sn[k]:6.2f}  ({sn[k] - so[k]:+.2f})")


if __name__ == "__main__":
    main()
