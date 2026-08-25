from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Iterable

from .pipeline import FusionPipeline


class BatchExperimentRunner:
    """Run multiple scenarios and export aggregate research results."""

    def __init__(self, *, strict: bool = False) -> None:
        self.strict = strict

    def run(
        self, scenario_paths: Iterable[str | Path], output_dir: str | Path, *, anchor: bool = True
    ) -> dict[str, Any]:
        target = Path(output_dir).resolve()
        target.mkdir(parents=True, exist_ok=True)
        rows: list[dict[str, Any]] = []
        failures: list[dict[str, str]] = []
        for scenario_path in sorted(Path(path) for path in scenario_paths):
            try:
                pipeline = FusionPipeline(strict=self.strict)
                scenario = pipeline.load_scenario(scenario_path)
                result = pipeline.run(scenario, target / scenario.scenario_id, anchor=anchor)
                rows.append({"scenario_id": scenario.scenario_id, "data_kind": scenario.data_kind,
                    "execution_status": result["execution"]["status"],
                    "selected_candidate_id": result["selected_plan"]["candidate_id"],
                    "cost_cny": result["selected_plan"]["cost_cny"],
                    "carbon_kg": result["carbon_accounting"]["carbon_emissions_kg"],
                    "projected_power_kw": result["selected_plan"]["projected_power_kw"],
                    "credited_kg": result["carbon_accounting"]["credited_kg"],
                    "points": result["carbon_accounting"]["points"], **result["research_metrics"]})
            except Exception as exc:
                failures.append({"scenario": str(scenario_path), "error": f"{type(exc).__name__}: {exc}"})
                if self.strict:
                    raise
        keys = ("cost_reduction_vs_baseline_pct", "carbon_reduction_vs_baseline_pct")
        summary = {"schema_version": "ev-vpp-batch-experiment-1.0", "scenario_count": len(rows),
            "failure_count": len(failures), "successful_scenarios": rows, "failures": failures,
            "aggregate": {f"mean_{key}": round(sum(float(row[key]) for row in rows) / len(rows), 4)
                          if rows else None for key in keys}}
        json_path, csv_path = target / "batch_summary.json", target / "batch_comparison.csv"
        self._write_csv(csv_path, rows)
        summary["outputs"] = {"json": str(json_path), "csv": str(csv_path)}
        json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        return summary

    @staticmethod
    def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            if not rows:
                return
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
