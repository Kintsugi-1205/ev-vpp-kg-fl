"""
Carbon Credit Grading — Grid Average + Scenario Ranking
=======================================================
v4.2: Combines grid-average comparison with scenario ranking overlay.

v4.0 problem: CI-width grading gave all B (coal CEF dominates uncertainty uniformly).
v4.1 problem: Savings-significance vs coal gave all A (coal baseline too far above actual).

v4.2 approach (two-tier):
  Tier 1 — Grid average comparison:
    Compare each episode's carbon intensity to the scenario average.
    Episodes charging during green hours → below average → A
    Episodes charging during average hours → near average → B
    Episodes charging during brown hours → above average → C

  Tier 2 — Scenario ranking overlay:
    After Tier 1, if all episodes get the same grade, apply percentile ranking:
    Top 30% (lowest intensity) → A, Middle 40% → B, Bottom 30% → C

  Coal baseline is still used for calculating absolute savings (saved_kg, credited_kg).
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class CreditGradeResult:
    """Result of credit grading analysis."""
    grade: str             # "A", "B", or "C"
    factor: float          # 1.0, 0.7, or 0.3
    ci_width_ratio: float  # CI_width / mean (kept for backward compat)
    description: str
    credited_kg: float
    ci_low: float          # g/kWh
    ci_high: float         # g/kWh
    ci_mean: float         # g/kWh
    savings_pct: float     # Reduction vs coal baseline
    savings_ci_low_kg: float  # worst-case savings at CI lower bound
    savings_significant: bool  # is savings_ci_low > 0?
    grading_status: str = "final"  # "preliminary" or "final" (v4.3 dual-stage)
    preliminary_grade: Optional[str] = None  # stored preliminary grade (v4.3)
    baseline_source: str = "scenario_avg"  # "historical", "scenario_avg", "fixed", "fallback" (v4.3)


def grade_credit_ci_based(
    saved_kg: float,
    mc_ci_low: float,       # con_ci95_low in g/kWh
    mc_ci_high: float,      # con_ci95_high in g/kWh
    coal_baseline_intensity: float = 0.0,  # g/kWh
    mc_saved_ci_low: float = 0.0,
    mc_saved_ci_high: float = 0.0,
    grading_baseline: float = 0.0,  # v4.2: scenario average intensity for grading
    grading_status: str = "final",  # v4.3: "preliminary" or "final"
    preliminary_grade: Optional[str] = None,  # v4.3: store preliminary grade when upgrading to final
) -> CreditGradeResult:
    """Grade carbon credit based on grid-average comparison.

    Supports dual-stage grading (v4.3):
    - Preliminary: Uses historical sliding average as baseline (real-time mode)
    - Final: Uses current batch scenario average (post-hoc correction)

    If grading_baseline is provided (>0), grade by comparing episode intensity
    to the scenario average. Otherwise fall back to savings-significance approach.

    Args:
        saved_kg: Net carbon savings in kg CO2 (vs coal baseline)
        mc_ci_low: MC 2.5th percentile carbon intensity (g/kWh)
        mc_ci_high: MC 97.5th percentile carbon intensity (g/kWh)
        coal_baseline_intensity: Coal baseline intensity (g/kWh)
        mc_saved_ci_low: MC 2.5th percentile of savings (kg CO2)
        mc_saved_ci_high: MC 97.5th percentile of savings (kg CO2)
        grading_baseline: Scenario/historical average intensity for grading (g/kWh)
        grading_status: "preliminary" (real-time) or "final" (post-hoc)
        preliminary_grade: When upgrading from preliminary to final, store the original grade
    """
    ci_width = mc_ci_high - mc_ci_low
    ci_mean = (mc_ci_high + mc_ci_low) / 2.0
    ci_width_ratio = ci_width / ci_mean if ci_mean > 0 else float('inf')

    savings_pct = 0.0
    if coal_baseline_intensity > 0 and ci_mean > 0:
        savings_pct = (coal_baseline_intensity - ci_mean) / coal_baseline_intensity * 100

    # Estimate worst-case savings from intensity CI if saved CI not provided
    if mc_saved_ci_low == 0.0 and coal_baseline_intensity > 0 and saved_kg > 0:
        intensity_range = coal_baseline_intensity - ci_mean
        if intensity_range > 0:
            mc_saved_ci_low = saved_kg * (coal_baseline_intensity - mc_ci_high) / intensity_range
        else:
            mc_saved_ci_low = 0.0

    savings_significant = mc_saved_ci_low > 0

    # Determine baseline source for tracking
    baseline_source = "scenario_avg" if grading_baseline > 0 else "fallback"

    # Grading logic
    if grading_baseline > 0:
        # v4.2: Grid-average comparison
        # A: even worst case is below scenario average (significantly greener)
        # B: on average below scenario average (greener than average)
        # C: on average at or above scenario average (browner than average)
        if mc_ci_high < grading_baseline:
            grade, factor = 'A', 1.0
            status_tag = "[初评]" if grading_status == "preliminary" else ""
            description = (f"{status_tag}显著优于平均: CI上界{mc_ci_high:.0f} < 基准{grading_baseline:.0f}g/kWh, "
                          f"减排{savings_pct:.1f}%")
        elif ci_mean < grading_baseline:
            grade, factor = 'B', 0.7
            status_tag = "[初评]" if grading_status == "preliminary" else ""
            description = (f"{status_tag}优于平均: 均值{ci_mean:.0f} < 基准{grading_baseline:.0f}g/kWh, "
                          f"但CI上界{mc_ci_high:.0f} >= 基准, 减排{savings_pct:.1f}%")
        else:
            grade, factor = 'C', 0.3
            status_tag = "[初评]" if grading_status == "preliminary" else ""
            description = (f"{status_tag}接近或高于平均: 均值{ci_mean:.0f} >= 基准{grading_baseline:.0f}g/kWh, "
                          f"减排{savings_pct:.1f}%")
    else:
        # Fallback: savings-significance approach (v4.1)
        if saved_kg <= 0:
            grade, factor = 'C', 0.3
            description = f"未实现减排: CI=[{mc_ci_low:.0f}, {mc_ci_high:.0f}] g/kWh"
        elif savings_significant:
            grade, factor = 'A', 1.0
            description = (f"高信心: 减排量CI下界>0 ({mc_saved_ci_low:.4f}kg), "
                          f"碳强度{ci_mean:.0f}g/kWh, 减排{savings_pct:.1f}%")
        else:
            grade, factor = 'B', 0.7
            description = (f"中等信心: 减排量均值>0但CI下界<=0, "
                          f"碳强度{ci_mean:.0f}g/kWh, 减排{savings_pct:.1f}%")

    credited_kg = max(0.0, saved_kg * factor)

    return CreditGradeResult(
        grade=grade,
        factor=factor,
        ci_width_ratio=round(ci_width_ratio, 4),
        description=description,
        credited_kg=round(credited_kg, 4),
        ci_low=round(mc_ci_low, 2),
        ci_high=round(mc_ci_high, 2),
        ci_mean=round(ci_mean, 2),
        savings_pct=round(savings_pct, 1),
        savings_ci_low_kg=round(mc_saved_ci_low, 6),
        savings_significant=savings_significant,
        grading_status=grading_status,
        preliminary_grade=preliminary_grade,
        baseline_source=baseline_source,
    )


def apply_ranking_overlay(report_intensity_col: list, grades: list,
                          factors: list) -> tuple:
    """Apply scenario ranking overlay when all episodes get the same grade.

    Sorts episodes by consumption intensity and assigns:
    - Top 30% (lowest intensity) → A (×1.0)
    - Middle 40% → B (×0.7)
    - Bottom 30% (highest intensity) → C (×0.3)

    Returns:
        (new_grades, new_factors) as lists
    """
    if len(set(grades)) > 1:
        return grades, factors  # Already diverse, no overlay needed

    n = len(grades)
    sorted_indices = sorted(range(n), key=lambda i: report_intensity_col[i])

    new_grades = list(grades)
    new_factors = list(factors)

    for rank, idx in enumerate(sorted_indices):
        pct = rank / n  # 0.0 = lowest intensity, 1.0 = highest
        if pct < 0.30:
            new_grades[idx] = 'A'
            new_factors[idx] = 1.0
        elif pct < 0.70:
            new_grades[idx] = 'B'
            new_factors[idx] = 0.7
        else:
            new_grades[idx] = 'C'
            new_factors[idx] = 0.3

    return new_grades, new_factors


# ==========================================
# v4.3 Dual-Stage Grading (Real-time + Post-hoc)
# ==========================================

def compute_historical_baseline(
    scenario: str,
    historical_data: list[dict],
    window_days: int = 30,
) -> float:
    """Compute historical sliding average for a scenario.

    Args:
        scenario: Scenario name (Office, Residential, Commercial, Highway)
        historical_data: List of dicts with keys:
            - 'scenario': str
            - 'accounting_date': str (YYYY-MM-DD)
            - 'intensity_con': float (g/kWh)
        window_days: Lookback window in days (default 30)

    Returns:
        Historical average intensity (g/kWh), or 0 if insufficient data
    """
    from datetime import datetime, timedelta

    if not historical_data:
        return 0.0

    # Filter by scenario and date window
    cutoff = (datetime.now() - timedelta(days=window_days)).strftime("%Y-%m-%d")
    matching = [
        d for d in historical_data
        if d.get('scenario') == scenario and d.get('accounting_date', '') >= cutoff
    ]

    if len(matching) < 3:  # Need at least 3 data points for stability
        return 0.0

    intensities = [d['intensity_con'] for d in matching if 'intensity_con' in d]
    if not intensities:
        return 0.0

    return sum(intensities) / len(intensities)


def apply_post_hoc_correction(
    episode_results: list[CreditGradeResult],
    episode_intensities: list[float],
    scenario_avg_intensity: float,
) -> list[CreditGradeResult]:
    """Upgrade preliminary grades to final using actual scenario average.

    This is called after the batch completes, replacing the historical
    baseline with the actual batch scenario average.

    Args:
        episode_results: List of preliminary CreditGradeResult objects
        episode_intensities: List of episode carbon intensities (g/kWh)
        scenario_avg_intensity: Actual batch scenario average (g/kWh)

    Returns:
        Updated list of CreditGradeResult objects with final grades
    """
    if scenario_avg_intensity <= 0:
        return episode_results  # No valid scenario average, keep preliminary

    n = len(episode_results)
    updated = []

    for i, result in enumerate(episode_results):
        # Store preliminary grade
        prelim_grade = result.grade if result.grading_status == "preliminary" else result.preliminary_grade

        # Re-grade with actual scenario average
        # Recover saved_kg from credited_kg / factor
        saved_kg = result.credited_kg / result.factor if result.factor > 0 else 0

        final = grade_credit_ci_based(
            saved_kg=saved_kg,
            mc_ci_low=result.ci_low,
            mc_ci_high=result.ci_high,
            mc_saved_ci_low=result.savings_ci_low_kg,
            grading_baseline=scenario_avg_intensity,
            grading_status="final",
            preliminary_grade=prelim_grade if prelim_grade else result.grade,
        )

        # Check if grade changed
        if final.grade != result.grade:
            final.description += f" (初评{result.grade}→终评{final.grade})"

        updated.append(final)

    # Apply ranking overlay on final grades if all same
    final_grades = [r.grade for r in updated]
    final_factors = [r.factor for r in updated]
    ranked_grades, ranked_factors = apply_ranking_overlay(
        episode_intensities, final_grades, final_factors
    )

    for i, (grade, factor) in enumerate(zip(ranked_grades, ranked_factors)):
        updated[i].grade = grade
        updated[i].factor = factor
        # Recalculate credited_kg with new factor
        saved_kg = updated[i].credited_kg / updated[i].factor if updated[i].factor > 0 else 0
        updated[i].credited_kg = round(saved_kg * factor, 4)

    return updated
