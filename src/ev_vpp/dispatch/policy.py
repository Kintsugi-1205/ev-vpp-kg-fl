"""Carbon-aware rule baseline for dispatch decisions."""

from __future__ import annotations

from ev_vpp.kg.rules import RuleEvaluator

from .state import DispatchCandidate, DispatchDecision


class CarbonAwareDispatchPolicy:
    """A simple first-version policy before introducing RL."""

    def __init__(
        self,
        *,
        flexible_probability_threshold: float = 0.7,
        flex_margin_threshold_h: float = 0.25,
        low_carbon_threshold_g_per_kwh: float = 250.0,
        high_carbon_threshold_g_per_kwh: float = 550.0,
    ):
        self.flexible_probability_threshold = flexible_probability_threshold
        self.flex_margin_threshold_h = flex_margin_threshold_h
        self.low_carbon_threshold_g_per_kwh = low_carbon_threshold_g_per_kwh
        self.high_carbon_threshold_g_per_kwh = high_carbon_threshold_g_per_kwh
        self.rule_evaluator = RuleEvaluator()

    def _rule_state(self, candidate: DispatchCandidate, *, energy_kwh: float) -> dict[str, float | bool]:
        return {
            "current_soc_percent": candidate.current_soc_percent,
            "minimum_departure_soc_percent": candidate.minimum_departure_soc_percent,
            "projected_soc_after_discharge_percent": candidate.projected_soc_after_discharge_percent,
            "owner_authorized": candidate.owner_authorized,
            "energy_kwh": energy_kwh,
            "discharge_kwh": energy_kwh,
            "tariff_cny_per_kwh": candidate.tariff_cny_per_kwh,
            "green_energy_kwh": candidate.green_energy_kwh,
            "green_cert_bonus_per_kwh": candidate.green_cert_bonus_per_kwh,
        }

    def decide(
        self,
        candidate: DispatchCandidate,
        *,
        has_priority: bool,
        grid_ci_g_per_kwh: float,
        duration_h: float = 0.25,
    ) -> DispatchDecision:
        eligible = (
            has_priority
            and candidate.flexible_probability >= self.flexible_probability_threshold
            and candidate.flex_margin_h >= self.flex_margin_threshold_h
            and candidate.human_interference_flag == 0
        )
        if not eligible:
            return DispatchDecision(
                candidate.episode_key,
                candidate.vpp_id,
                False,
                0.0,
                0.0,
                0.0,
                "not_dispatchable",
            )

        energy_cap = min(candidate.v2g_available_energy_kwh, candidate.rated_power_kw * duration_h)
        if grid_ci_g_per_kwh >= self.high_carbon_threshold_g_per_kwh and energy_cap > 0:
            rule = self.rule_evaluator.evaluate(
                self._rule_state(candidate, energy_kwh=energy_cap), "v2g_peak_discharge"
            )
            if rule.blocked:
                return DispatchDecision(
                    candidate.episode_key, candidate.vpp_id, False, 0.0, 0.0, 0.0,
                    "rule_blocked:" + ",".join(rule.reasons),
                )
            offset = energy_cap * grid_ci_g_per_kwh / 1000.0
            return DispatchDecision(
                candidate.episode_key,
                candidate.vpp_id,
                True,
                -1.0,
                0.0,
                round(offset, 6),
                "high_carbon_v2g_offset",
            )
        if grid_ci_g_per_kwh <= self.low_carbon_threshold_g_per_kwh:
            energy = candidate.rated_power_kw * duration_h
            rule = self.rule_evaluator.evaluate(
                self._rule_state(candidate, energy_kwh=energy), "charge_now"
            )
            if rule.blocked:
                return DispatchDecision(
                    candidate.episode_key, candidate.vpp_id, False, 0.0, 0.0, 0.0,
                    "rule_blocked:" + ",".join(rule.reasons),
                )
            return DispatchDecision(
                candidate.episode_key,
                candidate.vpp_id,
                True,
                1.0,
                round(energy * grid_ci_g_per_kwh / 1000.0, 6),
                0.0,
                "low_carbon_charge",
            )
        return DispatchDecision(
            candidate.episode_key,
            candidate.vpp_id,
            True,
            0.0,
            0.0,
            0.0,
            "defer_until_lower_carbon",
        )
