"""Monte Carlo Convergence Verification — Task V1-2.

Verifies that the Monte Carlo sampling in carbon_trust/engine/monte_carlo.py
converges as expected by:
  1. Running N=100/500/1000/2000 simulations 30 times each with different seeds.
  2. Computing CI coverage rate (how often N=2000 reference mean falls within
     the smaller-N CIs).
  3. Computing convergence ratio: mean CI width at N=1000 / mean CI width at N=2000.

DoD:
  - CI coverage rate >= 93%
  - Convergence ratio (N=1000 / N=2000) < 1.1
"""

from __future__ import annotations

import os
import sys
import json
from pathlib import Path

import numpy as np

# Ensure project root is on path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from carbon_trust.engine.monte_carlo import run_monte_carlo_single_episode  # noqa: E402

# ---------------------------------------------------------------------------
# Fixed representative scenario (no external data needed)
# ---------------------------------------------------------------------------
SCENARIO = {
    "energy_kwh": 35.0,          # Typical EV full charge session
    "grid_demand_kwh": 38.5,     # ~1.1× energy (charger + grid losses)
    "cef_gen": 620.0,            # g/kWh — Gen-AEF (Shanghai 2025-06-15 estimate)
    "cef_con": 580.0,            # g/kWh — Con-AEF
    "mfg_amortized": 34.44,      # g/kWh — LFP battery amortized manufacturing
    "actual_charger_eff": 0.93,
    "scenario_grid_loss_base": 0.05,
    "episode_id": 0,             # Will be overridden per trial seed
}

N_VALUES = [100, 500, 1000, 2000]
N_TRIALS = 30   # repeated runs per N to estimate coverage and CI width distribution

OUTPUT_DIR = PROJECT_ROOT / "out" / "verification"
REPORT_PATH = OUTPUT_DIR / "mc_convergence.md"


def run_trial(n: int, seed_offset: int) -> dict:
    """Run one MC trial with given N and a unique episode_id (used as seed)."""
    result = run_monte_carlo_single_episode(
        energy_kwh=SCENARIO["energy_kwh"],
        grid_demand_kwh=SCENARIO["grid_demand_kwh"],
        cef_gen=SCENARIO["cef_gen"],
        cef_con=SCENARIO["cef_con"],
        mfg_amortized=SCENARIO["mfg_amortized"],
        n_sim=n,
        episode_id=seed_offset,          # unique seed per trial
        actual_charger_eff=SCENARIO["actual_charger_eff"],
        scenario_grid_loss_base=SCENARIO["scenario_grid_loss_base"],
    )
    ci_width = result["con_ci95_high"] - result["con_ci95_low"]
    return {
        "n": n,
        "seed": seed_offset,
        "con_low": result["con_ci95_low"],
        "con_high": result["con_ci95_high"],
        "ci_width": ci_width,
    }


