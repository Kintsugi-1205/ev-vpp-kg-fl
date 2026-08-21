"""Morris global sensitivity analysis for LCA carbon intensity parameters."""
from __future__ import annotations

import numpy as np
import pandas as pd

MORRIS_PARAM_RANGES: dict = {
    'grid_loss':           (0.02, 0.08),
    'r_batt':              (0.8,  1.2),        # multiplier
    'mfg_factor':          (50.0, 74.0),        # kg CO2/kWh
    'cef_coal':            (758.0, 838.0),      # g/kWh
    'charger_eff_offset':  (-0.03, 0.03),
}

MORRIS_R: int = 10         # trajectories (Morris 1991 recommends R>=10)
MORRIS_P: int = 10         # discretisation levels
MORRIS_DELTA: float = 2.0 / 3.0


def run_morris_sensitivity(
    energy_kwh: float,
    cef_gen: float,
    cef_con: float,
) -> pd.DataFrame:
    """Morris Elementary Effects method: rank parameter contributions to uncertainty.

    Standard trajectory design (Morris 1991):
      Each trajectory starts from a random base point, perturbs all k parameters
      one at a time. R independent trajectories → R effects per parameter →
      compute mu* (mean absolute effect) and sigma (std, interaction proxy).

    Model: intensity = (grid_demand * cef + energy * mfg_amort) / energy
      where grid_demand = energy / (eff * (1 - grid_loss))
            cef = cef_con * (cef_coal_sample / cef_coal_ref)

    Returns DataFrame with columns: parameter, mu_star, sigma, rank.
    """
    param_names = list(MORRIS_PARAM_RANGES.keys())
    k = len(param_names)
    rng = np.random.default_rng(123)
    CEF_COAL_REF = 775.0

    all_effects: dict = {name: [] for name in param_names}

    def eval_intensity(params: dict) -> float:
        grid_loss = params['grid_loss']
        r_mult = params['r_batt']
        mfg = params['mfg_factor']
        cef_coal_val = params['cef_coal']
        eff_off = params['charger_eff_offset']

        eff = (0.93 + eff_off) * (1 - grid_loss)
        batt_loss_frac = 0.009 * r_mult
        grid_demand = energy_kwh * (1 + batt_loss_frac) / eff
        mfg_amort = (mfg * 1000) / (2000 * 0.9)
        cef_scaled = cef_con * (cef_coal_val / CEF_COAL_REF)
        return (grid_demand * cef_scaled + energy_kwh * mfg_amort) / energy_kwh

    for _ in range(MORRIS_R):
        base: dict = {}
        for name, (lo, hi) in MORRIS_PARAM_RANGES.items():
            level = rng.integers(0, MORRIS_P)
            base[name] = lo + (hi - lo) * level / (MORRIS_P - 1)

        perm = rng.permutation(k)
        current = dict(base)
        y_prev = eval_intensity(current)

        for j in range(k):
            param_idx = perm[j]
            name = param_names[param_idx]
            lo, hi = MORRIS_PARAM_RANGES[name]
            delta_abs = MORRIS_DELTA * (hi - lo)

            next_val = current[name] + delta_abs
            if next_val > hi:
                next_val = current[name] - delta_abs
            current[name] = next_val

            y_curr = eval_intensity(current)
            all_effects[name].append((y_curr - y_prev) / MORRIS_DELTA)
            y_prev = y_curr

    results = []
    for name in param_names:
        effects = np.array(all_effects[name])
        if len(effects) == 0:
            continue
        results.append({
            'parameter': name,
            'mu_star': round(float(np.mean(np.abs(effects))), 4),
            'sigma':   round(float(np.std(effects)), 4),
            'rank': 0,
        })

    results.sort(key=lambda x: x['mu_star'], reverse=True)
    for i, r in enumerate(results):
        r['rank'] = i + 1
    return pd.DataFrame(results)
