#!/usr/bin/env python3
"""Probabilistic (quantile / conformal) extension of the leakage-safe short-term
carbon-intensity forecaster.

Motivation
----------
`clean_forecast_st_improve.py` produces a *point* forecast of CI_{T0+h}. For
VPP / EV-charging dispatch a *risk-aware* signal is more useful: how uncertain
is the forecast, and what is a plausible band? This script adds prediction
intervals on top of the SAME leakage-safe feature frame and delta target.

Method
------
1. Per-horizon LightGBM **quantile** regression at alpha in {0.10, 0.50, 0.90}
   on the delta target Delta_h = CI_{T0+h} - CI_{T0} (per-horizon models for the
   short band h<=6h, one shared model per alpha for the long band, mirroring the
   point model's specialise/share split).
2. **Split-conformal calibration (CQR; Romano, Patterson, Candes, NeurIPS 2019).**
   Quantile heads are FIT on data strictly before a calibration cutoff
   (test_start - 28 days). The 28-day window [cutoff, test_start) is the
   calibration set. The conformity score
        E_i = max( qlo_i - y_i ,  y_i - qhi_i )
   is computed per horizon on the calibration set, and its
   ceil((n+1)(1-a))/n empirical quantile Q_h widens the band:
        [ qlo - Q_h ,  qhi + Q_h ].
   This yields finite-sample-valid ~80% coverage WITHOUT any test-set leakage
   (every calibration target time is < test_start).

Leakage safety is inherited unchanged from clean_forecast_st.py /
clean_forecast_st_improve.py: identical build_cache, identical target_ok masks,
identical publishTime<=T0 forecast-only features. Run `--leak-check` to re-prove.

Run with the project venv (lightgbm required):
    .venv/bin/python forecast/v23/clean_forecast_st_quantile.py \
        --test-start 2024-12-01 --test-end "2024-12-31 23:30"
"""
import argparse
import importlib.util
import os
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

# Load the improvement module (which itself loads the leakage-safe base as IMP.M).
_spec = importlib.util.spec_from_file_location(
    "clean_forecast_st_improve",
    Path(__file__).resolve().parent / "clean_forecast_st_improve.py")
IMP = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(IMP)
M = IMP.M  # leakage-safe base module (clean_forecast_st.py)

import lightgbm as lgb  # noqa: E402  (project venv guarantees this)

QUANTILES = (0.10, 0.50, 0.90)
NOMINAL_COVERAGE = 0.80          # central interval [q10, q90]
CAL_DAYS = 28                    # split-conformal calibration window
NUM_THREADS = int(os.environ.get("OMP_NUM_THREADS", "0"))  # 0 = lgb default


def train_quantile(X: np.ndarray, y: np.ndarray, w: np.ndarray,
                   alpha: float) -> "lgb.Booster":
    """LightGBM quantile booster. Same tree shape as the point model's
    regression_l1 trainer (clean_forecast_st.train_model) for comparability."""
    params = {
        "objective": "quantile", "alpha": alpha, "metric": "quantile",
        "learning_rate": 0.05, "num_leaves": 63, "max_depth": 8,
        "min_child_samples": 40, "subsample": 0.8, "subsample_freq": 1,
        "colsample_bytree": 0.8, "verbose": -1, "num_threads": NUM_THREADS,
    }
    dtrain = lgb.Dataset(X, y, weight=w)
    return lgb.train(params, dtrain, num_boost_round=400)


def _fit_one(Xall, delta, ci, horizons, fit_mask, target_ok, col_idx, alpha):
    """Fit a single quantile model pooled over `horizons` (delta target)."""
    Xp, yp, wp = [], [], []
    for h in horizons:
        sel = fit_mask & target_ok[h] & np.isfinite(delta[h]) & np.isfinite(ci)
        if sel.sum() < 100:
            continue
        Xp.append(Xall[h][sel][:, col_idx])
        yp.append(delta[h][sel])
        wp.append(np.full(int(sel.sum()), M.horizon_weight(h), np.float32))
    if not Xp:
        return None
    return train_quantile(np.vstack(Xp), np.concatenate(yp),
                          np.concatenate(wp), alpha)


