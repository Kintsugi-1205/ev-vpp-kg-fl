"""Concrete Protocol adapters for credit module.

Wraps free functions (grade_credit_ci_based, assess_additionality, etc.)
into Protocol-compatible classes so the composition root can wire them
without depending on concrete function signatures.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from carbon_trust.credit.grading import grade_credit_ci_based, apply_ranking_overlay
from carbon_trust.credit.additionality import assess_additionality
from carbon_trust.credit.anti_double_count import generate_unique_credit_id, register_credit, CREDIT_REGISTRY_DIR
from carbon_trust.credit.baselines import (
    SCENARIO_BASELINE_G_PER_KWH,
    GREEN_RATIO_THRESHOLD,
)

if TYPE_CHECKING:
    from credit.additionality import AdditionalityResult
    from credit.anti_double_count import CreditRecord
    from credit.grading import CreditGradeResult


class FunctionCreditGrader:
    """Adapter: wraps grade_credit_ci_based → CreditGrader Protocol."""

    def grade(
        self,
        saved_kg: float,
        mc_ci_low: float,
        mc_ci_high: float,
        coal_baseline_intensity: float = 0.0,
        mc_saved_ci_low: float = 0.0,
        mc_saved_ci_high: float = 0.0,
        grading_baseline: float = 0.0,
        grading_status: str = "final",
        preliminary_grade: str | None = None,
    ) -> CreditGradeResult:
        return grade_credit_ci_based(
            saved_kg=saved_kg,
            mc_ci_low=mc_ci_low,
            mc_ci_high=mc_ci_high,
            coal_baseline_intensity=coal_baseline_intensity,
            mc_saved_ci_low=mc_saved_ci_low,
            mc_saved_ci_high=mc_saved_ci_high,
            grading_baseline=grading_baseline,
            grading_status=grading_status,
            preliminary_grade=preliminary_grade,
        )

    def apply_ranking_overlay(
        self,
        report_intensity_col: list,
        grades: list,
        factors: list,
    ) -> tuple[list, list]:
        return apply_ranking_overlay(report_intensity_col, grades, factors)


class FunctionAdditionalityAssessor:
    """Adapter: wraps assess_additionality → AdditionalityAssessor Protocol."""

    def assess(
        self,
        green_ratio: float,
        avg_carbon_intensity: float,
        baseline_intensity: float = SCENARIO_BASELINE_G_PER_KWH,
        is_vpp_scheduled: bool = False,
        scenario_avg_intensity: float = 0.0,
        green_ratio_threshold: float = GREEN_RATIO_THRESHOLD,
    ) -> AdditionalityResult:
        return assess_additionality(
            green_ratio=green_ratio,
            avg_carbon_intensity=avg_carbon_intensity,
            baseline_intensity=baseline_intensity,
            is_vpp_scheduled=is_vpp_scheduled,
            scenario_avg_intensity=scenario_avg_intensity,
            green_ratio_threshold=green_ratio_threshold,
        )


class FunctionCreditRegistry:
    """Adapter: wraps generate_unique_credit_id + register_credit → CreditRegistry Protocol."""

    def generate_id(
        self,
        episode_id: int,
        scenario: str,
        accounting_date: str,
        grid_region: str = "cn-east-shanghai",
        charger_id: str = "",
        time_start: str = "",
        time_end: str = "",
        user_id: str = "",
    ) -> CreditRecord:
        return generate_unique_credit_id(
            episode_id=episode_id,
            scenario=scenario,
            accounting_date=accounting_date,
            grid_region=grid_region,
            charger_id=charger_id,
            time_start=time_start,
            time_end=time_end,
            user_id=user_id,
        )

    def register(self, credit_record: CreditRecord, registry_dir: str = CREDIT_REGISTRY_DIR) -> bool:
        return register_credit(credit_record, registry_dir=registry_dir)
