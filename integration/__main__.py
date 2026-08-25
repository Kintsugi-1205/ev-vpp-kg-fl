from __future__ import annotations

import argparse
import json
from pathlib import Path

from .batch import BatchExperimentRunner
from .pipeline import FusionPipeline


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Run the offline vpp_kg + AI4S research fusion")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--scenario", help="single scenario JSON")
    source.add_argument("--scenario-dir", help="directory containing scenario JSON files")
    parser.add_argument("--output", help="output directory")
    parser.add_argument("--no-ledger", action="store_true", help="disable local Merkle anchoring")
    parser.add_argument("--strict", action="store_true", help="fail instead of using labelled fallbacks")
    args = parser.parse_args()

    if args.scenario_dir:
        scenario_dir = Path(args.scenario_dir).resolve()
        output = Path(args.output).resolve() if args.output else root / "artifacts" / "integration" / "batch"
        result = BatchExperimentRunner(strict=args.strict).run(
            scenario_dir.glob("*.json"), output, anchor=not args.no_ledger
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    scenario_path = Path(args.scenario).resolve() if args.scenario else (
        root / "integration" / "scenarios" / "evening_peak.json"
    )
    output = Path(args.output).resolve() if args.output else root / "artifacts" / "integration" / scenario_path.stem
    pipeline = FusionPipeline(strict=args.strict)
    scenario = pipeline.load_scenario(scenario_path)
    result = pipeline.run(scenario, output, anchor=not args.no_ledger)
    print(json.dumps({
        "result": str(output / "fusion_result.json"),
        "dashboard": result["presentation"]["dashboard"],
        "comparison_csv": result["presentation"]["comparison_csv"],
        "execution": result["execution"],
        "selected_plan": result["selected_plan"],
        "carbon_accounting": result["carbon_accounting"],
        "research_metrics": result["research_metrics"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
