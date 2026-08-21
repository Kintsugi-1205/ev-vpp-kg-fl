#!/usr/bin/env python3
"""Plot 4-season 7-day forecast comparison: V2-model vs NESO vs Actual.

Usage:
    .venv/bin/python forecast/v23/_plot_4seasons.py
"""
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.gridspec import GridSpec

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "data" / "output"
FIG_DIR = ROOT / "figures"
FIG_DIR.mkdir(exist_ok=True)

SEASONS = [
    ("Spring", "2024-03-15", "#4CAF50"),
    ("Summer", "2024-06-10", "#FF9800"),
    ("Autumn", "2024-09-15", "#8B4513"),
    ("Winter", "2024-12-24", "#2196F3"),
]

# ── load CSVs ─────────────────────────────────────────────────────────────────
dfs = {}
for season, t0, _ in SEASONS:
    csv = OUT_DIR / f"v2-batch_{t0}.csv"
    if not csv.exists():
        raise FileNotFoundError(f"Missing: {csv}")
    df = pd.read_csv(csv, parse_dates=["timestamp"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    dfs[season] = df

# ── figure layout: 2×2 + shared legend ────────────────────────────────────────
fig = plt.figure(figsize=(18, 12), facecolor="#0F0F1A")
fig.patch.set_facecolor("#0F0F1A")

gs = GridSpec(3, 2, figure=fig,
              height_ratios=[1, 1, 0.08],
              hspace=0.38, wspace=0.12,
              left=0.06, right=0.97, top=0.91, bottom=0.05)

axes = [fig.add_subplot(gs[r, c]) for r in range(2) for c in range(2)]

for ax, (season, t0, color) in zip(axes, SEASONS):
    df = dfs[season]
    ts = df["timestamp"]
    pred = df["pred"].values
    actual = df["actual"].values
    neso = df["neso"].values

    mae_model = np.nanmean(np.abs(pred - actual))
    mae_neso  = np.nanmean(np.abs(neso  - actual))
    mae_7d_model = np.nanmean(np.abs(pred - actual))

    # actual — white solid
    ax.plot(ts, actual, color="white",    lw=1.4, alpha=0.9,  label=f"Actual")
    # NESO  — dashed amber
    ax.plot(ts, neso,   color="#FFC107",  lw=1.2, alpha=0.75, ls="--", label=f"NESO forecast")
    # model — colored solid
    ax.plot(ts, pred,   color=color,      lw=1.5, alpha=0.95, label=f"V2 model")

    # shaded error band: ±20 g/kWh for visual context (not CI)
    ax.fill_between(ts, pred - 20, pred + 20, color=color, alpha=0.10)

    # vertical day markers
    t0_ts = pd.Timestamp(t0, tz="UTC")
    for d in range(1, 8):
        ax.axvline(t0_ts + pd.Timedelta(days=d), color="white",
                   alpha=0.12, lw=0.6, ls=":")

    # styling
    ax.set_facecolor("#1A1A2E")
    for spine in ax.spines.values():
        spine.set_color("#333355")
    ax.tick_params(colors="#AAAACC", labelsize=8)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d"))
    ax.xaxis.set_major_locator(mdates.DayLocator(interval=1, tz="UTC"))
    plt.setp(ax.get_xticklabels(), rotation=30, ha="right")

    ax.set_title(
        f"{season}  (T0 {t0})\n"
        f"V2 MAE={mae_model:.1f}  |  NESO MAE={mae_neso:.1f}  g/kWh",
        color="white", fontsize=10, fontweight="bold", pad=6
    )
    ax.set_ylabel("Carbon Intensity (gCO₂/kWh)", color="#AAAACC", fontsize=8)
    ax.set_xlabel("Date (UTC)", color="#AAAACC", fontsize=8)

    # y-axis range headroom (ignore NaN)
    all_vals = np.concatenate([actual, pred, neso])
    finite = all_vals[np.isfinite(all_vals)]
    if len(finite):
        ax.set_ylim(finite.min() - 15, finite.max() + 15)

# ── shared legend in bottom row ───────────────────────────────────────────────
leg_ax = fig.add_subplot(gs[2, :])
leg_ax.set_visible(False)
handles = [
    plt.Line2D([0], [0], color="white",   lw=2,   label="Actual CI"),
    plt.Line2D([0], [0], color="#FFC107", lw=1.5, ls="--", label="NESO Forecast"),
    plt.Line2D([0], [0], color="#4CAF50", lw=2,   label="V2 Model (Spring)"),
    plt.Line2D([0], [0], color="#FF9800", lw=2,   label="V2 Model (Summer)"),
    plt.Line2D([0], [0], color="#8B4513", lw=2,   label="V2 Model (Autumn)"),
    plt.Line2D([0], [0], color="#2196F3", lw=2,   label="V2 Model (Winter)"),
]
fig.legend(handles=handles, loc="lower center",
           ncol=6, frameon=False,
           labelcolor="white", fontsize=9,
           bbox_to_anchor=(0.5, 0.01))

# ── super title ───────────────────────────────────────────────────────────────
fig.suptitle(
    "UK Grid Carbon Intensity — 7-Day Forecast  ×  4 Seasons  (2024)\n"
    "V2 Leakage-Safe Model  vs  NESO Forecast  vs  Actual",
    color="white", fontsize=13, fontweight="bold", y=0.97
)

out_path = FIG_DIR / "forecast_4seasons_2024.png"
fig.savefig(out_path, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
print(f"[saved] {out_path}")
plt.close(fig)
