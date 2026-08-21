#!/usr/bin/env python3
"""Stdlib-only diagnostic for clean_forecast.py issues.

Answers two questions empirically without pandas/numpy/lightgbm:
  Q1 (LEAKAGE): Is fcst_* a genuine forecast or reanalysis/observation?
       -> compare fcst_X vs NASA-actual X for overlapping weather vars.
  Q2 (SHORT-TERM): Is the short-term gap real or a Christmas/single-origin
       artifact? -> persistence vs NESO MAE by horizon, multi-origin,
       Christmas week vs annual, diurnal-climatology baseline.
"""
import csv
import math
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
CSV = ROOT / "data" / "uk_aligned" / "uk_unified_edinburgh_2022-01-01_2024-12-31.csv"


def parse_ts(s):
    s = s.strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return datetime.fromisoformat(s.split("+")[0])


def fnum(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError):
        return None


def mae(pairs):
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    if not pairs:
        return None, 0
    return sum(abs(a - b) for a, b in pairs) / len(pairs), len(pairs)


def bias(pairs):
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    if not pairs:
        return None
    return sum(a - b for a, b in pairs) / len(pairs)


def corr(pairs):
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    n = len(pairs)
    if n < 3:
        return None
    ma = sum(a for a, _ in pairs) / n
    mb = sum(b for _, b in pairs) / n
    sa = sum((a - ma) ** 2 for a, _ in pairs)
    sb = sum((b - mb) ** 2 for _, b in pairs)
    sab = sum((a - ma) * (b - mb) for a, b in pairs)
    if sa <= 0 or sb <= 0:
        return None
    return sab / math.sqrt(sa * sb)


# ---- load ----
rows = []
with open(CSV, newline="") as f:
    r = csv.DictReader(f)
    cols = r.fieldnames
    for d in r:
        rows.append(d)
n = len(rows)
print(f"Loaded {n} rows, {len(cols)} cols")

ts = [parse_ts(d["timestamp"]) for d in rows]
ci = [fnum(d.get("ci_actual")) for d in rows]
neso = [fnum(d.get("intensity_forecast")) for d in rows]

# spacing / contiguity check (index-based horizon shift correctness)
deltas = {}
for i in range(1, n):
    dt = (ts[i] - ts[i - 1]).total_seconds()
    deltas[dt] = deltas.get(dt, 0) + 1
print("\n[spacing] seconds-between-rows histogram (top 5):")
for dt, c in sorted(deltas.items(), key=lambda kv: -kv[1])[:5]:
    print(f"   {dt:>8.0f}s : {c}")
print(f"   ci_actual non-null: {sum(v is not None for v in ci)}/{n}"
      f"   NESO non-null: {sum(v is not None for v in neso)}/{n}")

# =====================================================================
# Q1: fcst_* vs actual weather (leakage / provenance)
# =====================================================================
print("\n" + "=" * 68)
print("Q1  fcst_* (Open-Meteo) vs actual weather (NASA POWER) — overlap vars")
print("=" * 68)
print("  small MAE + corr~1.0  => reanalysis-like (perfect future weather = leak)")
print("  forecast-sized error   => genuine forecast")
overlap = ["T2M", "RH2M", "PS", "WS10M", "CLOUD_AMT", "ALLSKY_SFC_SW_DWN"]
for var in overlap:
    fc = f"fcst_{var}"
    if fc not in cols or var not in cols:
        print(f"  {var:<22} (missing one side)")
        continue
    pairs = [(fnum(d.get(fc)), fnum(d.get(var))) for d in rows]
    m, k = mae(pairs)
    b = bias(pairs)
    c = corr(pairs)
    act = [fnum(d.get(var)) for d in rows if fnum(d.get(var)) is not None]
    rng = (max(act) - min(act)) if act else float("nan")
    if m is None:
        print(f"  {var:<22} no overlap")
    else:
        print(f"  {var:<22} MAE={m:8.3f}  bias={b:+8.3f}  corr={c if c is None else round(c,4):>7}"
              f"  | actual range={rng:8.2f}  rel.MAE={100*m/rng if rng else float('nan'):5.1f}%")

# =====================================================================
# Q2: persistence vs NESO vs diurnal-climatology, by horizon, multi-origin
# =====================================================================
print("\n" + "=" * 68)
print("Q2  Baselines by horizon (multi-origin over all of 2024)")
print("=" * 68)

# seasonal+hour climatology of CI, built from data BEFORE 2024 (no leak)
def get_season(m):
    if m in (12, 1, 2): return 0
    if m in (3, 4, 5): return 1
    if m in (6, 7, 8): return 2
    return 3

clim = {}  # (season,hour)->[sum,count] using rows with ts.year<2024
for i in range(n):
    if ci[i] is None or ts[i].year >= 2024:
        continue
    key = (get_season(ts[i].month), ts[i].hour)
    s, c = clim.get(key, (0.0, 0))
    clim[key] = (s + ci[i], c + 1)
clim_mean = {k: v[0] / v[1] for k, v in clim.items() if v[1] > 0}

# origins: every 30-min in 2024 up to leaving room for 168h horizon
H_STEPS = [(1, "0.5h"), (2, "1h"), (4, "2h"), (6, "3h"), (12, "6h"),
           (24, "12h"), (48, "24h"), (96, "48h"), (144, "72h"),
           (240, "120h"), (336, "168h")]

