"""Credit module Protocol definitions.

Defines abstract interfaces for credit grading, additionality assessment,
and credit registration. Enables engine/ to depend on interfaces rather
than concrete implementations (dependency inversion).

Usage pattern (same as recsys/ci_forecast.py CIProvider):
    from credit.protocols import CreditGrader, AdditionalityAssessor, CreditRegistry

    def my_pipeline(grader: CreditGrader, ...):
        result = grader.grade(saved_kg=..., ...)
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

from carbon_trust.credit.baselines import (
    SCENARIO_BASELINE_G_PER_KWH,
    GREEN_RATIO_THRESHOLD,
)

if TYPE_CHECKING:
    from credit.additionality import AdditionalityResult
    from credit.anti_double_count import CreditRecord
    from credit.grading import CreditGradeResult


@runtime_checkable
class CreditGrader(Protocol):
    """Protocol for carbon credit grading.

    Implementations:
        - credit.adapters.FunctionCreditGrader (wraps grade_credit_ci_based)
    """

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
        """Grade a carbon credit episode.

        Returns:
            CreditGradeResult with grade (A/B/C), factor, credited_kg, etc.
        """
        ...

    def apply_ranking_overlay(
        self,
        report_intensity_col: list,
        grades: list,
        factors: list,
    ) -> tuple[list, list]:
        """Apply scenario ranking overlay when all episodes share the same grade.

        Returns:
            (final_grades, final_factors)
        """
        ...


@runtime_checkable
class AdditionalityAssessor(Protocol):
    """Protocol for additionality assessment.

    Implementations:
        - credit.adapters.FunctionAdditionalityAssessor (wraps assess_additionality)
    """

    def assess(
        self,
        green_ratio: float,
        avg_carbon_intensity: float,
        baseline_intensity: float = SCENARIO_BASELINE_G_PER_KWH,
        is_vpp_scheduled: bool = False,
        scenario_avg_intensity: float = 0.0,
        green_ratio_threshold: float = GREEN_RATIO_THRESHOLD,
    ) -> AdditionalityResult:
        """Assess whether a charging session's carbon reduction is additional.

        Returns:
            AdditionalityResult with barrier/performance/practice test results.
        """
        ...


@runtime_checkable
class CreditRegistry(Protocol):
    """Protocol for anti-double-counting credit registration.

    Implementations:
        - credit.adapters.FunctionCreditRegistry (wraps generate_unique_credit_id + register_credit)
    """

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
        """Generate a unique credit record with deterministic ID."""
        ...

    def register(self, credit_record: CreditRecord, registry_dir: str = "") -> bool:
        """Register a credit in the append-only JSONL registry.

        Returns:
            True if successfully registered, False if duplicate.
        """
        ...
