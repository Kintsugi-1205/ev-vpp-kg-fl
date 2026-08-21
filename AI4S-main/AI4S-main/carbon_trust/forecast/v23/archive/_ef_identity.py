#!/usr/bin/env python3
"""Emission-factor identity check (physics floor for §3.1).

Validates the generation-mix identity  CI_t = Σ_i g_{i,t}·ε_i / Σ_i g_{i,t}
by fitting non-negative effective emission factors ε_i (NNLS) on the training
window and reconstructing ci_actual on the Dec-2024 test segment. The resulting
MAE is the *floor* of the explicit-physical-decomposition path (Path A): the best
any decomposition could do if it forecast the generation mix perfectly.

Reproduces the manuscript §3.1 number. Run:
    .venv/bin/python forecast/v23/_ef_identity.py
"""
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import nnls

ROOT = Path(__file__).resolve().parents[2]
CSV = ROOT / "data" / "uk_aligned" / "uk_unified_edinburgh_2022-01-01_2024-12-31.csv"
SRC = ["grid_gas_mw", "grid_coal_mw", "grid_nuclear_mw", "grid_wind_mw",
       "grid_solar_mw", "grid_hydro_mw", "grid_imports_mw", "grid_biomass_mw"]
TEST_START = pd.Timestamp("2024-12-01", tz="UTC")
TEST_END = pd.Timestamp("2024-12-31 23:30", tz="UTC")


def main() -> None:
    df = pd.read_csv(CSV)
    ts = pd.to_datetime(df["timestamp"], utc=True)
    ci = df["ci_actual"].to_numpy(float)
    tot = df["grid_total_mw"].to_numpy(float)
    share = np.column_stack([df[c].to_numpy(float) / tot for c in SRC])

    valid = np.isfinite(ci) & np.isfinite(tot) & (tot > 0) & np.isfinite(share).all(1)
    train = valid & (ts < TEST_START).to_numpy()
    test = valid & (ts >= TEST_START).to_numpy() & (ts <= TEST_END).to_numpy()

    ef, _ = nnls(share[train], ci[train])
    recon = share @ ef
    mae = float(np.mean(np.abs(recon[test] - ci[test])))
    corr = float(np.corrcoef(recon[test], ci[test])[0, 1])

    names = [s.replace("grid_", "").replace("_mw", "") for s in SRC]
    print("[EF identity] fitted effective factors (gCO2/kWh):")
    print("  " + "  ".join(f"{n}={v:.1f}" for n, v in zip(names, ef)))
    print(f"[EF identity] Dec-2024 reconstruction: "
          f"MAE={mae:.2f}  corr={corr:.3f}  (truth mean={ci[test].mean():.0f}, "
          f"n={int(test.sum())})")
    print("  => physics floor; below it, CI is ~deterministic in the generation mix.")


if __name__ == "__main__":
    main()