def fit_quantiles(Xall, delta, ci, fit_mask, target_ok, col_idx):
    """Return {alpha: {'short': {h: model}, 'full': model}} mirroring the
    point model's per-horizon-short + shared-long structure."""
    short_h = [h for h in M.HORIZONS if h <= M.SHORT_MAX]
    out = {}
    for a in QUANTILES:
        short = {h: _fit_one(Xall, delta, ci, [h], fit_mask, target_ok, col_idx, a)
                 for h in short_h}
        full = _fit_one(Xall, delta, ci, M.HORIZONS, fit_mask, target_ok, col_idx, a)
        out[a] = {"short": short, "full": full}
    return out


def predict_quantiles(models, Xall, h, idx, col_idx, ci):
    """Predicted CI quantiles at horizon h for rows `idx`. Returns dict
    {alpha: ci_quantile_array}, monotonised across alphas."""
    preds = {}
    for a in QUANTILES:
        mdl = models[a]["short"][h] if h <= M.SHORT_MAX else models[a]["full"]
        if mdl is None:
            raise ValueError(f"no quantile model for h={h}, alpha={a} "
                             f"(insufficient training rows < cal_start)")
        d = np.clip(mdl.predict(Xall[h][idx][:, col_idx]), -400, 400)
        preds[a] = ci[idx] + d
    # enforce q10 <= q50 <= q90 row-wise (quantile crossing guard)
    stacked = np.sort(np.column_stack([preds[a] for a in QUANTILES]), axis=1)
    return {a: stacked[:, i] for i, a in enumerate(QUANTILES)}


def conformal_offset(qlo, qhi, y, coverage=NOMINAL_COVERAGE):
    """Split-conformal (CQR) offset Q so that [qlo-Q, qhi+Q] covers `coverage`.
    E_i = max(qlo - y, y - qhi); Q = ceil((n+1)(1-a))/n empirical quantile."""
    m = np.isfinite(qlo) & np.isfinite(qhi) & np.isfinite(y)
    e = np.maximum(qlo[m] - y[m], y[m] - qhi[m])
    n = e.size
    if n == 0:
        warnings.warn("empty conformal calibration set -> Q=0 (uncalibrated "
                      "intervals); widen the calibration window", stacklevel=2)
        return 0.0
    level = min(1.0, np.ceil((n + 1) * coverage) / n)
    return float(np.quantile(e, level, method="higher"))


