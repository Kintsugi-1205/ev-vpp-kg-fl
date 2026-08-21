#!/usr/bin/env python3
"""Controlled experiment: does adding Elexon lead-matched wind/demand FORECASTS
as features improve the <=24h carbon-intensity model?

Leakage-safe feature: for origin T0 predicting target t=T0+h, use the Elexon
forecast for t from the latest run whose publishTime <= T0. Built from the full
issue history (every publishTime) fetched by _fetch_elexon.py.

Elexon now covers 2022-2024, so both variants train on the SAME full history
(2022-01-01 .. TEST_START, set by TRAIN_START) and test on Dec-2024; the ONLY
difference is the presence of the Elexon lead-matched features, isolating their
contribution from training-data volume.
"""
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location(
    "cfimp", Path(__file__).resolve().parent / "clean_forecast_st_improve.py")
I = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(I)
M = I.M

import glob
WINDFOR_GLOB = str(ROOT / "data" / "uk_aligned" / "elexon_WINDFOR_*.csv")
NDF_GLOB = str(ROOT / "data" / "uk_aligned" / "elexon_NDF_*.csv")
# full-history training once Elexon covers 2022-2024; falls back gracefully if
# only 2024 is present (lead-matched cols are simply NaN before coverage starts).
TRAIN_START = pd.Timestamp("2022-01-01", tz="UTC")
TEST_START = pd.Timestamp("2024-12-01", tz="UTC")
TEST_END = pd.Timestamp("2024-12-31 23:30", tz="UTC")


def load_concat(globpat):
    files = sorted(glob.glob(globpat))
    if not files:
        return None
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    df = df.drop_duplicates(subset=["publishTime", "startTime"], keep="first")
    print(f"   loaded {len(files)} file(s): {len(df)} rows from {[Path(f).name for f in files]}")
    return df


