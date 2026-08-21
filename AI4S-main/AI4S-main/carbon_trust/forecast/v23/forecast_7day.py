#!/usr/bin/env python3
"""7-day, half-hourly carbon-intensity forecast from a single origin T0, using
the current best algorithm (learned mapping: per-horizon experts for <=6h + a
horizon-conditioned model beyond, augmented renewable/demand/weather forecast
features, holiday-gated recent-bias self-correction). Reports MAE by important
periods: by forecast horizon, and by time-of-day band (overnight valley / morning
/ midday / evening peak / night) — the bands that matter for low-carbon charging.

Strictly leakage-safe: trains on data < T0; future inputs are forecasts only.
"""
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location(
    "cfimp", Path(__file__).resolve().parent / "clean_forecast_st_improve.py")
I = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(I)
M = I.M

T0 = pd.Timestamp("2024-12-24 00:00:00", tz="UTC")   # +7d ends within data
H_ALL = list(range(1, 337))                            # 336 half-hour steps = 7d
SHORT_H = list(range(1, 13))                           # <=6h per-horizon experts
TRAIN_FULL_H = (list(range(2, 49, 2)) + list(range(52, 146, 4)) +
                list(range(148, 337, 8)))              # horizons for the long model
BIAS_WIN = 672                                         # 14d recent window for bias


def mae(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    return float(np.mean(np.abs(a[m] - b[m]))) if m.any() else np.nan


def main():
    df = M.load_grid()
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float)
    ci_s = pd.Series(ci)
    neso = df["intensity_forecast"].to_numpy(float)
    T0_idx = int(np.where(ts == T0)[0][0])
    train = (ts < T0).to_numpy()
    print(f"[7day] origin T0={T0}  (train rows={train.sum()})")

    clim, gmean = M.build_climatology(df, train)
    t_feat, clim_T, _ = M.build_T_locked(df, clim, gmean)
    df_fut = M.make_future_only(df)
    fcst_at_T = {c: df_fut[c].to_numpy(float) for c in M.FCST_DELTA_COLS if c in df_fut.columns}
    ex_T, slope1h, slope3h, windpowT = I.extra_T_locked(df)

    def build_combined(h):
        return pd.concat(
            [t_feat, M.build_target(df_fut, h, clim, gmean, clim_T, fcst_at_T),
             ex_T, I.extra_target(df_fut, df, h, slope1h, slope3h, windpowT)],
            axis=1).to_numpy(np.float32)

    target_before_T0 = {h: (ts.shift(-h) < T0).to_numpy() for h in H_ALL}

    def fit(horizons):
        Xs, ys, ws = [], [], []
        for h in horizons:
            comb = build_combined(h)
            d = ci_s.shift(-h).to_numpy() - ci
            sel = train & target_before_T0[h] & np.isfinite(d) & np.isfinite(ci)
            if sel.sum() < 100:
                continue
            Xs.append(comb[sel]); ys.append(d[sel].astype(np.float32))
            ws.append(np.full(int(sel.sum()), M.horizon_weight(h), np.float32))
        return M.train_model(np.vstack(Xs), np.concatenate(ys), np.concatenate(ws))

    print("[train] per-horizon experts (<=6h) + long horizon-conditioned model...")
    model_short = {h: fit([h]) for h in SHORT_H}
    model_full = fit(TRAIN_FULL_H)

    # holiday gate for bias correction
    hol, low = I._is_holiday(ts)
    stable_T0 = 1.0 - float(np.clip(hol[T0_idx] + low[T0_idx], 0, 1))

    print("[predict] 336 half-hour steps from T0 + recent-bias self-correction...")
    pred, actual, neso_f, persist_f, tstamp = [], [], [], [], []
    ci_T0 = ci[T0_idx]
    lo = max(0, T0_idx - BIAS_WIN)
    for h in H_ALL:
        comb = build_combined(h)
        mdl = model_short[h] if h in model_short else model_full
        d_full = np.clip(mdl.predict(comb), -400, 400)
        pred_full = ci + d_full
        # recent bias from fully-observed origins j in [T0-win, T0-h]
        resid = pred_full - ci_s.shift(-h).to_numpy()
        seg = resid[lo:T0_idx - h + 1]
        seg = seg[np.isfinite(seg)]
        bias = 0.6 * np.median(seg) * stable_T0 if seg.size >= 5 else 0.0
        pred.append(pred_full[T0_idx] - bias)
        actual.append(ci[T0_idx + h]); neso_f.append(neso[T0_idx + h])
        persist_f.append(ci_T0)
        tstamp.append(ts.iloc[T0_idx + h])
    pred = np.array(pred); actual = np.array(actual)
    neso_f = np.array(neso_f); persist_f = np.array(persist_f)
    tstamp = pd.to_datetime(pd.Series(tstamp))

    # ── report: MAE by forecast horizon (cumulative) ──
    print("\n" + "=" * 60)
    print(f"7-DAY HALF-HOURLY FORECAST  |  origin {T0:%Y-%m-%d %H:%M}")
    print("=" * 60)
    print(f"{'horizon':>8} | {'MODEL':>7} | {'persist':>8} | {'NESO':>7}")
    print("-" * 60)
    for hh, lbl in [(6, "6h"), (12, "12h"), (24, "1d"), (48, "2d"),
                    (72, "3d"), (120, "5d"), (168, "7d")]:
        k = hh * 2
        print(f"{lbl:>8} | {mae(pred[:k], actual[:k]):7.2f} | "
              f"{mae(persist_f[:k], actual[:k]):8.2f} | {mae(neso_f[:k], actual[:k]):7.2f}")

    # ── report: MAE by time-of-day band (over the 7 days) ──
    hourf = tstamp.dt.hour.to_numpy() + tstamp.dt.minute.to_numpy() / 60.0
    bands = [("谷时 overnight valley 00-06", (hourf >= 0) & (hourf < 6)),
             ("早 morning 06-12", (hourf >= 6) & (hourf < 12)),
             ("午 midday 12-16", (hourf >= 12) & (hourf < 16)),
             ("晚高峰 evening peak 16-21", (hourf >= 16) & (hourf < 21)),
             ("夜 night 21-24", (hourf >= 21) & (hourf < 24))]
    print("-" * 60)
    print("MAE by time-of-day band (all 7 days):")
    print(f"{'band':<30} | {'n':>4} | {'MODEL':>7} | {'NESO':>7} | {'avg CI':>7}")
    for name, msk in bands:
        print(f"{name:<30} | {msk.sum():>4} | {mae(pred[msk], actual[msk]):7.2f} | "
              f"{mae(neso_f[msk], actual[msk]):7.2f} | {np.nanmean(actual[msk]):7.1f}")
    print("-" * 60)
    print(f"{'OVERALL 7d':<30} | {len(pred):>4} | {mae(pred, actual):7.2f} | "
          f"{mae(neso_f, actual):7.2f} | {np.nanmean(actual):7.1f}")

    # save the half-hourly forecast to CSV
    out = pd.DataFrame({"timestamp": tstamp.values, "horizon_h": np.arange(1, len(pred)+1)/2,
                        "pred": pred, "actual": actual, "neso": neso_f, "persistence": persist_f})
    csv = ROOT / "data" / "output" / f"forecast_7day_{T0:%Y-%m-%d}.csv"
    csv.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(csv, index=False)
    print(f"\n[out] half-hourly 7-day forecast -> {csv}")
    _plot(tstamp, pred, actual, neso_f, bands, T0)


