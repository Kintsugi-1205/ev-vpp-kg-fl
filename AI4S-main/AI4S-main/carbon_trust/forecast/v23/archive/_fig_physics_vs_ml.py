#!/usr/bin/env python3
"""Central comparison figure: predicting carbon intensity from renewable/demand
forecasts via two paths — explicit physical decomposition vs learned mapping —
against the emission-factor identity floor, persistence, and NESO.

Values are measured (2024-12, 361 origins): identity floor from the actual-mix
reconstruction; physics from physics_forecast.py; ML from clean_forecast_st_improve
final; persistence/NESO from the same eval.
"""
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]

h = np.array([2, 4, 6, 12, 18, 24])
identity = np.array([6.5, 6.5, 6.5, 6.5, 6.5, 6.5])          # perfect-mix EF identity floor
physics  = np.array([30.3, 30.5, 30.2, 29.6, 29.1, 35.5])    # explicit decomposition forecast
ml       = np.array([8.2, 12.1, 14.7, 19.1, 20.9, 22.8])     # learned mapping (our model)
persist  = np.array([13.5, 23.2, 30.3, 41.4, 44.5, 44.7])
neso     = np.array([9.4, 9.4, 9.4, 9.4, 9.4, 9.3])

fig, ax = plt.subplots(figsize=(11, 6.4), facecolor="white")
ax.plot(h, persist, color="#9E9E9E", lw=1.4, ls="--", marker="s", ms=4, label="Persistence (naive)")
ax.plot(h, physics, color="#8E24AA", lw=2.0, marker="^", ms=5, label="Path A: explicit physical decomposition")
ax.plot(h, ml, color="#1565C0", lw=2.4, marker="o", ms=5, label="Path B: learned mapping (ours)")
ax.plot(h, neso, color="#E53935", lw=1.8, ls="-.", label="NESO@target (nowcast)")
ax.plot(h, identity, color="#2E7D32", lw=1.6, ls=":", label="EF-identity floor (perfect mix)")
ax.fill_between(h, identity, ml, color="#1565C0", alpha=0.06)

ax.annotate("learned mapping is robust\n(renewable/demand forecasts → carbon)",
            xy=(12, 19.1), xytext=(13, 11), fontsize=9, color="#0D47A1",
            arrowprops=dict(arrowstyle="->", color="#0D47A1"))
ax.annotate("decomposition amplifies\ncomponent errors",
            xy=(6, 30.2), xytext=(6.5, 36), fontsize=9, color="#6A1B9A",
            arrowprops=dict(arrowstyle="->", color="#6A1B9A"))

ax.set_xlabel("Forecast horizon (hours ahead)", fontsize=11)
ax.set_ylabel("MAE (gCO$_2$/kWh)", fontsize=11)
ax.set_title("Predicting carbon intensity from renewable & demand forecasts:\n"
             "explicit physical decomposition vs learned mapping (2024-12, 361 origins)",
             fontsize=12.5, fontweight="bold")
ax.set_xticks(h); ax.set_xlim(2, 24); ax.set_ylim(0, 48)
ax.grid(alpha=0.25); ax.legend(fontsize=9, loc="upper left")

out = ROOT / "figures" / "physics_vs_ml.png"
out.parent.mkdir(exist_ok=True)
fig.tight_layout(); fig.savefig(out, dpi=170, bbox_inches="tight")
print(f"saved {out}")
