#!/usr/bin/env python3
"""Short-term improvement ablation, built ON TOP of the leakage-safe builders
in clean_forecast_st.py (which passed the adversarial placebo test).

It measures three leakage-safe levers for pushing <=6h MAE down:
  (F) richer features : UK holiday flags, wind-power proxy + ramp, CI trend /
                        EWMA momentum, denser sub-hourly lags.
  (A) per-horizon      : one dedicated model per short horizon (<=6h) instead
                        of a single shared short model.
  (B) bias correction  : at origin T0, subtract the model's recent bias
                        estimated from ONLY already-observed (<=T0) residuals.
                        This is the legitimate analog of the leaky
                        online_seasonal_calibration in walkforward.py.

All extra features are functions of (CI/timestamp <= T) or (fcst_* shifted +
calendar), so the no-leakage guarantee is preserved; `--leak-check` re-proves
it with the same placebo perturbation used in _leak_test.py.
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

try:
    from carbon_trust.forecast.v23 import clean_forecast_st as M
except ImportError:
    # Fallback when run as a script before the package root is in sys.path
    import importlib.util
    _spec = importlib.util.spec_from_file_location(
        "clean_forecast_st", Path(__file__).resolve().parent / "clean_forecast_st.py")
    M = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(M)

SHORT_MAX = M.SHORT_MAX            # <=6h handled by short models
REGION_WS = ["fcst_WS100M", "fcst_WS100M_humber",
             "fcst_WS100M_highlands", "fcst_WS100M_wales"]

# GB bank holidays + the low-demand Christmas/New-Year window (E&W; GB grid).
GB_HOLIDAYS = {
    "2022-01-03", "2022-04-15", "2022-04-18", "2022-05-02", "2022-06-02",
    "2022-06-03", "2022-08-29", "2022-09-19", "2022-12-26", "2022-12-27",
    "2023-01-02", "2023-04-07", "2023-04-10", "2023-05-01", "2023-05-08",
    "2023-05-29", "2023-08-28", "2023-12-25", "2023-12-26",
    "2024-01-01", "2024-03-29", "2024-04-01", "2024-05-06", "2024-05-27",
    "2024-08-26", "2024-12-25", "2024-12-26",
    "2025-01-01", "2025-04-18", "2025-04-21", "2025-05-05", "2025-05-26",
}


def _wind_power(ws):
    """Crude turbine power curve: 0 below 3 m/s, ramp to 1 by 15, 1 to 25, 0 above."""
    p = np.clip((ws - 3.0) / 12.0, 0.0, 1.0)
    return np.where(ws > 25, 0.0, p)


def _is_holiday(ts):
    d = ts.dt.strftime("%Y-%m-%d")
    hol = d.isin(GB_HOLIDAYS).to_numpy(float)
    # low-demand window: Dec 24 .. Jan 2
    md = ts.dt.month * 100 + ts.dt.day
    low = (((md >= 1224) | (md <= 102))).to_numpy(float)
    return hol, low


def extra_T_locked(df):
    """Extra origin-time features (all strictly backward / known at T)."""
    ci = df["ci_actual"].astype(float)
    ts = df["timestamp"]
    f = {}
    # denser sub-hourly lags + EWMA momentum
    for s, nm in [(3, "1_5h"), (5, "2_5h"), (10, "5h")]:
        f[f"ci_lag_{nm}"] = ci.shift(s).to_numpy()
    for span, nm in [(3, "1_5h"), (6, "3h"), (12, "6h")]:
        f[f"ci_ewm_{nm}"] = ci.ewm(span=span, min_periods=2).mean().to_numpy()
    # trend slopes (per-step), strictly backward
    slope_1h = ((ci - ci.shift(2)) / 2.0).to_numpy()
    slope_3h = ((ci - ci.shift(6)) / 6.0).to_numpy()
    f["ci_slope_1h"] = slope_1h
    f["ci_slope_3h"] = slope_3h
    # holiday / low-demand flags at T
    hol, low = _is_holiday(ts)
    f["is_holiday_T"] = hol
    f["is_xmas_window_T"] = low
    # national wind-power proxy at T (from forecast available at T)
    cols = [c for c in REGION_WS if c in df.columns]
    if cols:
        wp = np.nanmean(np.column_stack([_wind_power(df[c].to_numpy(float))
                                         for c in cols]), axis=1)
        f["windpow_T"] = wp
    else:
        f["windpow_T"] = np.full(len(df), np.nan)
    return pd.DataFrame(f, index=df.index), slope_1h, slope_3h, f["windpow_T"]


def extra_target(df_fut, df, h, slope_1h, slope_3h, windpow_T):
    """Extra target-time features (fcst_* shifted + calendar + T-locked scalars)."""
    sh = df_fut.shift(-h)
    ts = sh["timestamp"]
    n = len(df_fut)
    hh = h / M.STEPS_PER_HOUR
    f = {}
    # momentum projection: extrapolate recent slope over the horizon
    f["trend_proj_1h"] = slope_1h * h
    f["trend_proj_3h"] = slope_3h * h
    # holiday flags at target (deterministic calendar)
    hol, low = _is_holiday(ts)
    f["is_holiday_tgt"] = hol
    f["is_xmas_window_tgt"] = low
    # wind-power proxy at target (from forecast for T+h) + ramp vs T
    cols = [c for c in REGION_WS if c in df_fut.columns]
    if cols:
        wp_t = np.nanmean(np.column_stack([_wind_power(sh[c].to_numpy(float))
                                           for c in cols]), axis=1)
        f["windpow_tgt"] = wp_t
        f["windpow_ramp"] = wp_t - windpow_T
    return pd.DataFrame(f, index=df_fut.index)


def build_cache(df, clim, gmean, oracle=False):
    """Per-horizon augmented feature matrices (float32) + column names.

    If oracle=True, also appends ACTUAL future grid wind/solar/demand at T+h.
    That is deliberate leakage, used ONLY to measure the upper-bound benefit of
    a perfect generation forecast — never for production.
    """
    t_feat, clim_T, _ = M.build_T_locked(df, clim, gmean)
    df_fut = M.make_future_only(df)
    fcst_at_T = {c: df_fut[c].to_numpy(float) for c in M.FCST_DELTA_COLS
                 if c in df_fut.columns}
    ex_T, slope_1h, slope_3h, windpow_T = extra_T_locked(df)
    base_cols = list(t_feat.columns) + list(
        M.build_target(df_fut, 1, clim, gmean, clim_T, fcst_at_T).columns)
    oracle_src = [c for c in ["grid_wind_mw", "grid_solar_mw", "grid_total_mw"]
                  if c in df.columns]
    oracle_names = [f"ORACLE_{c}_tgt" for c in oracle_src]

    Xall, colnames = {}, None
    for h in M.HORIZONS:
        parts = [t_feat, M.build_target(df_fut, h, clim, gmean, clim_T, fcst_at_T),
                 ex_T, extra_target(df_fut, df, h, slope_1h, slope_3h, windpow_T)]
        if oracle and oracle_src:
            orc = df[oracle_src].shift(-h)
            orc.columns = oracle_names
            parts.append(orc)
        base = pd.concat(parts, axis=1)
        if colnames is None:
            colnames = list(base.columns)
        Xall[h] = base.to_numpy(np.float32)
    base_idx = np.array([i for i, c in enumerate(colnames) if c in base_cols])
    oracle_idx = np.array([i for i, c in enumerate(colnames) if c in oracle_names])
    aug_idx = np.array([i for i in range(len(colnames)) if i not in set(oracle_idx)])
    full_idx = np.arange(len(colnames))
    return Xall, colnames, base_idx, aug_idx, oracle_idx, full_idx


def fit(Xall, delta, ci, horizons, row_mask, target_ok, col_idx, per_horizon):
    def _train(hs):
        Xp, yp, wp = [], [], []
        for h in hs:
            sel = row_mask & target_ok[h] & np.isfinite(delta[h]) & np.isfinite(ci)
            if sel.sum() < 100:
                continue
            Xp.append(Xall[h][sel][:, col_idx])
            yp.append(delta[h][sel])
            wp.append(np.full(int(sel.sum()), M.horizon_weight(h), np.float32))
        return M.train_model(np.vstack(Xp), np.concatenate(yp), np.concatenate(wp))
    if per_horizon:
        return {h: _train([h]) for h in horizons}
    return _train(horizons)


def predict(model_or_dict, Xall, h, idx, col_idx):
    mdl = model_or_dict[h] if isinstance(model_or_dict, dict) else model_or_dict
    return np.clip(mdl.predict(Xall[h][idx][:, col_idx]), -400, 400)


def recent_bias(pred_all_h, ci, origins, h, window_steps):
    """Bias at each origin from residuals of origins j with j+h <= origin
    (i.e. fully observed by time `origin`). Leakage-safe."""
    resid = pred_all_h - np.concatenate([ci[h:], np.full(h, np.nan)])  # pred(r)-ci[r+h]
    bias = np.zeros(len(origins))
    for k, i0 in enumerate(origins):
        lo = max(0, i0 - window_steps)
        seg = resid[lo:i0 - h + 1] if i0 - h + 1 > lo else resid[lo:lo]
        seg = seg[np.isfinite(seg)]
        if seg.size >= 5:
            bias[k] = np.median(seg)
    return bias


def evaluate(cfg_name, Xall, delta, ci, neso, clim_tgt, ts, origins,
             full_train_mask, target_ok, col_idx, per_horizon, bias_correct,
             bias_window, stable_origin=None):
    short_h = [h for h in M.HORIZONS if h <= SHORT_MAX]
    m_short = fit(Xall, delta, ci, short_h, full_train_mask, target_ok, col_idx, per_horizon)
    m_full = fit(Xall, delta, ci, M.HORIZONS, full_train_mask, target_ok, col_idx, False)

    rows = []
    for h in M.HORIZONS:
        mdl = m_short if h <= SHORT_MAX else m_full
        d = predict(mdl, Xall, h, origins, col_idx)
        model_ci = ci[origins] + d
        if bias_correct:
            d_all = predict(mdl, Xall, h, np.arange(len(ci)), col_idx)
            pred_all = ci + d_all
            b = recent_bias(pred_all, ci, origins, h, bias_window)
            if bias_correct == "robust":
                # shrink + skip correction when the recent regime is unstable
                # (holiday / Christmas window): bias is then non-stationary.
                b = 0.6 * b
                if stable_origin is not None:
                    b = b * stable_origin
            model_ci = model_ci - b
        truth = ci[origins + h]
        rows.append({"h_steps": h, "h_hours": h / 2,
                     "mae": M.mae(model_ci, truth),
                     "mae_neso": M.mae(neso[origins + h], truth),
                     "mae_persist": M.mae(ci[origins], truth)})
    return pd.DataFrame(rows)


def run(test_start, test_end, stride, leak_check=False, oracle=False):
    df = M.load_grid()
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float)
    neso = df["intensity_forecast"].to_numpy(float)
    test_start = pd.Timestamp(test_start, tz="UTC")
    test_end = pd.Timestamp(test_end, tz="UTC")
    full_train_mask = (ts < test_start).to_numpy()
    clim, gmean = M.build_climatology(df, full_train_mask)

    print("[build] caching augmented horizon matrices...")
    Xall, colnames, base_idx, aug_idx, oracle_idx, full_idx = build_cache(
        df, clim, gmean, oracle=oracle)
    print(f"[build] features: base={len(base_idx)}  augmented={len(aug_idx)}"
          + (f"  +oracle={len(oracle_idx)}" if oracle else ""))

    if leak_check:
        _leak_check(df, clim, gmean, ts, ci, test_start)

    delta = {h: (pd.Series(ci).shift(-h).to_numpy() - ci).astype(np.float32)
             for h in M.HORIZONS}
    clim_tgt = None
    target_ok = {h: (ts.shift(-h) < test_start).to_numpy() for h in M.HORIZONS}
    origins = np.where((ts >= test_start) & (ts <= test_end) & np.isfinite(ci))[0]
    origins = origins[::stride]
    origins = origins[origins + M.MAX_H < len(df)]
    print(f"[eval] {len(origins)} origins  test {test_start.date()}..{test_end.date()}\n")

    # "stable regime" flag per origin: 1 unless origin is in a holiday / the
    # Christmas low-demand window (where recent bias stops being predictive).
    hol, low = _is_holiday(ts)
    unstable = np.clip(hol + low, 0, 1)
    stable_origin = 1.0 - unstable[origins]

    configs = [
        ("baseline (current)",       base_idx, False, False),
        ("+features",                aug_idx,  False, False),
        ("+features+per-horizon",    aug_idx,  True,  False),
        ("+feat+per-h+bias(raw)",    aug_idx,  True,  "raw"),
        ("+feat+per-h+bias(robust)", aug_idx,  True,  "robust"),
    ]
    if oracle:
        configs.append(("ORACLE wind/dmd (ceiling)", full_idx, True, "robust"))
    results = {}
    for name, idx, per_h, bias in configs:
        print(f"[train] {name} ...")
        results[name] = evaluate(name, Xall, delta, ci, neso, clim_tgt, ts,
                                  origins, full_train_mask, target_ok, idx,
                                  per_h, bias, bias_window=144,
                                  stable_origin=stable_origin)

    # ---- ablation table ----
    show = [1, 2, 4, 6, 8, 12]
    neso_row = results["baseline (current)"].set_index("h_steps")["mae_neso"]
    persist_row = results["baseline (current)"].set_index("h_steps")["mae_persist"]
    print("\n" + "=" * 92)
    print(f"ABLATION — per-horizon MAE (gCO2/kWh)  |  {test_start.date()}..{test_end.date()}"
          f"  |  {len(origins)} origins")
    print("=" * 92)
    hdr = f"{'config':<26}" + "".join(f"{f'{h/2:g}h':>8}" for h in show) + \
          f"{'<=2h':>8}{'<=6h':>8}{'winNESO':>9}"
    print(hdr); print("-" * len(hdr))
    for name, *_ in configs:
        r = results[name].set_index("h_steps")
        cells = "".join(f"{r.loc[h,'mae']:8.2f}" for h in show)
        b2 = results[name].query("h_steps<=2")["mae"].mean()
        b6 = results[name].query("h_steps<=12")["mae"].mean()
        winn = int((results[name]["mae"] < results[name]["mae_neso"]).sum())
        print(f"{name:<26}{cells}{b2:8.2f}{b6:8.2f}{winn:>6}/48")
    cells = "".join(f"{neso_row.loc[h]:8.2f}" for h in show)
    print(f"{'NESO@target':<26}{cells}{neso_row[neso_row.index<=2].mean():8.2f}"
          f"{neso_row[neso_row.index<=12].mean():8.2f}{'—':>9}")
    cells = "".join(f"{persist_row.loc[h]:8.2f}" for h in show)
    print(f"{'persistence':<26}{cells}{persist_row[persist_row.index<=2].mean():8.2f}"
          f"{persist_row[persist_row.index<=12].mean():8.2f}{'—':>9}")
    print("-" * len(hdr))
    print("winNESO = # of the 48 half-hour horizons (0.5h..24h) that beat NESO@target")
    return results


def _leak_check(df, clim, gmean, ts, ci, test_start):
    """Re-prove no leakage for the AUGMENTED features via placebo perturbation."""
    print("[leak-check] placebo test on augmented features...")
    cand = np.where((ts >= test_start) & np.isfinite(ci))[0]
    cand = cand[cand + M.MAX_H < len(df)]
    origins = list(cand[[0, 500, 1000]])
    nonfcst = [c for c in df.columns
               if c != "timestamp" and not c.startswith(M.FCST_PREFIX)]
    Xr, *_ = build_cache(df, clim, gmean)
    bad = 0
    for i0 in origins:
        dfc = df.copy()
        mask = np.arange(len(df)) > i0
        dfc.loc[mask, nonfcst] = np.nan
        Xc, *_ = build_cache(dfc, clim, gmean)
        for h in M.HORIZONS:
            a, b = Xr[h][i0], Xc[h][i0]
            both_nan = np.isnan(a) & np.isnan(b)
            if not (both_nan | np.isclose(a, b, equal_nan=False)).all():
                bad += 1
    if bad == 0:
        print(f"[leak-check] ✅ augmented features unchanged across "
              f"{len(origins)}x{len(M.HORIZONS)} vectors when post-T0 "
              f"non-forecast data destroyed.\n")
    else:
        print(f"[leak-check] ❌ {bad} vectors changed — LEAK in extra features!\n")
        raise SystemExit(1)


def run_final(test_start, test_end, stride, leak_check=True):
    """Production path: ONE config = augmented features + per-horizon short
    models + robust (holiday-gated) recent-bias correction. Prints the clean
    per-horizon table, saves a plot + CSV."""
    df = M.load_grid()
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float)
    neso = df["intensity_forecast"].to_numpy(float)
    test_start = pd.Timestamp(test_start, tz="UTC")
    test_end = pd.Timestamp(test_end, tz="UTC")
    full_train_mask = (ts < test_start).to_numpy()
    clim, gmean = M.build_climatology(df, full_train_mask)

    print("[build] caching augmented horizon matrices...")
    Xall, colnames, base_idx, aug_idx, oracle_idx, full_idx = build_cache(df, clim, gmean)
    print(f"[build] features: {len(aug_idx)} (leakage-safe)")
    if leak_check:
        _leak_check(df, clim, gmean, ts, ci, test_start)

    delta = {h: (pd.Series(ci).shift(-h).to_numpy() - ci).astype(np.float32)
             for h in M.HORIZONS}
    target_ok = {h: (ts.shift(-h) < test_start).to_numpy() for h in M.HORIZONS}
    origins = np.where((ts >= test_start) & (ts <= test_end) & np.isfinite(ci))[0]
    origins = origins[::stride]
    origins = origins[origins + M.MAX_H < len(df)]
    hol, low = _is_holiday(ts)
    stable_origin = 1.0 - np.clip(hol + low, 0, 1)[origins]
    print(f"[eval] {len(origins)} origins  test {test_start.date()}..{test_end.date()}")

    print("[train] per-horizon short models + full model ...")
    res = evaluate("final", Xall, delta, ci, neso, None, ts, origins,
                   full_train_mask, target_ok, aug_idx, True, "robust",
                   bias_window=144, stable_origin=stable_origin)

    print("\n" + "=" * 70)
    print(f"FINAL MODEL — per-horizon MAE (gCO2/kWh)  |  "
          f"{test_start.date()}..{test_end.date()}  |  {len(origins)} origins")
    print("=" * 70)
    print(f"{'horizon':>8} | {'MODEL':>7} | {'persist':>7} | {'NESO@tgt':>8} | vs NESO")
    print("-" * 70)
    for _, r in res[res["h_steps"].isin([1, 2, 4, 6, 8, 12, 16, 24, 36, 48])].iterrows():
        win = "WIN " if r["mae"] < r["mae_neso"] else "loss"
        print(f"{r['h_hours']:>7g}h | {r['mae']:7.2f} | {r['mae_persist']:7.2f} | "
              f"{r['mae_neso']:8.2f} | {win}")
    for nm, m in [("<=1h", res["h_steps"] <= 2), ("<=6h", res["h_steps"] <= 12),
                  ("<=24h", res["h_steps"] <= 48)]:
        s = res[m]
        print(f"  {nm:<6} MODEL={s['mae'].mean():6.2f}  persist={s['mae_persist'].mean():6.2f}"
              f"  NESO={s['mae_neso'].mean():6.2f}")
    winn = int((res["mae"] < res["mae_neso"]).sum())
    print(f"  beats NESO on {winn}/48 horizons")

    out_csv = ROOT / "data" / "output" / f"shortterm_final_{test_start.date()}.csv"
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    res.to_csv(out_csv, index=False)
    _final_plot(res, test_start, test_end, len(origins))
    print(f"[out] per-horizon MAE -> {out_csv}")
    return res


def _final_plot(res, test_start, test_end, n):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return
    hh = res["h_hours"].to_numpy()
    fig, ax = plt.subplots(figsize=(11, 6), facecolor="white")
    ax.plot(hh, res["mae"], color="#1565C0", lw=2.3, marker="o", ms=3, label="Final model")
    ax.plot(hh, res["mae_persist"], color="#999", lw=1.3, ls="--", label="Persistence")
    ax.plot(hh, res["mae_neso"], color="#E53935", lw=1.7, ls="-.", label="NESO@target (nowcast)")
    ax.set_xlabel("Hours ahead"); ax.set_ylabel("MAE (gCO₂/kWh)")
    ax.set_title(f"Final short-term model — {test_start.date()}..{test_end.date()}, "
                 f"{n} origins (leakage-safe)", fontweight="bold")
    ax.grid(alpha=0.25); ax.legend(); ax.set_xlim(0, 24)
    out = ROOT / "figures" / f"v23_shortterm_final_{test_start.date()}.png"
    out.parent.mkdir(exist_ok=True)
    fig.savefig(out, dpi=160, bbox_inches="tight"); plt.close(fig)
    print(f"[plot] {out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-start", default="2024-12-01")
    ap.add_argument("--test-end", default="2024-12-31 23:30")
    ap.add_argument("--stride", type=int, default=4)
    ap.add_argument("--leak-check", action="store_true")
    ap.add_argument("--ablation", action="store_true",
                    help="run the 5-config ablation instead of the final model")
    ap.add_argument("--oracle", action="store_true",
                    help="(ablation only) add ACTUAL future wind/demand at T+h "
                         "(deliberate leak) to measure the perfect-forecast ceiling")
    args = ap.parse_args()
    if args.ablation:
        run(args.test_start, args.test_end, args.stride, args.leak_check, args.oracle)
    else:
        run_final(args.test_start, args.test_end, args.stride, leak_check=True)


if __name__ == "__main__":
    main()
