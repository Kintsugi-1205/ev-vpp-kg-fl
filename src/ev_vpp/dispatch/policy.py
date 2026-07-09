"""Carbon-aware rule baseline for dispatch decisions."""

from __future__ import annotations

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
