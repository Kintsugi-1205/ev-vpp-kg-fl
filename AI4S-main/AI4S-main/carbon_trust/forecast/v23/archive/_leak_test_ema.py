#!/usr/bin/env python3
"""PROOF: the EMA post-processing in forecast/v23/forecast.py (the iteration
report's "v23", 7d MAE ~11) is DATA LEAKAGE for a single-origin batch 7-day
forecast — it corrects each prediction using the FUTURE actual CI observed
inside the forecast window, which is not available at the origin T0.

forecast.py lines 471-500 (verbatim mechanism):
    err = forecast_preds_raw[k] - actual_forecast[k]   # actual_forecast[k]=ci[T0+k]
    hour_bias_accum[h] = 0.3*err + 0.7*hour_bias_accum[h]
    forecast_preds[k] = forecast_preds_raw[k] - hour_bias_accum[h]
`actual_forecast[k]` is the true CI at T0+k — a FUTURE value. Using it to build a
per-hour bias and correct later steps peeks at the very thing being predicted.

This script builds leakage-SAFE raw 7-day predictions, then compares:
  (raw)        no correction
  (leaky-EMA)  forecast.py's mechanism (future actuals within the window)
  (safe-bias)  per-hour bias from residuals whose target time < T0 (legitimate)
  (placebo)    leaky-EMA with the future actuals withheld (NaN) -> collapses to raw
If MAE(leaky-EMA) << MAE(raw) ~= MAE(safe-bias), and the placebo recovers MAE(raw),
the EMA's "gain" is leakage.

Run:  .venv/bin/python forecast/v23/_leak_test_ema.py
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

T0 = pd.Timestamp("2024-12-24 00:00:00", tz="UTC")
H_ALL = list(range(1, 337))
TRAIN_H = (list(range(1, 13)) + list(range(14, 49, 2)) +
           list(range(52, 146, 4)) + list(range(148, 337, 8)))


def mae(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    return float(np.mean(np.abs(a[m] - b[m]))) if m.any() else np.nan


def leaky_ema(raw, actual, tstamp):
    """forecast.py's EMA mechanism on the 336-step grid: accumulate per-hour bias
    from FUTURE actuals inside the window; apply to later steps. *** LEAKY ***."""
    preds = raw.copy()
    accum = {}
    warm = min(48, len(preds))                       # 24h warmup
    for k in range(warm):
        if np.isfinite(raw[k]) and np.isfinite(actual[k]):
            h = int(tstamp[k].hour)
            err = raw[k] - actual[k]                 # <-- future actual
            accum[h] = {"bias": err, "n": 1} if h not in accum else \
                {"bias": 0.5 * err + 0.5 * accum[h]["bias"], "n": accum[h]["n"] + 1}
    for k in range(warm, len(preds)):
        h = int(tstamp[k].hour)
        if h in accum and accum[h]["n"] >= 2:
            preds[k] = raw[k] - accum[h]["bias"]
        if np.isfinite(raw[k]) and np.isfinite(actual[k]):
            err = raw[k] - actual[k]                  # <-- future actual
            accum[h] = {"bias": err, "n": 1} if h not in accum else \
                {"bias": 0.3 * err + 0.7 * accum[h]["bias"], "n": accum[h]["n"] + 1}
    return preds


def safe_perhour_bias(raw, df, ci, ci_s, build_combined, model_resid, ts, T0_idx, tstamp):
    """Legitimate analog: per-hour bias from residuals whose TARGET time < T0
    (fully observed before the forecast). No future peeking."""
    # residuals of the same model on pre-T0 origins, grouped by hour-of-day of target
    preds = raw.copy()
    hours_t = np.array([int(t.hour) for t in tstamp])
    # build a pre-T0 residual pool per hour-of-day
    pool = {h: [] for h in range(24)}
    win = 672  # 14d
    lo = max(0, T0_idx - win)
    for h_step in [2, 6, 12, 24, 48, 96]:                      # sample horizons
        comb = build_combined(h_step)
        idxs = np.arange(lo, T0_idx - h_step + 1)
        idxs = idxs[idxs >= 0]
        if idxs.size == 0:
            continue
        d = np.clip(model_resid.predict(comb[idxs]), -400, 400)
        pred_pre = ci[idxs] + d
        actual_pre = ci_s.shift(-h_step).to_numpy()[idxs]
        resid = pred_pre - actual_pre
        for j, ii in enumerate(idxs):
            tgt_hour = int(ts.iloc[ii + h_step].hour)
            if np.isfinite(resid[j]):
                pool[tgt_hour].append(resid[j])
    bias_by_hour = {h: (np.median(v) if len(v) >= 5 else 0.0) for h, v in pool.items()}
    for k in range(len(preds)):
        preds[k] = raw[k] - bias_by_hour.get(hours_t[k], 0.0)
    return preds


def main():
    df = M.load_grid()
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float); ci_s = pd.Series(ci)
    neso = df["intensity_forecast"].to_numpy(float)
    train_mask = (ts < T0).to_numpy()
    clim, gmean = M.build_climatology(df, train_mask)
    t_feat, clim_T, _ = M.build_T_locked(df, clim, gmean)
    df_fut = M.make_future_only(df)
    fcst_at_T = {c: df_fut[c].to_numpy(float) for c in M.FCST_DELTA_COLS if c in df_fut.columns}
    ex_T, s1, s3, wp = I.extra_T_locked(df)

    def build_combined(h):
        return pd.concat([t_feat, M.build_target(df_fut, h, clim, gmean, clim_T, fcst_at_T),
                          ex_T, I.extra_target(df_fut, df, h, s1, s3, wp)],
                         axis=1).to_numpy(np.float32)

    print(f"[ema-leak-test] T0={T0}  building leakage-safe raw 7-day preds...")
    # also keep the trained model to compute pre-T0 residuals for the safe variant
    target_ok = {h: (ts.shift(-h) < T0).to_numpy() for h in set(TRAIN_H) | set(H_ALL)}
    Xs, ys, ws = [], [], []
    for h in TRAIN_H:
        comb = build_combined(h); d = ci_s.shift(-h).to_numpy() - ci
        sel = train_mask & target_ok[h] & np.isfinite(d) & np.isfinite(ci) & (np.arange(len(df)) % 3 == 0)
        if sel.sum() < 100:
            continue
        Xs.append(comb[sel]); ys.append(d[sel].astype(np.float32))
        ws.append(np.full(int(sel.sum()), M.horizon_weight(h), np.float32))
    model = M.train_model(np.vstack(Xs), np.concatenate(ys), np.concatenate(ws))
    T0_idx = int(np.where(ts == T0)[0][0])
    raw = np.array([ci[T0_idx] + np.clip(model.predict(build_combined(h)[[T0_idx]]), -400, 400)[0]
                    for h in H_ALL])

    actual = ci[T0_idx + np.array(H_ALL)]
    neso_f = neso[T0_idx + np.array(H_ALL)]
    tstamp = [ts.iloc[T0_idx + h] for h in H_ALL]

    p_leaky = leaky_ema(raw, actual, tstamp)
    p_safe = safe_perhour_bias(raw, df, ci, ci_s, build_combined, model, ts, T0_idx, tstamp)
    # placebo: leaky EMA with future actuals withheld -> must collapse to raw
    p_placebo = leaky_ema(raw, np.full_like(actual, np.nan), tstamp)

    def row(lbl, p):
        out = f"{lbl:<28}"
        for hh in [24, 72, 168]:
            k = hh * 2
            out += f" {mae(p[:k], actual[:k]):7.2f}"
        return out + f"   | 7d={mae(p, actual):6.2f}"

    print("\n" + "=" * 74)
    print(f"EMA LEAKAGE TEST  |  origin {T0:%Y-%m-%d}  |  MAE by horizon (gCO2/kWh)")
    print("=" * 74)
    print(f"{'variant':<28} {'1d':>7} {'3d':>7} {'7d':>7}")
    print("-" * 74)
    print(row("(raw) no correction", raw))
    print(row("(safe-bias) target<T0  ✅", p_safe))
    print(row("(leaky-EMA) future actual ❌", p_leaky))
    print(row("(placebo) leaky, future=NaN", p_placebo))
    print(f"{'NESO@target (nowcast)':<28}" +
          "".join(f" {mae(neso_f[:hh*2], actual[:hh*2]):7.2f}" for hh in [24, 72, 168]) +
          f"   | 7d={mae(neso_f, actual):6.2f}")
    print("-" * 74)
    leak_gain = mae(raw, actual) - mae(p_leaky, actual)
    safe_gain = mae(raw, actual) - mae(p_safe, actual)
    print(f"leaky-EMA artificial 7d gain : {leak_gain:+.2f} gCO2/kWh "
          f"({100*leak_gain/mae(raw,actual):+.0f}%)  <-- LEAKAGE")
    print(f"safe-bias legitimate 7d gain : {safe_gain:+.2f} gCO2/kWh "
          f"({100*safe_gain/mae(raw,actual):+.0f}%)")
    print(f"placebo (future withheld) 7d : {mae(p_placebo, actual):.2f} "
          f"(== raw {mae(raw, actual):.2f} ⇒ the EMA gain depended on future actuals)")


if __name__ == "__main__":
    main()
