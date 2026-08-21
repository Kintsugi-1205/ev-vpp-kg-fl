"""
Additionality Assessment
========================
Determines whether a charging session's carbon reduction is "additional" —
i.e., it wouldn't have happened without the VPP/EV optimization intervention.

Three tests (inspired by CCER methodology):
1. Barrier Test: Was the charging behavior influenced by VPP scheduling?
2. Performance Test: Is the carbon intensity significantly below baseline?
3. Common Practice Test: Is this charging pattern better than average?

A session passes additionality if it passes at least 2 of 3 tests.
"""

from dataclasses import dataclass
from typing import Optional
import numpy as np

from carbon_trust.credit.baselines import (
    SCENARIO_BASELINE_G_PER_KWH,
    GREEN_RATIO_THRESHOLD,
)

@dataclass
class AdditionalityResult:
    """Result of additionality assessment."""
    is_additional: bool
    barrier_test: bool      # Was VPP scheduling involved?
    performance_test: bool   # Is carbon intensity significantly below baseline?
    common_practice_test: bool  # Better than average?
    score: int              # 0-3 (number of tests passed)
    description: str

def assess_additionality(
    green_ratio: float,
    avg_carbon_intensity: float,  # g/kWh, consumption side
    baseline_intensity: float = SCENARIO_BASELINE_G_PER_KWH,  # 场景均值基线（与评级/积分同源）
    is_vpp_scheduled: bool = False,
    scenario_avg_intensity: float = 0.0,  # Average intensity across all episodes
    green_ratio_threshold: float = GREEN_RATIO_THRESHOLD,  # Minimum green ratio for "green" charging
) -> AdditionalityResult:
    """Assess whether a charging session's carbon reduction is additional.

    Args:
        green_ratio: Fraction of green electricity used
        avg_carbon_intensity: This session's carbon intensity (g/kWh, consumption side)
        baseline_intensity: Grid average carbon intensity (g/kWh)
        is_vpp_scheduled: Whether this charging was VPP-optimized
        scenario_avg_intensity: Average intensity of all sessions in this scenario
        green_ratio_threshold: Minimum green_ratio to count as "green charging"

    Returns:
        AdditionalityResult with test results and overall assessment
    """
    # Test 1: Barrier Test — Was there a deliberate scheduling intervention?
    # Any green behavior counts: green_ratio > 0 OR intensity < baseline * 0.95
    # This replaces the fixed threshold (green_ratio > 10%) which was too strict
    # for coal-dominated grids where green_ratio rarely exceeds 5-10%.
    barrier_test = (
        is_vpp_scheduled
        or green_ratio > 0
        or avg_carbon_intensity < baseline_intensity * 0.95
    )

    # Test 2: Performance Test — Is carbon intensity significantly below grid average?
    # Must be at least 10% below grid average to count
    performance_test = avg_carbon_intensity < baseline_intensity * 0.90

    # Test 3: Common Practice Test — Is this better than the average session?
    # If this session's intensity is below the scenario average, it's better than common practice
    if scenario_avg_intensity > 0:
        common_practice_test = avg_carbon_intensity < scenario_avg_intensity * 0.95
    else:
        # No scenario average available — use baseline * 0.85 as proxy
        common_practice_test = avg_carbon_intensity < baseline_intensity * 0.85

    score = sum([barrier_test, performance_test, common_practice_test])
    is_additional = score >= 2

    # Generate description
    test_results = []
    if barrier_test:
        if is_vpp_scheduled:
            reason = "VPP调度"
        elif green_ratio > 0:
            reason = f"绿电占比{green_ratio:.1%}"
        else:
            reduction = (1 - avg_carbon_intensity / baseline_intensity) * 100
            reason = f"碳强度低于基准{reduction:.0f}%"
        test_results.append(f"调度测试: 通过 ({reason})")
    else:
        test_results.append(f"调度测试: 未通过 (无绿色行为)")

    if performance_test:
        reduction = (1 - avg_carbon_intensity / baseline_intensity) * 100
        test_results.append(f"性能测试: 碳强度{avg_carbon_intensity:.0f}g/kWh (低于基准{reduction:.0f}%)")
    else:
        test_results.append(f"性能测试: 未通过 (碳强度{avg_carbon_intensity:.0f} ≥ {baseline_intensity*0.90:.0f}g/kWh)")

    if common_practice_test:
        test_results.append(f"惯例测试: 优于{('场景均值' if scenario_avg_intensity > 0 else '基准85%')}")
    else:
        test_results.append(f"惯例测试: 未通过")

    description = f"额外性: {'通过' if is_additional else '未通过'} ({score}/3测试) | " + " | ".join(test_results)

    return AdditionalityResult(
        is_additional=is_additional,
        barrier_test=barrier_test,
        performance_test=performance_test,
        common_practice_test=common_practice_test,
        score=score,
        description=description,
    )
