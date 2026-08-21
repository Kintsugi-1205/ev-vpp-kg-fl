#!/usr/bin/env python3
"""Production MAE-reduction build: levers #1 (3-yr Elexon wind/demand lead-matched
features, vectorized via merge_asof) + #3 (per-(horizon, target-hour) recent-bias
self-correction). Strictly leakage-safe: Elexon features use only forecasts with
publishTime<=T0; bias uses only already-observed (<=origin) residuals. Trains on
full data < test_start; evaluates Dec & Jun 2024.
"""
import importlib.util
import sys
import glob
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location(
    "cfimp", Path(__file__).resolve().parent / "clean_forecast_st_improve.py")
I = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(I)
M = I.M

D = ROOT / "data" / "uk_aligned"


def load_elexon():
    wf = pd.concat([pd.read_csv(f) for f in sorted(glob.glob(str(D / "elexon_WINDFOR_*.csv")))],
                   ignore_index=True).drop_duplicates(["publishTime", "startTime"])
    nd = pd.concat([pd.read_csv(f) for f in sorted(glob.glob(str(D / "elexon_NDF_*.csv")))],
                   ignore_index=True).drop_duplicates(["publishTime", "startTime"])
    nd = nd[nd["boundary"] == "N"] if "boundary" in nd.columns else nd
    return wf, nd