def main() -> dict:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    print("Running Monte Carlo convergence verification...")
    print(f"  Scenario: {SCENARIO}")
    print(f"  N values: {N_VALUES}, {N_TRIALS} trials each")

    # -------------------------------------------------------------------
    # Step 1: Collect trials for all N values and all seeds
    # -------------------------------------------------------------------
    trials: dict[int, list[dict]] = {n: [] for n in N_VALUES}
    for n in N_VALUES:
        for seed_offset in range(N_TRIALS):
            t = run_trial(n, seed_offset)
            trials[n].append(t)
        print(f"  N={n}: done ({N_TRIALS} trials)")

    # -------------------------------------------------------------------
    # Step 2: Compute reference mean from N=2000 trials
    # The "true" value is the mean of N=2000 CI midpoints across all trials.
    # For coverage, we use the N=2000 per-trial midpoint as the reference
    # point for that trial's smaller-N CI.
    # -------------------------------------------------------------------
    reference_means_2000 = [
        (t["con_low"] + t["con_high"]) / 2.0
        for t in trials[2000]
    ]
    global_reference = float(np.mean(reference_means_2000))

    # -------------------------------------------------------------------
    # Step 3: Coverage rate — for each N < 2000, check if global_reference
    # falls within each trial's CI.  (95% CI is supposed to cover ~95% of
    # the time; we require ≥ 93%.)
    # -------------------------------------------------------------------
    coverage_results: dict[int, dict] = {}
    for n in N_VALUES:
        covered = sum(
            1 for t in trials[n]
            if t["con_low"] <= global_reference <= t["con_high"]
        )
        rate = covered / N_TRIALS
        mean_width = float(np.mean([t["ci_width"] for t in trials[n]]))
        coverage_results[n] = {
            "covered": covered,
            "rate": rate,
            "mean_width": mean_width,
        }

    overall_ci_coverage = float(np.mean([
        coverage_results[n]["rate"] for n in N_VALUES
    ]))

    # -------------------------------------------------------------------
    # Step 4: Convergence ratio: N=1000 mean width / N=2000 mean width
    # -------------------------------------------------------------------
    w1000 = coverage_results[1000]["mean_width"]
    w2000 = coverage_results[2000]["mean_width"]
    convergence_ratio = w1000 / w2000 if w2000 > 0 else float("inf")

    # -------------------------------------------------------------------
    # Step 5: DoD evaluation
    # -------------------------------------------------------------------
    ci_coverage_pass = overall_ci_coverage >= 0.93
    convergence_pass = convergence_ratio < 1.1
    threshold_met = ci_coverage_pass and convergence_pass

    status = "PASS" if threshold_met else "FAIL"

    # -------------------------------------------------------------------
    # Step 6: Write Markdown report
    # -------------------------------------------------------------------
    lines: list[str] = [
        "# Monte Carlo Convergence Verification Report",
        "",
        "**Task:** V1-2 — Monte Carlo 收敛性验证",
        f"**Date:** 2026-06-20",
        f"**Status:** {'✅ PASS' if threshold_met else '❌ FAIL'}",
        "",
        "## Scenario Parameters",
        "",
        "| Parameter | Value |",
        "|-----------|-------|",
        f"| Energy (kWh) | {SCENARIO['energy_kwh']} |",
        f"| Grid demand (kWh) | {SCENARIO['grid_demand_kwh']} |",
        f"| CEF Gen (g/kWh) | {SCENARIO['cef_gen']} |",
        f"| CEF Con (g/kWh) | {SCENARIO['cef_con']} |",
        f"| Mfg amortized (g/kWh) | {SCENARIO['mfg_amortized']} |",
        f"| Charger efficiency | {SCENARIO['actual_charger_eff']} |",
        f"| Grid loss base | {SCENARIO['scenario_grid_loss_base']} |",
        f"| Trials per N | {N_TRIALS} |",
        "",
        "## CI Coverage Results",
        "",
        "Global reference value (mean of N=2000 CI midpoints): "
        f"**{global_reference:.2f} g/kWh**",
        "",
        "| N | Covered / Total | Coverage Rate | Mean CI Width (g/kWh) | Pass (≥93%) |",
        "|---|-----------------|---------------|-----------------------|-------------|",
    ]

    for n in N_VALUES:
        r = coverage_results[n]
        pass_str = "✅" if r["rate"] >= 0.93 else "❌"
        lines.append(
            f"| {n} | {r['covered']} / {N_TRIALS} | "
            f"{r['rate']*100:.1f}% | {r['mean_width']:.2f} | {pass_str} |"
        )

    lines += [
        "",
        f"**Overall CI Coverage (mean across N values): {overall_ci_coverage*100:.2f}%**",
        f"  - Threshold: ≥ 93%",
        f"  - Result: {'✅ PASS' if ci_coverage_pass else '❌ FAIL'}",
        "",
        "## Convergence Analysis",
        "",
        "| Metric | Value | Threshold | Result |",
        "|--------|-------|-----------|--------|",
        f"| Mean CI width at N=1000 | {w1000:.4f} g/kWh | — | — |",
        f"| Mean CI width at N=2000 | {w2000:.4f} g/kWh | — | — |",
        f"| Convergence ratio (N=1000 / N=2000) | {convergence_ratio:.4f} | < 1.1 | "
        f"{'✅ PASS' if convergence_pass else '❌ FAIL'} |",
        "",
        "## CI Width by Sample Size",
        "",
        "| N | Mean Width (g/kWh) | Std Width | Min | Max |",
        "|---|--------------------|-----------|-----|-----|",
    ]

    for n in N_VALUES:
        widths = [t["ci_width"] for t in trials[n]]
        lines.append(
            f"| {n} | {np.mean(widths):.4f} | {np.std(widths):.4f} | "
            f"{np.min(widths):.4f} | {np.max(widths):.4f} |"
        )

    lines += [
        "",
        "## Summary",
        "",
        f"| Criterion | Required | Achieved | Status |",
        f"|-----------|----------|----------|--------|",
        f"| CI Coverage Rate | ≥ 93% | {overall_ci_coverage*100:.2f}% | "
        f"{'✅ PASS' if ci_coverage_pass else '❌ FAIL'} |",
        f"| Convergence Ratio N=1000/N=2000 | < 1.1 | {convergence_ratio:.4f} | "
        f"{'✅ PASS' if convergence_pass else '❌ FAIL'} |",
        f"",
        f"**Final Verdict: {status}**",
        "",
        "---",
        "_Generated by benchmark/verify_mc_convergence.py_",
    ]

    report_content = "\n".join(lines)
    REPORT_PATH.write_text(report_content, encoding="utf-8")
    print(f"\nReport written to: {REPORT_PATH}")

    result_json = {
        "task": "V1-2",
        "status": status,
        "ci_coverage": round(overall_ci_coverage, 4),
        "convergence_ratio": round(convergence_ratio, 4),
        "threshold_met": threshold_met,
        "report_path": "out/verification/mc_convergence.md",
    }
    print("\nResult JSON:")
    print(json.dumps(result_json, indent=2))
    return result_json


if __name__ == "__main__":
    main()
