"""UK LCA Pipeline CLI.

Thin orchestration wrapper around the reusable UK engine modules.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from carbon_trust.engine.uk_lca_windowed import UKLCAEngine

logger = logging.getLogger(__name__)
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _resolve_repo_path(path: str | None) -> str | None:
    if not path:
        return None
    if os.path.isabs(path):
        return path
    return os.path.join(REPO_ROOT, path)


def main() -> int:
    parser = argparse.ArgumentParser(description="UK LCA Pipeline")
    parser.add_argument(
        "--sessions",
        default="data/gridcharge/samples/december-2022.csv",
        help="Path to GridCharge sessions CSV",
    )
    parser.add_argument(
        "--ci-data",
        default=None,
        help="Path to NESO carbon intensity CSV",
    )
    parser.add_argument(
        "--max-episodes", type=int, default=500,
        help="Max episodes to process",
    )
    parser.add_argument(
        "--scenario", default="Office",
        help="Charging scenario (Office/Residential/Commercial/Highway)",
    )
    parser.add_argument(
        "--method", default="windowed",
        choices=["windowed", "averaged"],
        help="LCA calculation method",
    )
    parser.add_argument(
        "--compare", action="store_true",
        help="Include old method for comparison",
    )
    parser.add_argument(
        "--output",
        default="LCA_Result_UK_GridCharge.csv",
        help="Output CSV path",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    sessions_path = _resolve_repo_path(args.sessions)
    ci_data_path = _resolve_repo_path(args.ci_data)
    model_path = os.path.join(REPO_ROOT, "models/uk_carbon_corrector.json")
    unified_dataset_path = os.path.join(REPO_ROOT, "data/uk_aligned/uk_unified_edinburgh_2022-01-01_2024-12-31.csv")

    if not os.path.exists(sessions_path):
        logger.error("Sessions not found: %s", sessions_path)
        return 1

    engine = UKLCAEngine(model_path=model_path, unified_dataset_path=unified_dataset_path)
    results = engine.process_gridcharge_sessions(
        csv_path=sessions_path,
        max_episodes=args.max_episodes,
        ci_csv=ci_data_path,
        scenario=args.scenario,
        method=args.method,
        include_comparison=args.compare,
    )

    if results.empty:
        print("No results generated")
        return 0

    print(f"\n=== UK LCA Results ({len(results)} episodes) ===")
    if "total_energy_kwh" in results.columns:
        print(f"  Total energy:   {results['total_energy_kwh'].sum():.1f} kWh")
    elif "energy_kwh" in results.columns:
        print(f"  Total energy:   {results['energy_kwh'].sum():.1f} kWh")
    print(f"  Total carbon:   {results['carbon_gen_kg'].sum():.2f} kg CO2")

    if "intensity_gen_g_kwh" in results.columns:
        print(f"  Avg CI (Gen):   {results['intensity_gen_g_kwh'].mean():.1f} g/kWh")
    elif "ci_gen_g_kwh" in results.columns:
        print(f"  Avg CI (Gen):   {results['ci_gen_g_kwh'].mean():.1f} g/kWh")

    if "green_ratio" in results.columns:
        print(f"  Avg green ratio:{results['green_ratio'].mean():.3f}")
    if "credit_grade" in results.columns:
        print(f"  Credit grades:  {results['credit_grade'].value_counts().to_dict()}")

    if "diff_gen_pct" in results.columns:
        diff = results["diff_gen_pct"].dropna()
        print("\n  Method comparison (windowed vs averaged):")
        print(f"    Mean diff:    {diff.mean():+.2f}%")
        print(f"    Median diff:  {diff.median():+.2f}%")
        print(f"    |Diff| > 5%:  {(diff.abs() > 5).sum()} episodes")

    results.to_csv(args.output, index=False)
    print(f"\nResults saved to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