def issues_df(df, target_col, value_col, hourly):
    t = pd.to_datetime(df[target_col], utc=True)
    if hourly:
        t = t.dt.floor("h")
    out = pd.DataFrame({
        "tk": (t.astype("int64") // 10**9).to_numpy(),
        "pub": (pd.to_datetime(df["publishTime"], utc=True).astype("int64") // 10**9).to_numpy(),
        "val": df[value_col].to_numpy(float)})
    return out.dropna().sort_values("pub").reset_index(drop=True)


def leadmatched(target_key, grid_epoch, iss, h, ratio):
    """Vectorized: for combined-row i at horizon h, value(target=ts[i+h],
    latest publishTime<=ts[i]) via merge_asof. Leakage-safe."""
    tk = pd.Series(target_key).shift(-h).to_numpy()
    left = pd.DataFrame({"row": np.arange(len(grid_epoch)), "tk": tk,
                         "cut": grid_epoch.astype("int64")})
    left = left.dropna(subset=["tk"]); left["tk"] = left["tk"].astype("int64")
    left = left.sort_values("cut")
    m = pd.merge_asof(left, iss, left_on="cut", right_on="pub", by="tk", direction="backward")
    out = np.full(len(grid_epoch), np.nan)
    out[m["row"].to_numpy()] = m["val"].to_numpy() * ratio
    return out


def mae(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    return float(np.mean(np.abs(a[m] - b[m]))) if m.any() else np.nan


def per_hour_bias(pred_all, ci, ci_s, origins, h, tgt_hour, window):
    """Bias per origin from residuals at SAME (horizon, target-hour), <=origin."""
    resid = pred_all - ci_s.shift(-h).to_numpy()          # pred(j)-ci[j+h]
    bias = np.zeros(len(origins))
    for k, i0 in enumerate(origins):
        lo = max(0, i0 - window)
        idx = np.arange(lo, i0 - h + 1)
        if idx.size == 0:
            continue
        seg = resid[idx][tgt_hour[idx] == tgt_hour[i0]]
        seg = seg[np.isfinite(seg)]
        if seg.size >= 4:
            bias[k] = np.median(seg)
    return bias


def build(df, train):
    clim, gmean = M.build_climatology(df, train)
    Xall, colnames, base_idx, aug_idx, oracle_idx, full_idx = I.build_cache(df, clim, gmean)
    return Xall, aug_idx, len(colnames)


def evaluate(Xall, col_idx, delta, ci, ci_s, neso, ts, origins, train, target_ok,
             bias_mode, tgt_hour_full):
    short_h = [h for h in M.HORIZONS if h <= I.SHORT_MAX]
    m_short = I.fit(Xall, delta, ci, short_h, train, target_ok, col_idx, True)
    m_full = I.fit(Xall, delta, ci, M.HORIZONS, train, target_ok, col_idx, False)
    hol, low = I._is_holiday(ts); stable = 1.0 - np.clip(hol + low, 0, 1)[origins]
    res = {}
    for h in M.HORIZONS:
        mdl = m_short if h <= I.SHORT_MAX else m_full
        d = I.predict(mdl, Xall, h, origins, col_idx)
        ci_hat = ci[origins] + d
        if bias_mode == "robust":
            d_all = I.predict(mdl, Xall, h, np.arange(len(ci)), col_idx)
            b = I.recent_bias(ci + d_all, ci, origins, h, 144)
            ci_hat = ci_hat - 0.6 * b * stable
        elif bias_mode == "per_hour":
            d_all = I.predict(mdl, Xall, h, np.arange(len(ci)), col_idx)
            b = per_hour_bias(ci + d_all, ci, ci_s, origins, h, tgt_hour_full, 1344)  # 28d
            ci_hat = ci_hat - 0.6 * b * stable
        res[h] = mae(ci_hat, ci[origins + h])
    return res


def run_window(df, ts, ci, ci_s, neso, grid_epoch, hour_key, wf_iss, nd_iss,
               r_wind, r_total, tgt_hour_full, test_start, test_end):
    train = (ts < test_start).to_numpy()
    Xall, aug_idx, n_base = build(df, train)
    # inject Elexon lead-matched (wind + demand) per horizon
    for h in M.HORIZONS:
        w = leadmatched(hour_key, grid_epoch, wf_iss, h, r_wind)
        dm = leadmatched(grid_epoch, grid_epoch, nd_iss, h, r_total)
        Xall[h] = np.hstack([Xall[h], w.reshape(-1, 1).astype(np.float32),
                             dm.reshape(-1, 1).astype(np.float32)])
    elex_idx = np.array([n_base, n_base + 1]); aug_plus = np.concatenate([aug_idx, elex_idx])
    delta = {h: (ci_s.shift(-h).to_numpy() - ci).astype(np.float32) for h in M.HORIZONS}
    target_ok = {h: (ts.shift(-h) < test_start).to_numpy() for h in M.HORIZONS}
    origins = np.where((ts >= test_start) & (ts <= test_end) & np.isfinite(ci))[0][::4]
    origins = origins[origins + M.MAX_H < len(df)]

    cfgs = {
        "GBT (current)":        (aug_idx, "robust"),
        "+Elexon":              (aug_plus, "robust"),
        "+Elexon+perhour-bias": (aug_plus, "per_hour"),
    }
    out = {}
    for name, (cols, bm) in cfgs.items():
        out[name] = evaluate(Xall, cols, delta, ci, ci_s, neso, ts, origins, train,
                             target_ok, bm, tgt_hour_full)
    nres = {h: mae(neso[origins + h], ci[origins + h]) for h in M.HORIZONS}
    return out, nres, len(origins)


def band(res, lo, hi):
    hs = [h for h in M.HORIZONS if lo <= h <= hi]
    return np.mean([res[h] for h in hs])


def main():
    df = M.load_grid()
    ts = df["timestamp"]; ci = df["ci_actual"].to_numpy(float); ci_s = pd.Series(ci)
    neso = df["intensity_forecast"].to_numpy(float)
    grid_epoch = (ts.astype("int64") // 10**9).to_numpy()
    hour_key = (ts.dt.floor("h").astype("int64") // 10**9).to_numpy()
    tgt_hour_full = ts.dt.hour.to_numpy()

    wf, nd = load_elexon()
    wf_iss = issues_df(wf, "startTime", "generation", True)
    nd_iss = issues_df(nd, "startTime", "demand", False)
    tr0 = (ts < pd.Timestamp("2024-12-01", tz="UTC")).to_numpy()
    r_total = float(np.nanmedian(df["grid_total_mw"].to_numpy(float)[tr0]) / np.nanmedian(nd["demand"]))
    r_wind = float(np.nanmedian(df["grid_wind_mw"].to_numpy(float)[tr0]) / np.nanmedian(wf["generation"]))
    print(f"[calib] r_total={r_total:.3f} r_wind={r_wind:.3f}")

    for tsd, ted in [("2024-12-01", "2024-12-31 23:30"), ("2024-06-01", "2024-06-30 23:30")]:
        print(f"\n##### window {tsd[:7]} (full 3-yr train) #####")
        out, nres, n = run_window(df, ts, ci, ci_s, neso, grid_epoch, hour_key,
                                  wf_iss, nd_iss, r_wind, r_total, tgt_hour_full,
                                  pd.Timestamp(tsd, tz="UTC"), pd.Timestamp(ted, tz="UTC"))
        print(f"  origins={n}")
        print(f"  {'config':<24} | {'2h':>6} {'6h':>6} {'12h':>6} {'24h':>6} | {'<=6h':>6} {'2-24h':>6}")
        for name, res in out.items():
            print(f"  {name:<24} | {res[4]:6.2f} {res[12]:6.2f} {res[24]:6.2f} {res[48]:6.2f} |"
                  f" {band(res,1,12):6.2f} {band(res,4,48):6.2f}")
        print(f"  {'NESO@target':<24} | {nres[4]:6.2f} {nres[12]:6.2f} {nres[24]:6.2f} {nres[48]:6.2f} |"
              f" {band(nres,1,12):6.2f} {band(nres,4,48):6.2f}")


if __name__ == "__main__":
    main()