def run(test_start, test_end, stride, leak_check=False):
    df = M.load_grid()
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float)
    test_start = pd.Timestamp(test_start, tz="UTC")
    test_end = pd.Timestamp(test_end, tz="UTC")
    cal_start = test_start - pd.Timedelta(days=CAL_DAYS)

    fit_mask = (ts < cal_start).to_numpy()          # quantile heads: < cutoff
    clim, gmean = M.build_climatology(df, fit_mask)

    print(f"[build] caching augmented horizon matrices (cutoff {cal_start.date()})...")
    Xall, colnames, base_idx, aug_idx, oracle_idx, full_idx = IMP.build_cache(
        df, clim, gmean)
    print(f"[build] features: {len(aug_idx)} (leakage-safe)")
    if leak_check:
        IMP._leak_check(df, clim, gmean, ts, ci, test_start)

    delta = {h: (pd.Series(ci).shift(-h).to_numpy() - ci).astype(np.float32)
             for h in M.HORIZONS}
    # quantile heads may only see labels whose target time < cal_start
    target_ok_fit = {h: (ts.shift(-h) < cal_start).to_numpy() for h in M.HORIZONS}

    print("[train] per-horizon quantile heads (q10/q50/q90)...")
    models = fit_quantiles(Xall, delta, ci, fit_mask, target_ok_fit, aug_idx)

    # calibration eligibility (tz-safe): origin in [cal_start, test_start) and the
    # h-step-ahead target time also < test_start (no test info leaks into Q_h).
    # Uses the same pandas Timestamp comparison as the base target_ok masks.
    target_before_test = {h: (ts.shift(-h) < test_start).to_numpy()
                          for h in M.HORIZONS}
    cal_base = (((ts >= cal_start) & (ts < test_start)).to_numpy()
                & np.isfinite(ci))
    # test origins
    test_idx = np.where((ts >= test_start) & (ts <= test_end) & np.isfinite(ci))[0]
    test_idx = test_idx[::stride]
    test_idx = test_idx[test_idx + M.MAX_H < len(df)]
    print(f"[eval] {len(test_idx)} test origins  "
          f"{test_start.date()}..{test_end.date()}  "
          f"| {int(cal_base.sum())} calibration rows ({CAL_DAYS}d)\n")

    rows = []
    for h in M.HORIZONS:
        # --- calibration set for this horizon (target strictly < test_start) ---
        c_ok = np.where(cal_base & target_before_test[h])[0]
        c_ok = c_ok[c_ok + h < len(df)]
        cq = predict_quantiles(models, Xall, h, c_ok, aug_idx, ci)
        y_cal = ci[c_ok + h]
        Q = conformal_offset(cq[0.10], cq[0.90], y_cal)

        # --- test set ---
        tq = predict_quantiles(models, Xall, h, test_idx, aug_idx, ci)
        y = ci[test_idx + h]
        lo_raw, mid, hi_raw = tq[0.10], tq[0.50], tq[0.90]
        lo_cal, hi_cal = lo_raw - Q, hi_raw + Q

        def cov(lo, hi):
            ok = np.isfinite(lo) & np.isfinite(hi) & np.isfinite(y)
            return float(np.mean((y[ok] >= lo[ok]) & (y[ok] <= hi[ok]))) * 100

        rows.append({
            "h_steps": h, "h_hours": h / 2,
            "cov_raw": cov(lo_raw, hi_raw), "cov_cqr": cov(lo_cal, hi_cal),
            "width_raw": float(np.nanmean(hi_raw - lo_raw)),
            "width_cqr": float(np.nanmean(hi_cal - lo_cal)),
            "q_offset": Q,
            "mae_q50": M.mae(mid, y),
            "mae_persist": M.mae(ci[test_idx], y),
        })
    res = pd.DataFrame(rows)

    # ---------------------------- report ----------------------------
    show = [1, 2, 4, 6, 8, 12, 16, 24, 36, 48]
    print("=" * 84)
    print(f"PROBABILISTIC MODEL — split-conformal 80% interval  |  "
          f"{test_start.date()}..{test_end.date()}  |  {len(test_idx)} origins")
    print("=" * 84)
    print(f"{'horizon':>8} | {'cov_raw%':>9} | {'cov_cqr%':>9} | "
          f"{'w_raw':>7} | {'w_cqr':>7} | {'q50 MAE':>8}")
    print("-" * 84)
    for _, r in res[res["h_steps"].isin(show)].iterrows():
        print(f"{r['h_hours']:>7g}h | {r['cov_raw']:9.1f} | {r['cov_cqr']:9.1f} | "
              f"{r['width_raw']:7.1f} | {r['width_cqr']:7.1f} | {r['mae_q50']:8.2f}")
    print("-" * 84)
    for nm, mask in [("<=1h", res["h_steps"] <= 2), ("<=6h", res["h_steps"] <= 12),
                     ("<=24h", res["h_steps"] <= 48)]:
        s = res[mask]
        print(f"  {nm:<6} cov_raw={s['cov_raw'].mean():5.1f}%  "
              f"cov_cqr={s['cov_cqr'].mean():5.1f}%  "
              f"w_cqr={s['width_cqr'].mean():6.1f}  q50 MAE={s['mae_q50'].mean():6.2f}")
    print(f"\n  nominal coverage = {NOMINAL_COVERAGE*100:.0f}%  "
          f"(target for cov_cqr%);  width in gCO2/kWh")

    out_csv = ROOT / "data" / "output" / f"shortterm_quantile_{test_start.date()}.csv"
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    res.to_csv(out_csv, index=False)
    print(f"[out] per-horizon coverage/width -> {out_csv}")

    _plot(res, test_start, test_end, len(test_idx))
    _fan_chart(models, Xall, aug_idx, ci, ts, df, test_start, test_end, stride)
    return res


