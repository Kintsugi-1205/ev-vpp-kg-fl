from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .adapters import Ai4sAdapter, FallbackAi4sAdapter, FallbackVppAdapter, TrustLedgerAdapter, VppKgAdapter
from .contracts import CandidateInput, FusionScenario
from .provenance import build_provenance
from .report import FusionReportBuilder


class FusionPipeline:
    """Offline orchestration with explicit, observable fallback behavior."""

    def __init__(self, *, strict: bool = False) -> None:
        self.strict = strict
        self._fallback_vpp = FallbackVppAdapter()
        self._fallback_ai4s = FallbackAi4sAdapter()
        self._startup_events: list[dict[str, str]] = []
        try:
            self._vpp = VppKgAdapter()
            self._vpp_backend = "vpp_kg.ConstraintProjector"
        except Exception as exc:
            if strict:
                raise
            self._vpp = self._fallback_vpp
            self._vpp_backend = "integration.FallbackVppAdapter"
            self._startup_events.append(self._event("grid_constraint", "initialization", exc))
        try:
            self._ai4s = Ai4sAdapter()
            self._ai4s_backend = "AI4S"
        except Exception as exc:
            if strict:
                raise
            self._ai4s = self._fallback_ai4s
            self._ai4s_backend = "integration.FallbackAi4sAdapter"
            self._startup_events.append(self._event("recommendation", "initialization", exc))

    def run(self, scenario: FusionScenario, output_dir: str | Path, *, anchor: bool = True) -> dict[str, Any]:
        target = Path(output_dir).resolve()
        target.mkdir(parents=True, exist_ok=True)
        events = list(self._startup_events)
        rankings = self._rank(scenario, events)
        rank_by_id = {item["candidate_id"]: item for item in rankings}
        constraints = [self._project(candidate, events) for candidate in scenario.candidates]
        constraint_by_id = {item["candidate_id"]: item for item in constraints}

        selected_rank = next((item for item in rankings if
            constraint_by_id[item["candidate_id"]]["valid_after_projection"] and
            constraint_by_id[item["candidate_id"]]["power_ratio"] >= scenario.minimum_power_ratio and
            constraint_by_id[item["candidate_id"]]["projected_power_kw"] > 0), None)
        if selected_rank is None:
            raise RuntimeError("no candidate satisfies the minimum projected-power ratio")

        selected = self._candidate(scenario, selected_rank["candidate_id"])
        selected_constraint = constraint_by_id[selected.candidate_id]
        lca = self._account(scenario, selected, float(selected_constraint["projected_power_kw"]),
                            str(selected_rank["credit_grade"]), events)
        baseline_rank = rank_by_id[scenario.baseline_candidate_id]
        baseline_constraint = constraint_by_id[scenario.baseline_candidate_id]
        ai_top = rankings[0]
        comparison = {
            "baseline": self._comparison_row(baseline_rank, baseline_constraint, apply_constraint=False),
            "ai4s_only": self._comparison_row(ai_top, constraint_by_id[ai_top["candidate_id"]], apply_constraint=False),
            "vpp_kg_only": self._comparison_row(baseline_rank, baseline_constraint, apply_constraint=True),
            "fused": self._comparison_row(selected_rank, selected_constraint, apply_constraint=True),
        }
        project_root = Path(__file__).resolve().parents[1]
        result: dict[str, Any] = {
            "schema_version": "ev-vpp-offline-fusion-2.0",
            "scenario": asdict(scenario),
            "units": {"power": "kW", "energy": "kWh", "carbon_intensity": "gCO2/kWh",
                      "carbon_mass": "kgCO2", "currency": "CNY",
                      "time": "ISO-8601 with timezone / local hour"},
            "provenance": build_provenance(project_root, scenario.data_source, scenario.data_kind),
            "execution": {
                "status": "degraded" if events else "complete", "strict_mode": self.strict,
                "backends": {"recommendation_and_carbon": self._ai4s_backend,
                             "grid_constraint": self._vpp_backend},
                "degradation_events": events,
            },
            "ai4s_rankings": rankings,
            "vpp_kg_constraints": constraints,
            "selected_plan": {**selected_rank, **selected_constraint, "energy_kwh": scenario.energy_kwh,
                              "duration_hours": lca["duration_hours"], "decision": "executable_fused_plan"},
            "carbon_accounting": lca,
            "comparison": comparison,
            "research_metrics": self._research_metrics(comparison),
        }
        if anchor:
            try:
                ledger = TrustLedgerAdapter(target / "fusion_ledger.jsonl")
                result["trust"] = ledger.anchor({"scenario": result["scenario"], "rankings": rankings,
                    "constraints": constraints, "selected_plan": result["selected_plan"],
                    "carbon_accounting": lca}, timestamp=scenario.run_timestamp)
            except Exception as exc:
                if self.strict:
                    raise
                events.append(self._event("trust", "anchor", exc))
                result["execution"]["status"] = "degraded"
                result["trust"] = {"backend": "unavailable", "verification": {"valid": False},
                                   "error": f"{type(exc).__name__}: {exc}"}
        else:
            result["trust"] = {"backend": "disabled", "verification": {"valid": False}}

        result_path = target / "fusion_result.json"
        self._write_json(result_path, result)
        result["presentation"] = FusionReportBuilder(project_root).build(result, target)
        self._write_json(result_path, result)
        return result

    def _rank(self, scenario: FusionScenario, events: list[dict[str, str]]) -> list[dict[str, Any]]:
        try:
            return self._ai4s.rank(scenario)
        except Exception as exc:
            if self.strict or self._ai4s is self._fallback_ai4s:
                raise
            events.append(self._event("recommendation", "rank", exc))
            self._ai4s_backend = "integration.FallbackAi4sAdapter"
            self._ai4s = self._fallback_ai4s
            return self._ai4s.rank(scenario)

    def _project(self, candidate: CandidateInput, events: list[dict[str, str]]) -> dict[str, Any]:
        try:
            return self._vpp.project(candidate)
        except Exception as exc:
            if self.strict or self._vpp is self._fallback_vpp:
                raise
            event = self._event("grid_constraint", f"project:{candidate.candidate_id}", exc)
            events.append(event)
            projected = self._fallback_vpp.project(candidate)
            projected["fallback_reason"] = event["error"]
            return projected

    def _account(self, scenario: FusionScenario, candidate: CandidateInput, projected_power_kw: float,
                 credit_grade: str, events: list[dict[str, str]]) -> dict[str, Any]:
        try:
            return self._ai4s.account_session(scenario, candidate, projected_power_kw, credit_grade)
        except Exception as exc:
            if self.strict or self._ai4s is self._fallback_ai4s:
                raise
            events.append(self._event("carbon_accounting", "account_session", exc))
            return self._fallback_ai4s.account_session(scenario, candidate, projected_power_kw, credit_grade)

    @staticmethod
    def load_scenario(path: str | Path) -> FusionScenario:
        return FusionScenario.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    @staticmethod
    def _write_json(path: Path, payload: dict[str, Any]) -> None:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _event(module: str, stage: str, exc: Exception) -> dict[str, str]:
        return {"module": module, "stage": stage, "error": f"{type(exc).__name__}: {exc}"}

    @staticmethod
    def _candidate(scenario: FusionScenario, candidate_id: str) -> CandidateInput:
        return next(item for item in scenario.candidates if item.candidate_id == candidate_id)

    @staticmethod
    def _comparison_row(rank: dict[str, Any], constraint: dict[str, Any], *, apply_constraint: bool) -> dict[str, Any]:
        effective = constraint["projected_power_kw"] if apply_constraint else constraint["requested_power_kw"]
        return {"candidate_id": rank["candidate_id"], "station_id": rank["station_id"],
                "start_hour": rank["start_hour"], "cost_cny": rank["cost_cny"],
                "carbon_kg_proxy": rank["carbon_kg_proxy"],
                "requested_power_kw": constraint["requested_power_kw"],
                "projected_power_kw": constraint["projected_power_kw"], "effective_power_kw": effective,
                "power_ratio": constraint["power_ratio"], "original_feasible": constraint["original_feasible"],
                "constraint_applied": apply_constraint,
                "executable": bool(constraint["original_feasible"] if not apply_constraint
                                   else constraint["valid_after_projection"] and effective > 0)}

    @staticmethod
    def _research_metrics(comparison: dict[str, dict[str, Any]]) -> dict[str, Any]:
        baseline, fused = comparison["baseline"], comparison["fused"]
        def reduction(before: float, after: float) -> float:
            return 0.0 if before == 0 else round((before - after) / before * 100.0, 4)
        return {
            "cost_reduction_vs_baseline_pct": reduction(baseline["cost_cny"], fused["cost_cny"]),
            "carbon_reduction_vs_baseline_pct": reduction(baseline["carbon_kg_proxy"], fused["carbon_kg_proxy"]),
            "baseline_executable": baseline["executable"],
            "ai4s_only_executable": comparison["ai4s_only"]["executable"],
            "vpp_kg_only_executable": comparison["vpp_kg_only"]["executable"],
            "fused_executable": fused["executable"],
            "fusion_changed_ai_top": comparison["ai4s_only"]["candidate_id"] != fused["candidate_id"],
        }