def epoch(s):
    return (pd.to_datetime(s, utc=True).astype("int64") // 10**9).to_numpy()


def issue_map(df, target_col, value_col, hourly):
    """dict: target_epoch -> (sorted pub_epoch array, value array)."""
    t = pd.to_datetime(df[target_col], utc=True)
    if hourly:
        t = t.dt.floor("h")
    tgt = (t.astype("int64") // 10**9).to_numpy()
    pub = (pd.to_datetime(df["publishTime"], utc=True).astype("int64") // 10**9).to_numpy()
    val = df[value_col].to_numpy(float)
    order = np.lexsort((pub, tgt))           # sort by target, then publishTime
    tgt, pub, val = tgt[order], pub[order], val[order]
    out = {}
    # split into contiguous groups by target
    bounds = np.where(np.diff(tgt) != 0)[0] + 1
    for grp in np.split(np.arange(len(tgt)), bounds):
        if grp.size:
            out[int(tgt[grp[0]])] = (pub[grp], val[grp])
    return out


def leadmatched_col(grid_epoch, target_key_epoch, issues, h_steps, rows):
    """For combined-row i (origin) and horizon h: value(target ts[i+h],
    latest publishTime <= ts[i]). Computed only for `rows` (others NaN)."""
    n = len(grid_epoch)
    tk = pd.Series(target_key_epoch).shift(-h_steps).to_numpy()  # target key for i+h
    out = np.full(n, np.nan)
    for i in rows:
        k = tk[i]
        if not np.isfinite(k):
            continue
        ent = issues.get(int(k))
        if ent is None:
            continue
        pubs, vals = ent
        j = np.searchsorted(pubs, grid_epoch[i], side="right") - 1
        if j >= 0:
            out[i] = vals[j]
    return out


def main():
    wf = load_concat(WINDFOR_GLOB)
    nd = load_concat(NDF_GLOB)
    if wf is None or nd is None:
        print("Elexon CSVs not present yet — run _fetch_elexon.py first.")
        return
    df = M.load_grid()
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float)
    neso = df["intensity_forecast"].to_numpy(float)
    grid_epoch = (ts.astype("int64") // 10**9).to_numpy()
    hour_key = (ts.dt.floor("h").astype("int64") // 10**9).to_numpy()

    print("[elexon] indexing issue history...")
    if "boundary" in nd.columns:
        nd = nd[nd["boundary"] == "N"]              # national demand only
    if "demand" not in nd.columns:
        raise SystemExit(f"NDF csv missing 'demand' col; has {list(nd.columns)}")
    wf_iss = issue_map(wf, "startTime", "generation", hourly=True)
    nd_iss = issue_map(nd, "startTime", "demand", hourly=False)
    print(f"  WINDFOR target-hours={len(wf_iss)}  NDF target-periods={len(nd_iss)}")

    clim, gmean = M.build_climatology(df, (ts < TEST_START).to_numpy())
    print("[build] base augmented cache...")
    Xall, colnames, base_idx, aug_idx, oracle_idx, full_idx = I.build_cache(df, clim, gmean)

    # rows we need elexon features for: training window + test origins
    need = np.where(((ts >= TRAIN_START) & (ts <= TEST_END)).to_numpy() & np.isfinite(ci))[0]
    print(f"[elexon] building lead-matched cols for {len(need)} rows x {len(M.HORIZONS)} horizons...")
    n_base = len(colnames)
    Xall_ext = {}
    for h in M.HORIZONS:
        wcol = leadmatched_col(grid_epoch, hour_key, wf_iss, h, need)
        dcol = leadmatched_col(grid_epoch, grid_epoch, nd_iss, h, need)
        Xall_ext[h] = np.hstack([Xall[h],
                                 wcol.reshape(-1, 1).astype(np.float32),
                                 dcol.reshape(-1, 1).astype(np.float32)])
    elex_idx = np.array([n_base, n_base + 1])
    aug_plus = np.concatenate([aug_idx, elex_idx])
    # coverage check
    cov = np.isfinite(Xall_ext[6][need, n_base]).mean()
    print(f"  WINDFOR lead-matched coverage on needed rows (h=3h): {cov:.1%}")

    delta = {h: (pd.Series(ci).shift(-h).to_numpy() - ci).astype(np.float32) for h in M.HORIZONS}
    target_ok = {h: (ts.shift(-h) < TEST_START).to_numpy() for h in M.HORIZONS}
    train_mask = ((ts >= TRAIN_START) & (ts < TEST_START)).to_numpy()
    origins = np.where((ts >= TEST_START) & (ts <= TEST_END) & np.isfinite(ci))[0][::4]
    origins = origins[origins + M.MAX_H < len(df)]
    hol, low = I._is_holiday(ts)
    stable = 1.0 - np.clip(hol + low, 0, 1)[origins]
    print(f"[eval] train {TRAIN_START.date()}..{TEST_START.date()} (window), "
          f"{len(origins)} Dec origins\n")

    def run_cfg(name, cols):
        return I.evaluate(name, Xall_ext, delta, ci, neso, None, ts, origins,
                          train_mask, target_ok, cols, True, "robust",
                          bias_window=144, stable_origin=stable)

    res_wo = run_cfg("no-elexon", aug_idx)
    res_w = run_cfg("with-elexon", aug_plus)

    show = [1, 2, 4, 6, 8, 12, 24]
    print("=" * 78)
    print(f"ELEXON CONTROLLED EXPERIMENT  |  same train {TRAIN_START.date()}..{TEST_START.date()}  |  "
          f"{len(origins)} Dec origins")
    print("=" * 78)
    print(f"{'horizon':>8} | {'no-elexon':>10} | {'+elexon':>9} | {'Δ':>7} | {'NESO':>7}")
    print("-" * 78)
    a = res_wo.set_index("h_steps"); b = res_w.set_index("h_steps")
    for h in show:
        d = b.loc[h, "mae"] - a.loc[h, "mae"]
        print(f"{h/2:>7g}h | {a.loc[h,'mae']:10.2f} | {b.loc[h,'mae']:9.2f} | "
              f"{d:+7.2f} | {a.loc[h,'mae_neso']:7.2f}")
    for nm, msk in [("<=1h", a.index <= 2), ("<=6h", a.index <= 12), ("<=24h", a.index <= 48)]:
        d = b[msk]["mae"].mean() - a[msk]["mae"].mean()
        print(f"  {nm:<6} no-elexon={a[msk]['mae'].mean():6.2f}  +elexon={b[msk]['mae'].mean():6.2f}"
              f"  Δ={d:+.2f}  NESO={a[msk]['mae_neso'].mean():6.2f}")
    wn_a = int((res_wo['mae'] < res_wo['mae_neso']).sum())
    wn_b = int((res_w['mae'] < res_w['mae_neso']).sum())
    print(f"  beats NESO:  no-elexon {wn_a}/48   +elexon {wn_b}/48")


if __name__ == "__main__":
    main()
