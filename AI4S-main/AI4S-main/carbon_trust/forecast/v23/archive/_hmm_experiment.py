#!/usr/bin/env python3
"""Test the 'Markov latent-space' idea cheaply, without replacing the model.

A Gaussian HMM is fit on backward regime features (CI level/dynamics, wind share,
net demand). We CAUSALLY forward-filter the latent state (forward algorithm uses
only <=t -> no leakage), then propagate it h steps with the Markov transition
matrix A^h to get the HMM's OWN CI forecast for T0+h. We then compare:
  (1) HMM standalone forecast,
  (2) learned-mapping GBT WITHOUT HMM features,
  (3) GBT + HMM features (filtered-state forecast injected),
on the same 2-24h benchmark (2024-12, full 3-yr training).
"""
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.special import logsumexp
from hmmlearn.hmm import GaussianHMM

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location(
    "cfimp", Path(__file__).resolve().parent / "clean_forecast_st_improve.py")
I = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(I)
M = I.M

TEST_START = pd.Timestamp("2024-12-01", tz="UTC")
TEST_END = pd.Timestamp("2024-12-31 23:30", tz="UTC")
K_STATES = 6
WINDOWS = [("2024-03-01", "2024-03-31 23:30"),
           ("2024-06-01", "2024-06-30 23:30"),
           ("2024-09-01", "2024-09-30 23:30"),
           ("2024-12-01", "2024-12-31 23:30")]


def forward_filter(framelogprob, log_start, log_trans):
    """Causal filtered posteriors alpha_t (uses only observations <= t)."""
    T, K = framelogprob.shape
    alpha = np.zeros((T, K))
    cur = log_start + framelogprob[0]
    cur -= logsumexp(cur); alpha[0] = np.exp(cur)
    for t in range(1, T):
        cur = logsumexp(cur[:, None] + log_trans, axis=0) + framelogprob[t]
        cur -= logsumexp(cur); alpha[t] = np.exp(cur)
    return alpha


def run_window(df, ts, ci, ci_s, neso, R, mask_train_fn, test_start, test_end):
    train = (ts < test_start).to_numpy()
    mu = np.nanmean(R[train], 0); sd = np.nanstd(R[train], 0); sd[sd == 0] = 1
    Rstd = (np.where(np.isfinite(R), R, mu) - mu) / sd
    hmm = GaussianHMM(n_components=K_STATES, covariance_type="diag",
                      n_iter=50, random_state=42)
    hmm.fit(Rstd[train])
    regime_ci = hmm.means_[:, 0] * sd[0] + mu[0]
    A = hmm.transmat_
    flp = hmm._compute_log_likelihood(Rstd)
    alpha = forward_filter(flp, np.log(hmm.startprob_ + 1e-12), np.log(A + 1e-12))

    clim, gmean = M.build_climatology(df, train)
    Xall, colnames, base_idx, aug_idx, oracle_idx, full_idx = I.build_cache(df, clim, gmean)
    n_base = len(colnames)
    Ah = np.eye(K_STATES); hmm_ci = {}
    for h in M.HORIZONS:
        Ah = Ah @ A
        hmm_ci[h] = alpha @ Ah @ regime_ci
        Xall[h] = np.hstack([Xall[h], hmm_ci[h].reshape(-1, 1).astype(np.float32),
                             (hmm_ci[h] - ci).reshape(-1, 1).astype(np.float32)])
    hmm_idx = np.array([n_base, n_base + 1]); aug_plus = np.concatenate([aug_idx, hmm_idx])

    delta = {h: (ci_s.shift(-h).to_numpy() - ci).astype(np.float32) for h in M.HORIZONS}
    target_ok = {h: (ts.shift(-h) < test_start).to_numpy() for h in M.HORIZONS}
    origins = np.where((ts >= test_start) & (ts <= test_end) & np.isfinite(ci))[0][::4]
    origins = origins[origins + M.MAX_H < len(df)]
    hol, low = I._is_holiday(ts); stable = 1.0 - np.clip(hol + low, 0, 1)[origins]

    a = I.evaluate("gbt", Xall, delta, ci, neso, None, ts, origins, train,
                   target_ok, aug_idx, True, "robust", 144, stable).set_index("h_steps")
    b = I.evaluate("gbt+hmm", Xall, delta, ci, neso, None, ts, origins, train,
                   target_ok, aug_plus, True, "robust", 144, stable).set_index("h_steps")

    def mae(x, y):
        m = np.isfinite(x) & np.isfinite(y); return float(np.mean(np.abs(x[m]-y[m]))) if m.any() else np.nan
    bh = bg = bp = bs = bn = 0.0; cnt = 0
    for h in M.HORIZONS:
        if 4 <= h <= 48:
            bh += mae(hmm_ci[h][origins], ci[origins + h]); bg += a.loc[h, "mae"]
            bp += b.loc[h, "mae"]; bs += a.loc[h, "mae_persist"]; bn += a.loc[h, "mae_neso"]; cnt += 1
    return dict(n=len(origins), hmm=bh/cnt, gbt=bg/cnt, gbt_hmm=bp/cnt, persist=bs/cnt, neso=bn/cnt)