def _plot(res, test_start, test_end, n):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return
    hh = res["h_hours"].to_numpy()
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5), facecolor="white")
    ax1.axhline(NOMINAL_COVERAGE * 100, color="#444", ls=":", lw=1.4,
                label=f"nominal {NOMINAL_COVERAGE*100:.0f}%")
    ax1.plot(hh, res["cov_raw"], color="#FB8C00", lw=1.6, marker="o", ms=3,
             label="raw quantile")
    ax1.plot(hh, res["cov_cqr"], color="#1565C0", lw=2.2, marker="o", ms=3,
             label="conformal (CQR)")
    ax1.set_xlabel("Hours ahead"); ax1.set_ylabel("Empirical coverage (%)")
    ax1.set_title("Interval coverage", fontweight="bold")
    ax1.set_ylim(40, 100); ax1.grid(alpha=0.25); ax1.legend(); ax1.set_xlim(0, 24)
    ax2.plot(hh, res["width_cqr"], color="#1565C0", lw=2.2, marker="o", ms=3,
             label="conformal width")
    ax2.plot(hh, res["width_raw"], color="#FB8C00", lw=1.4, ls="--",
             label="raw width")
    ax2.set_xlabel("Hours ahead"); ax2.set_ylabel("Mean interval width (gCO₂/kWh)")
    ax2.set_title("Interval width grows with horizon", fontweight="bold")
    ax2.grid(alpha=0.25); ax2.legend(); ax2.set_xlim(0, 24)
    fig.suptitle(f"Probabilistic short-term CI forecast — "
                 f"{test_start.date()}..{test_end.date()}, {n} origins (leakage-safe)",
                 fontweight="bold")
    out = ROOT / "figures" / f"v23_shortterm_quantile_{test_start.date()}.png"
    out.parent.mkdir(exist_ok=True)
    fig.savefig(out, dpi=160, bbox_inches="tight"); plt.close(fig)
    print(f"[plot] {out}")


def _fan_chart(models, Xall, col_idx, ci, ts, df, test_start, test_end, stride):
    """Fan chart for one representative origin: q10/q50/q90 band + realised CI."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return
    cand = np.where((ts >= test_start) & (ts <= test_end) & np.isfinite(ci))[0]
    cand = cand[cand + M.MAX_H < len(df)]
    if cand.size == 0:
        return
    i0 = int(cand[len(cand) // 2])     # mid-window origin
    los, mids, his, truth = [], [], [], []
    for h in M.HORIZONS:
        q = predict_quantiles(models, Xall, h, np.array([i0]), col_idx, ci)
        los.append(q[0.10][0]); mids.append(q[0.50][0]); his.append(q[0.90][0])
        truth.append(ci[i0 + h])
    hh = np.array([h / 2 for h in M.HORIZONS])
    fig, ax = plt.subplots(figsize=(11, 6), facecolor="white")
    ax.fill_between(hh, los, his, color="#1565C0", alpha=0.18,
                    label="q10–q90 band")
    ax.plot(hh, mids, color="#1565C0", lw=2.0, label="q50 (median forecast)")
    ax.plot(hh, truth, color="#E53935", lw=1.8, ls="--", label="realised CI")
    ax.axhline(ci[i0], color="#999", lw=1.0, ls=":",
               label=f"CI at T0 = {ci[i0]:.0f}")
    ax.set_xlabel("Hours ahead"); ax.set_ylabel("Carbon intensity (gCO₂/kWh)")
    ax.set_title(f"Probabilistic fan chart — origin {str(ts.iloc[i0])[:16]} "
                 f"(leakage-safe)", fontweight="bold")
    ax.grid(alpha=0.25); ax.legend(); ax.set_xlim(0, 24)
    out = ROOT / "figures" / f"v23_shortterm_fan_{test_start.date()}.png"
    out.parent.mkdir(exist_ok=True)
    fig.savefig(out, dpi=160, bbox_inches="tight"); plt.close(fig)
    print(f"[plot] {out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-start", default="2024-12-01")
    ap.add_argument("--test-end", default="2024-12-31 23:30")
    ap.add_argument("--stride", type=int, default=4)
    ap.add_argument("--leak-check", action="store_true")
    args = ap.parse_args()
    run(args.test_start, args.test_end, args.stride, leak_check=args.leak_check)


if __name__ == "__main__":
    main()
