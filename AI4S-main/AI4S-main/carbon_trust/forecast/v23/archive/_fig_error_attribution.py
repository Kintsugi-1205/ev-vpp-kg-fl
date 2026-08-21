#!/usr/bin/env python3
"""Error-attribution waterfall: how the 6h-ahead MAE is driven down, layer by
layer. Numbers from the manuscript ablation (2024-12, 361 origins) plus the
Elexon controlled experiment (annotated as a same-window controlled delta).
English labels to avoid CJK font issues in matplotlib.
"""
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parents[2]

# (label, level after this step). 6h-ahead MAE, gCO2/kWh.
steps = [
    ("Persistence\n(naive)", 30.30, "start"),
    ("Residual backbone\n+ AR & climatology", 16.23, "drop"),
    ("+ Rich features", 15.63, "drop"),
    ("+ Per-horizon experts", 14.80, "drop"),
    ("+ Recent-bias self-correction", 14.66, "drop"),
    ("+ Wind/demand forecast\n(Elexon, controlled)", 12.69, "drop"),
]

fig, ax = plt.subplots(figsize=(12, 6.6), facecolor="white")
x = range(len(steps))
prev = None
for i, (label, level, kind) in enumerate(steps):
    if kind == "start":
        ax.bar(i, level, width=0.62, color="#9E9E9E", zorder=3)
        ax.text(i, level + 0.6, f"{level:.2f}", ha="center", fontweight="bold")
    else:
        bottom, top = level, prev
        ax.bar(i, top - bottom, width=0.62, bottom=bottom,
               color=("#2E7D32" if i < 5 else "#1565C0"), alpha=0.9, zorder=3)
        # connector
        ax.plot([i - 1 + 0.31, i + 0.31], [prev, prev], color="#777",
                lw=1, ls="--", zorder=2)
        ax.text(i, top + 0.5, f"-{prev - level:.2f}", ha="center",
                color="#B71C1C", fontsize=10, fontweight="bold")
        ax.text(i, bottom - 1.0, f"{level:.2f}", ha="center", fontsize=9,
                color="#333")
    prev = level

ax.axhline(9.41, color="#E53935", lw=1.6, ls="-.", zorder=1)
ax.text(len(steps) - 0.5, 9.41 + 0.4, "NESO@target (nowcast) = 9.41",
        ha="right", color="#E53935", fontsize=9)

ax.set_xticks(list(x))
ax.set_xticklabels([s[0] for s in steps], fontsize=9)
ax.set_ylabel("6h-ahead MAE (gCO$_2$/kWh)", fontsize=11)
ax.set_title("How short-term error is driven down — layer-by-layer attribution\n"
             "(6h horizon; 2024-12, 361 origins; Elexon step from same-window controlled experiment)",
             fontsize=12, fontweight="bold")
ax.set_ylim(0, 33)
ax.grid(axis="y", alpha=0.25)
ax.legend(handles=[
    Patch(color="#9E9E9E", label="Naive baseline"),
    Patch(color="#2E7D32", label="Within-model layers (3-yr ablation)"),
    Patch(color="#1565C0", label="Exogenous forecast (controlled)"),
], loc="upper right", fontsize=9)

out = ROOT / "figures" / "error_attribution_waterfall.png"
out.parent.mkdir(exist_ok=True)
fig.tight_layout()
fig.savefig(out, dpi=170, bbox_inches="tight")
print(f"saved {out}")