def main():
    df = M.load_grid()
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float)
    neso = df["intensity_forecast"].to_numpy(float)
    ci_s = pd.Series(ci)
    wind = df["grid_wind_mw"].to_numpy(float); tot = df["grid_total_mw"].to_numpy(float)
    sol = df["grid_solar_mw"].to_numpy(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        wshare = np.where(tot > 0, wind / tot, np.nan)
        netdem = np.where(tot > 0, (tot - wind - sol) / tot, np.nan)
    R = np.column_stack([ci, (ci_s - ci_s.shift(2)).to_numpy(),
                         ci_s.rolling(48, min_periods=24).mean().to_numpy(),
                         ci_s.rolling(48, min_periods=24).std().to_numpy(), wshare, netdem])

    print(f"MARKOV LATENT-SPACE TEST on full data (4 seasonal windows, K={K_STATES})")
    rows = []
    for tsd, ted in WINDOWS:
        print(f"\n[window {tsd[:7]}] fitting + evaluating ...")
        r = run_window(df, ts, ci, ci_s, neso, R, None,
                       pd.Timestamp(tsd, tz="UTC"), pd.Timestamp(ted, tz="UTC"))
        r["win"] = tsd[:7]; rows.append(r)
        print(f"  2-24h mean:  HMM={r['hmm']:.2f}  GBT={r['gbt']:.2f}  GBT+HMM={r['gbt_hmm']:.2f}  "
              f"persist={r['persist']:.2f}  NESO={r['neso']:.2f}  (Δ={r['gbt_hmm']-r['gbt']:+.2f})")

    print("\n" + "=" * 78)
    print("SUMMARY — 2-24h mean MAE (gCO2/kWh) across seasons")
    print("=" * 78)
    print(f"{'window':>9} | {'HMM alone':>9} | {'GBT':>8} | {'GBT+HMM':>8} | {'Δ(hmm)':>7} | {'persist':>8} | {'NESO':>7}")
    print("-" * 78)
    for r in rows:
        print(f"{r['win']:>9} | {r['hmm']:9.2f} | {r['gbt']:8.2f} | {r['gbt_hmm']:8.2f} | "
              f"{r['gbt_hmm']-r['gbt']:+7.2f} | {r['persist']:8.2f} | {r['neso']:7.2f}")
    print("-" * 78)
    n = len(rows)
    print(f"{'MEAN':>9} | {sum(r['hmm'] for r in rows)/n:9.2f} | {sum(r['gbt'] for r in rows)/n:8.2f} | "
          f"{sum(r['gbt_hmm'] for r in rows)/n:8.2f} | {sum(r['gbt_hmm']-r['gbt'] for r in rows)/n:+7.2f} | "
          f"{sum(r['persist'] for r in rows)/n:8.2f} | {sum(r['neso'] for r in rows)/n:7.2f}")


if __name__ == "__main__":
    main()

