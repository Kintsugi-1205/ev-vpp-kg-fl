from __future__ import annotations

from typing import Any

from ..contracts import CandidateInput, FusionScenario


class FallbackVppAdapter:
    """Transparent safety fallback used only when the original rules module fails."""

    def project(self, candidate: CandidateInput) -> dict[str, Any]:
        available = candidate.available_grid_power_kw
        projected = min(candidate.requested_power_kw, available)
        return {
            "candidate_id": candidate.candidate_id,
            "station_id": candidate.station_id,
            "forecast_load_kw": candidate.forecast_load_kw,
            "grid_capacity_kw": candidate.grid_capacity_kw,
            "available_grid_power_kw": available,
            "requested_power_kw": candidate.requested_power_kw,
            "projected_power_kw": projected,
            "power_ratio": projected / candidate.requested_power_kw,
            "original_feasible": candidate.requested_power_kw <= available,
            "was_projected": projected != candidate.requested_power_kw,
            "rule_version": "fallback-capacity-clamp-v1",
            "rule_card_count": 1,
            "violations_after_projection": [],
            "valid_after_projection": True,
        }


class FallbackAi4sAdapter:
    """Deterministic fallback; outputs are always labelled and never silently substituted."""

    @staticmethod
    def _period(hour: int) -> tuple[str, float]:
        if 17 <= hour < 21:
            return "peak", 1.20
        if hour >= 23 or hour < 7:
            return "valley", 0.45
        return "flat", 0.725

    def rank(self, scenario: FusionScenario) -> list[dict[str, Any]]:
        rows = []
        for candidate in scenario.candidates:
            period, tariff = self._period(candidate.start_hour)
            cost = scenario.energy_kwh * tariff
            carbon = scenario.energy_kwh * candidate.carbon_intensity_g_kwh / 1000.0
            time_penalty = 0.0 if candidate.start_hour in scenario.preferred_hours else 1.0
            score = (
                scenario.optimizer_weights["cost"] * cost
                + scenario.optimizer_weights["carbon"] * carbon
                + scenario.optimizer_weights["time"] * time_penalty
            )
            grade = "A" if candidate.green_ratio >= 0.7 else "B" if candidate.green_ratio >= 0.4 else "C"
            rows.append({
                "candidate_id": candidate.candidate_id,
                "station_id": candidate.station_id,
                "station_name": candidate.station_name,
                "start_hour": candidate.start_hour,
                "cost_cny": round(cost, 4),
                "carbon_kg_proxy": round(carbon, 4),
                "carbon_intensity_g_kwh": candidate.carbon_intensity_g_kwh,
                "green_ratio": candidate.green_ratio,
                "credit_grade": grade,
                "score": score,
                "period": period,
                "is_pareto": False,
            })
        rows.sort(key=lambda row: (row["score"], row["candidate_id"]))
        for rank, row in enumerate(rows, start=1):
            row["rank"] = rank
        return rows

    def account_session(
        self,
        scenario: FusionScenario,
        candidate: CandidateInput,
        projected_power_kw: float,
        credit_grade: str,
    ) -> dict[str, Any]:
        emissions = scenario.energy_kwh * candidate.carbon_intensity_g_kwh / 1000.0
        saved = max(0.0, scenario.energy_kwh * scenario.scenario_baseline_g_kwh / 1000.0 - emissions)
        factor = {"A": 1.0, "B": 0.7, "C": 0.3}.get(credit_grade, 0.0)
        credited = round(saved * factor, 4)
        return {
            "ci_mean": candidate.carbon_intensity_g_kwh,
            "ci_low": candidate.carbon_intensity_g_kwh,
            "ci_high": candidate.carbon_intensity_g_kwh,
            "green_ratio": candidate.green_ratio,
            "saved_kg": round(saved, 4),
            "coal_saved_kg": round(max(0.0, scenario.energy_kwh * scenario.coal_baseline_g_kwh / 1000.0 - emissions), 4),
            "energy_kwh": scenario.energy_kwh,
            "projected_power_kw": projected_power_kw,
            "duration_hours": scenario.energy_kwh / projected_power_kw,
            "carbon_emissions_kg": round(emissions, 4),
            "credit_grade": credit_grade,
            "credit_factor": factor,
            "credited_kg": credited,
            "points": int(round(credited * 10)),
            "method": "integration.fallback_accounting",
        }