origins = [i for i in range(n) if ts[i].year == 2024 and ci[i] is not None]
print(f"  origins in 2024: {len(origins)}   (each origin forecasts all horizons)")
print(f"  {'horizon':>8} | {'persist MAE':>12} | {'clim MAE':>10} | {'NESO MAE@tgt':>12} | {'n':>7}")
print("  " + "-" * 62)
for h, name in H_STEPS:
    per_pairs, clim_pairs, neso_pairs = [], [], []
    for i in origins:
        j = i + h
        if j >= n or ci[j] is None:
            continue
        # persistence: predict ci[i]
        per_pairs.append((ci[i], ci[j]))
        # diurnal climatology for target time
        ck = clim_mean.get((get_season(ts[j].month), ts[j].hour))
        if ck is not None:
            clim_pairs.append((ck, ci[j]))
        # NESO published forecast AT target time (lead-agnostic; reference only)
        if neso[j] is not None:
            neso_pairs.append((neso[j], ci[j]))
    pm, _ = mae(per_pairs)
    cm, _ = mae(clim_pairs)
    nm, nk = mae(neso_pairs)
    def fmt(x): return f"{x:12.2f}" if x is not None else f"{'—':>12}"
    print(f"  {name:>8} | {fmt(pm)} | {(f'{cm:10.2f}' if cm is not None else '—'):>10} |"
          f" {fmt(nm)} | {nk:7d}")
print("  note: NESO MAE@tgt = |intensity_forecast[target] - ci_actual[target]|,")
print("        i.e. NESO's published forecast for that timestamp (lead unknown,")
print("        NOT a fixed-lead 7-day-ahead forecast). Reference baseline only.")

# =====================================================================
# Q3: Christmas-week confound
# =====================================================================
print("\n" + "=" * 68)
print("Q3  Christmas test week (2024-12-25..12-31) vs rest of 2024")
print("=" * 68)

def in_xmas(t):
    return t.year == 2024 and t.month == 12 and 25 <= t.day <= 31

def stats(idxs):
    vals = [ci[i] for i in idxs if ci[i] is not None]
    if not vals:
        return None
    mu = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - mu) ** 2 for v in vals) / len(vals))
    return mu, sd, min(vals), max(vals), len(vals)

xmas_idx = [i for i in range(n) if in_xmas(ts[i])]
y2024_idx = [i for i in range(n) if ts[i].year == 2024 and not in_xmas(ts[i])]
dec2024_idx = [i for i in range(n) if ts[i].year == 2024 and ts[i].month == 12 and not in_xmas(ts[i])]
for label, idxs in [("Xmas wk 12/25-31", xmas_idx),
                    ("Dec24 (excl xmas)", dec2024_idx),
                    ("2024 (excl xmas)", y2024_idx)]:
    s = stats(idxs)
    if s:
        print(f"  {label:<20} CI mean={s[0]:6.1f}  std={s[1]:5.1f}  "
              f"min={s[2]:5.1f} max={s[3]:6.1f}  n={s[4]}")

# 1-step persistence + NESO error inside xmas vs rest of 2024
def err_window(idxs, h):
    per, ne = [], []
    iset = set(range(n))
    for i in idxs:
        j = i + h
        if j >= n or ci[i] is None or ci[j] is None:
            continue
        per.append((ci[i], ci[j]))
        if neso[j] is not None:
            ne.append((neso[j], ci[j]))
    return mae(per)[0], mae(ne)[0]

print("\n  short-horizon error: Xmas week vs rest-of-2024 (persistence & NESO@tgt)")
for h, name in [(1, "0.5h"), (2, "1h"), (12, "6h"), (48, "24h")]:
    xp, xn = err_window(xmas_idx, h)
    rp, rn = err_window(y2024_idx, h)
    def f(x): return f"{x:6.2f}" if x is not None else "  —  "
    print(f"   h={name:>4}  persist[xmas]={f(xp)} persist[rest]={f(rp)} | "
          f"NESO[xmas]={f(xn)} NESO[rest]={f(rn)}")

# =====================================================================
# Q4: untrained sub-hourly horizons (confirm from CI autocorr of ODD steps)
# =====================================================================
print("\n" + "=" * 68)
print("Q4  Half-hour (odd-step) dynamics that clean_forecast never trains on")
print("=" * 68)
# clean_forecast trains TRAIN_H_STEPS starting at 2 (even); odd steps untrained.
for h, name in [(1, "0.5h (UNtrained)"), (2, "1h (trained)"),
                (3, "1.5h (UNtrained)"), (4, "2h (trained)")]:
    per = []
    for i in origins:
        j = i + h
        if j < n and ci[i] is not None and ci[j] is not None:
            per.append((ci[i], ci[j]))
    m, k = mae(per)
    print(f"   delta over {name:<18} persistence MAE={m:6.2f}  n={k}")
print("  -> clean_forecast's HORIZONS=range(1,337) predicts these odd steps,")
print("     but TRAIN_H_STEPS only has even steps in 1-24h => odd-step deltas")
print("     are extrapolated, never directly learned.")

print("\nDONE.")