def _plot(tstamp, pred, actual, neso_f, bands, T0):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.dates import DateFormatter, DayLocator
    except Exception:
        return
    fig, ax = plt.subplots(figsize=(16, 6.5), facecolor="white")
    ax.plot(tstamp, actual, color="#1a1a1a", lw=1.8, label="Actual CI", zorder=5)
    ax.plot(tstamp, pred, color="#1565C0", lw=1.5, label="Model (7-day, 30-min)", zorder=4)
    ax.plot(tstamp, neso_f, color="#E53935", lw=1.0, ls="--", alpha=0.7,
            label="NESO@target (nowcast)", zorder=3)
    # shade evening-peak bands
    hourf = tstamp.dt.hour + tstamp.dt.minute / 60.0
    ax.fill_between(tstamp, 0, 1, where=((hourf >= 16) & (hourf < 21)),
                    transform=ax.get_xaxis_transform(), color="#E53935", alpha=0.05, zorder=0)
    ax.set_ylabel("Carbon Intensity (gCO₂/kWh)")
    ax.set_title(f"7-day half-hourly carbon-intensity forecast — origin {T0:%Y-%m-%d %H:%M}\n"
                 f"7d MAE: model {np.mean(np.abs(pred-actual)):.1f} vs NESO "
                 f"{np.nanmean(np.abs(neso_f-actual)):.1f} gCO₂/kWh "
                 f"(red shading = evening peak 16-21h)", fontweight="bold")
    ax.legend(loc="upper right"); ax.grid(alpha=0.2)
    ax.xaxis.set_major_locator(DayLocator()); ax.xaxis.set_major_formatter(DateFormatter("%m/%d"))
    out = ROOT / "figures" / f"forecast_7day_{T0:%Y-%m-%d}.png"
    out.parent.mkdir(exist_ok=True)
    fig.savefig(out, dpi=160, bbox_inches="tight"); plt.close(fig)
    print(f"[plot] {out}")


if __name__ == "__main__":
    main()
