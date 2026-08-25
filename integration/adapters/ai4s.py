from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from ..contracts import CandidateInput, FusionScenario


def _enable_ai4s_imports() -> Path:
    project_root = Path(__file__).resolve().parents[2]
    ai4s_root = project_root / "AI4S-main" / "AI4S-main"
    if not ai4s_root.exists():
        raise FileNotFoundError(f"AI4S source root not found: {ai4s_root}")
    text = str(ai4s_root)
    if text not in sys.path:
        sys.path.insert(0, text)
    return ai4s_root


class Ai4sAdapter:
    """Call AI4S recommendation, telemetry LCA and points functions."""

    def __init__(self) -> None:
        _enable_ai4s_imports()
        from ev_charging.recsys.optimizer import ChargingOptimizer

        self._optimizer_type = ChargingOptimizer

    def rank(self, scenario: FusionScenario) -> list[dict[str, Any]]:
        from ev_charging.recsys.optimizer import CandidatePlan
        from ev_charging.recsys.station import Station

        weights = scenario.optimizer_weights
        optimizer = self._optimizer_type(
            cost_weight=weights["cost"],
            carbon_weight=weights["carbon"],
            time_weight=weights["time"],
            preferred_hours=scenario.preferred_hours,
        )
        plans = []
        candidate_ids: dict[tuple[str, int], str] = {}
        for item in scenario.candidates:
            station = Station(
                station_id=item.station_id,
                name=item.station_name,
                latitude=item.latitude,
                longitude=item.longitude,
                charger_type=item.charger_type,
                rated_power_kw=item.rated_power_kw,
                region=item.region,
            )
            plans.append(CandidatePlan(
                station=station,
                hour=item.start_hour,
                kwh=scenario.energy_kwh,
                ci_g_kwh=item.carbon_intensity_g_kwh,
                green_ratio=item.green_ratio,
                duration_hours=scenario.energy_kwh / item.requested_power_kw,
            ))
            candidate_ids[(item.station_id, item.start_hour)] = item.candidate_id

        result = optimizer.rank(plans)
        ranked: list[dict[str, Any]] = []
        for index, item in enumerate(result.ranked, start=1):
            candidate_id = candidate_ids[(item.station.station_id, item.hour)]
            ranked.append({
                "rank": index,
                "candidate_id": candidate_id,
                "station_id": item.station.station_id,
                "station_name": item.station.name,
                "start_hour": item.hour,
                "cost_cny": item.cost_cny,
                "carbon_kg_proxy": item.carbon_kg,
                "carbon_intensity_g_kwh": item.carbon_intensity_g_kwh,
                "green_ratio": item.green_ratio,
                "credit_grade": item.grade,
                "score": item.score,
                "period": item.period,
                "is_pareto": item.is_pareto,
            })
        return ranked

    def account_session(
        self,
        scenario: FusionScenario,
        candidate: CandidateInput,
        projected_power_kw: float,
        credit_grade: str,
    ) -> dict[str, Any]:
        from carbon_trust.credit.points.conversion import carbon_to_points
        from carbon_trust.engine.realtime_engine import account_from_telemetry

        lca = account_from_telemetry(
            station=candidate.station_name,
            energy_kwh=scenario.energy_kwh,
            telemetry={
                "ci_mean": candidate.carbon_intensity_g_kwh,
                "green_ratio": candidate.green_ratio,
            },
            scenario_baseline_g_per_kwh=scenario.scenario_baseline_g_kwh,
            coal_baseline_g_per_kwh=scenario.coal_baseline_g_kwh,
        )
        grade_factor = {"A": 1.0, "B": 0.7, "C": 0.3}.get(credit_grade, 0.0)
        credited_kg = round(lca["saved_kg"] * grade_factor, 4)
        points = carbon_to_points(credited_kg, credit_grade)
        return {
            **lca,
            "energy_kwh": scenario.energy_kwh,
            "projected_power_kw": projected_power_kw,
            "duration_hours": scenario.energy_kwh / projected_power_kw,
            "carbon_emissions_kg": round(
                scenario.energy_kwh * lca["ci_mean"] / 1000.0, 4
            ),
            "credit_grade": credit_grade,
            "credit_factor": grade_factor,
            "credited_kg": credited_kg,
            "points": points,
            "method": "AI4S.account_from_telemetry",
        }
