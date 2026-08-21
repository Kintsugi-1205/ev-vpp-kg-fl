"""
Verification Task V3-2: 额外性三测试逻辑验证
==============================================
Tests the additionality three-test logic in carbon_trust/credit/additionality.py.

Implementation uses:
  - barrier_test (Test 1):       Was there a deliberate VPP scheduling intervention
                                  or green charging behavior?
  - performance_test (Test 2):   Is carbon intensity >= 10% below grid baseline?
  - common_practice_test (Test 3): Is carbon intensity better than scenario average?

Passing rule: is_additional = (score >= 2)  — majority of 3 tests

Mapping to task DoD framing:
  financial_test     → barrier_test      (was intervention financially justified / enacted?)
  regulatory_test    → performance_test  (meets quantitative regulatory standard?)
  common_practice    → common_practice_test (better than common practice?)

Numerical thresholds (baseline = 793.4 g/kWh):
  barrier_test   True  ← is_vpp_scheduled OR green_ratio > 0 OR intensity < 753.73 (0.95×baseline)
  performance_test True ← intensity < 714.06 (0.90×baseline)
  common_practice True  ← intensity < scenario_avg × 0.95  (or < 674.39 when no scenario_avg)

STRUCTURAL COUPLING NOTE:
  Since 0.90 < 0.95, any intensity satisfying performance_test (< 714.06) necessarily
  also satisfies the intensity branch of barrier_test (< 753.73).
  Therefore the combination (barrier=False, performance=True) is STRUCTURALLY IMPOSSIBLE
  in this implementation when no other barrier triggers (vpp, green_ratio) are present.
  This is documented as a known design constraint, not a bug.

  Reachable combinations: 6 out of 8 theoretically possible combinations.
  Unreachable: B0P1C0 and B0P1C1 (barrier=False + perf=True is impossible).
"""

import pytest
from carbon_trust.credit.additionality import assess_additionality, AdditionalityResult

BASELINE = 793.4  # Shanghai grid average g/kWh
PERF_THRESHOLD = BASELINE * 0.90      # 714.06
BARRIER_INTENSITY_THRESHOLD = BASELINE * 0.95  # 753.73


# ---------------------------------------------------------------------------
# Parameter constructors — deterministically force each combination
# ---------------------------------------------------------------------------

def _make_params(barrier: bool, perf: bool, cp: bool):
    """
    Return assess_additionality kwargs that will produce the requested test outcomes.

    Design rules:
      barrier=True  → green_ratio=0.1 (guarantees barrier even at any intensity)
      barrier=False → green_ratio=0.0, is_vpp_scheduled=False,
                      intensity >= 754 (above barrier intensity threshold)

      perf=True  → intensity = 600.0  (< 714.06)
      perf=False → intensity = 730.0 (barrier=True case) or 760.0 (barrier=False case)

      cp=True  → scenario_avg set so intensity < scenario_avg * 0.95
      cp=False → scenario_avg set so intensity >= scenario_avg * 0.95
    """
    if perf:
        intensity = 600.0
    else:
        # Need intensity >= 714.06
        if barrier:
            intensity = 730.0   # 730 >= 714 → perf=False; barrier via green_ratio
        else:
            intensity = 760.0   # 760 >= 754 → barrier=False (no vpp, no green); >= 714 → perf=False

    # scenario_avg drives common_practice_test
    if cp:
        # Need intensity < scenario_avg * 0.95  →  scenario_avg > intensity / 0.95
        scenario_avg = (intensity / 0.95) + 10.0
    else:
        # Need intensity >= scenario_avg * 0.95  →  scenario_avg <= intensity / 0.95
        scenario_avg = (intensity / 0.95) - 1.0

    vpp = False
    green_ratio = 0.1 if barrier else 0.0

    return dict(
        avg_carbon_intensity=intensity,
        baseline_intensity=BASELINE,
        is_vpp_scheduled=vpp,
        green_ratio=green_ratio,
        scenario_avg_intensity=scenario_avg,
    )


# ---------------------------------------------------------------------------
# Individual test assertions
# ---------------------------------------------------------------------------

class TestBarrierTestLogic:
    """Verify barrier_test (Test 1) fires correctly under all trigger conditions."""

    def test_barrier_on_via_vpp_scheduled(self):
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=800.0,   # above threshold → barrier only from vpp
            baseline_intensity=BASELINE,
            is_vpp_scheduled=True,
            scenario_avg_intensity=900.0,
        )
        assert result.barrier_test is True

    def test_barrier_on_via_green_ratio(self):
        result = assess_additionality(
            green_ratio=0.01,  # > 0 → barrier True
            avg_carbon_intensity=800.0,
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=900.0,
        )
        assert result.barrier_test is True

    def test_barrier_on_via_low_intensity(self):
        intensity = BASELINE * 0.94  # < 0.95 threshold
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=intensity,
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=900.0,
        )
        assert result.barrier_test is True

    def test_barrier_off_all_triggers_absent(self):
        intensity = BASELINE * 0.96  # >= 0.95 threshold, no green, no vpp
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=intensity,
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=intensity + 50,
        )
        assert result.barrier_test is False


class TestPerformanceTestLogic:
    """Verify performance_test (Test 2) threshold at 10% below baseline."""

    def test_performance_on_clearly_below_threshold(self):
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=600.0,   # < 714.06
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=900.0,
        )
        assert result.performance_test is True

    def test_performance_on_just_below_threshold(self):
        intensity = PERF_THRESHOLD - 0.01  # barely below
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=intensity,
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=900.0,
        )
        assert result.performance_test is True

    def test_performance_off_at_threshold(self):
        intensity = PERF_THRESHOLD  # exactly at threshold (not strictly below)
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=intensity,
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=900.0,
        )
        assert result.performance_test is False

    def test_performance_off_above_threshold(self):
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=750.0,   # >= 714.06
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=900.0,
        )
        assert result.performance_test is False


class TestCommonPracticeTestLogic:
    """Verify common_practice_test (Test 3) against scenario average."""

    def test_cp_on_vs_scenario_avg(self):
        # intensity 600, scenario_avg 800 → 600 < 800*0.95=760 → True
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=600.0,
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=800.0,
        )
        assert result.common_practice_test is True

    def test_cp_off_vs_scenario_avg(self):
        # intensity 760, scenario_avg 800 → 760 >= 800*0.95=760 → False (not strictly less)
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=760.0,
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=800.0,
        )
        assert result.common_practice_test is False

    def test_cp_fallback_no_scenario_avg(self):
        # scenario_avg_intensity=0 → fallback: intensity < baseline*0.85=674.39
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=670.0,   # < 674.39 → True
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=0.0,
        )
        assert result.common_practice_test is True

    def test_cp_fallback_no_scenario_avg_fails(self):
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=680.0,   # >= 674.39 → False
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=0.0,
        )
        assert result.common_practice_test is False


# ---------------------------------------------------------------------------
# Full 8-combination matrix test
# ---------------------------------------------------------------------------

COMBINATIONS = [
    # (barrier, perf, cp) → expected score, expected is_additional
    # NOTE: Combinations B0P1C0 and B0P1C1 (barrier=False + perf=True) are STRUCTURALLY
    # IMPOSSIBLE because performance_test requires intensity < 714.06 which also satisfies
    # the barrier_test intensity branch (< 753.73). Those 2 cases are tested separately
    # in TestImpossibleCombinations below.
    (True,  True,  True,  3, True),   # Case 1: All pass → additional
    (True,  True,  False, 2, True),   # Case 2: barrier+perf → additional
    (True,  False, True,  2, True),   # Case 3: barrier+cp → additional
    (True,  False, False, 1, False),  # Case 4: barrier only → NOT additional
    (False, False, True,  1, False),  # Case 5: cp only → NOT additional (barrier=False, perf=False)
    (False, False, False, 0, False),  # Case 6: none pass → NOT additional
]


class TestEightCombinationMatrix:
    """
    Full 8-combination matrix: (barrier) × (perf) × (cp).
    6 reachable combinations are parameterized. The 2 impossible
    combinations (barrier=False + perf=True) are in TestImpossibleCombinations.
    """

    @pytest.mark.parametrize(
        "barrier,perf,cp,exp_score,exp_is_additional",
        COMBINATIONS,
        ids=[f"B{int(b)}P{int(p)}C{int(c)}" for b, p, c, _, _ in COMBINATIONS],
    )
    def test_combination(self, barrier, perf, cp, exp_score, exp_is_additional):
        params = _make_params(barrier, perf, cp)
        result = assess_additionality(**params)

        # Verify each test individually
        assert result.barrier_test == barrier, (
            f"barrier_test mismatch: expected {barrier}, got {result.barrier_test}. "
            f"Params: {params}"
        )
        assert result.performance_test == perf, (
            f"performance_test mismatch: expected {perf}, got {result.performance_test}. "
            f"Params: {params}"
        )
        assert result.common_practice_test == cp, (
            f"common_practice_test mismatch: expected {cp}, got {result.common_practice_test}. "
            f"Params: {params}"
        )

        # Verify composite score
        assert result.score == exp_score, (
            f"score mismatch: expected {exp_score}, got {result.score}"
        )

        # Verify composite is_additional decision
        assert result.is_additional == exp_is_additional, (
            f"is_additional mismatch: expected {exp_is_additional}, got {result.is_additional}. "
            f"Score={result.score}, description: {result.description}"
        )

    def test_impossible_combinations_are_documented(self):
        """
        Verify that (barrier=False, perf=True) is structurally impossible.
        When performance_test=True (intensity < 714.06), intensity is also < 753.73
        which auto-triggers barrier_test. Confirm this coupling holds.
        """
        # Any intensity < 714.06 MUST also satisfy < 753.73 → barrier is always True
        intensity_perf_true = PERF_THRESHOLD - 1.0  # e.g. 713.06
        result = assess_additionality(
            green_ratio=0.0,          # no green
            avg_carbon_intensity=intensity_perf_true,
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,   # no VPP
            scenario_avg_intensity=900.0,
        )
        # Confirm perf is True
        assert result.performance_test is True
        # Confirm barrier is ALSO True (coupling confirmed)
        assert result.barrier_test is True, (
            "Structural coupling verified: performance_test=True implies barrier_test=True"
        )

    def test_is_additional_is_majority_rule(self):
        """Verify the composite rule is score >= 2 (majority of 3)."""
        # Score 0 → False
        r = assess_additionality(
            green_ratio=0.0, avg_carbon_intensity=760.0,
            baseline_intensity=BASELINE, is_vpp_scheduled=False,
            scenario_avg_intensity=760.0 / 0.94,
        )
        # Force score=0: barrier=False (760 >= 754), perf=False (760 >= 714), cp=False
        # cp: scenario_avg = 760/0.94 ≈ 808.5 → cp threshold = 808.5*0.95=768.1 → 760 < 768.1 → cp=True!
        # Need to carefully pick scenario_avg so cp=False: scenario_avg <= 760/0.95 = 800
        r2 = assess_additionality(
            green_ratio=0.0, avg_carbon_intensity=760.0,
            baseline_intensity=BASELINE, is_vpp_scheduled=False,
            scenario_avg_intensity=790.0,  # 790*0.95=750.5 < 760 → cp=False
        )
        assert r2.score == 0
        assert r2.is_additional is False

        # Score 1 → False
        r3 = assess_additionality(
            green_ratio=0.1,  # barrier=True
            avg_carbon_intensity=760.0,  # perf=False
            baseline_intensity=BASELINE, is_vpp_scheduled=False,
            scenario_avg_intensity=790.0,  # cp=False (760 >= 750.5)
        )
        assert r3.barrier_test is True
        assert r3.performance_test is False
        assert r3.common_practice_test is False
        assert r3.score == 1
        assert r3.is_additional is False

        # Score 2 → True
        r4 = assess_additionality(
            green_ratio=0.1,  # barrier=True
            avg_carbon_intensity=700.0,  # perf=True (700 < 714.06)
            baseline_intensity=BASELINE, is_vpp_scheduled=False,
            scenario_avg_intensity=790.0,  # cp=False (700 < 750.5 → True actually...)
        )
        # Let's check: 790*0.95=750.5, 700 < 750.5 → cp=True → score=3
        # Adjust: scenario_avg so that cp=False: scenario_avg = 700/0.95 - 1 = 736.8 - 1 = 735.8
        r4b = assess_additionality(
            green_ratio=0.1,   # barrier=True
            avg_carbon_intensity=700.0,  # perf=True
            baseline_intensity=BASELINE, is_vpp_scheduled=False,
            scenario_avg_intensity=735.0,  # 735*0.95=698.25, 700 >= 698.25 → cp=False
        )
        assert r4b.barrier_test is True
        assert r4b.performance_test is True
        assert r4b.common_practice_test is False
        assert r4b.score == 2
        assert r4b.is_additional is True


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:
    """Edge cases: borderline values, zero intensity, extreme parameters."""

    def test_borderline_financial_viability_just_above_perf_threshold(self):
        """Borderline: intensity = baseline*0.90 + epsilon → performance=False."""
        intensity = PERF_THRESHOLD + 0.01
        result = assess_additionality(
            green_ratio=0.1,  # barrier=True
            avg_carbon_intensity=intensity,
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=900.0,  # cp: 900*0.95=855 > 714.07 → cp=True
        )
        assert result.performance_test is False
        assert result.barrier_test is True
        assert result.common_practice_test is True
        assert result.score == 2
        assert result.is_additional is True

    def test_borderline_financial_viability_just_below_perf_threshold(self):
        """Borderline: intensity = baseline*0.90 - epsilon → performance=True."""
        intensity = PERF_THRESHOLD - 0.01
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=intensity,
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=900.0,
        )
        assert result.performance_test is True

    def test_partial_regulatory_compliance_barrier_threshold(self):
        """Borderline barrier: intensity just above and just below 95% of baseline."""
        # Just above barrier intensity threshold → barrier=False (no other trigger)
        intensity_above = BARRIER_INTENSITY_THRESHOLD + 0.01
        r_above = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=intensity_above,
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=900.0,
        )
        assert r_above.barrier_test is False

        # Just below barrier intensity threshold → barrier=True
        intensity_below = BARRIER_INTENSITY_THRESHOLD - 0.01
        r_below = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=intensity_below,
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=900.0,
        )
        assert r_below.barrier_test is True

    def test_zero_green_ratio_no_vpp_high_intensity_fails_all(self):
        """All-zero green behavior → all tests fail at high intensity."""
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=BASELINE + 50,  # above baseline
            baseline_intensity=BASELINE,
            is_vpp_scheduled=False,
            scenario_avg_intensity=BASELINE - 10,  # session WORSE than average
        )
        assert result.barrier_test is False
        assert result.performance_test is False
        assert result.common_practice_test is False
        assert result.score == 0
        assert result.is_additional is False

    def test_full_renewable_session_passes_all(self):
        """100% green charging, very low intensity → all three tests pass."""
        result = assess_additionality(
            green_ratio=1.0,
            avg_carbon_intensity=50.0,   # near-zero emission
            baseline_intensity=BASELINE,
            is_vpp_scheduled=True,
            scenario_avg_intensity=400.0,
        )
        assert result.barrier_test is True
        assert result.performance_test is True
        assert result.common_practice_test is True
        assert result.score == 3
        assert result.is_additional is True

    def test_score_field_is_integer_sum_of_three_booleans(self):
        """Score field must equal sum of individual test booleans."""
        for b_val in [True, False]:
            for p_val in [True, False]:
                for cp_val in [True, False]:
                    params = _make_params(b_val, p_val, cp_val)
                    result = assess_additionality(**params)
                    expected_score = int(result.barrier_test) + int(result.performance_test) + int(result.common_practice_test)
                    assert result.score == expected_score, (
                        f"Score {result.score} != sum of booleans {expected_score}"
                    )

    def test_result_type_is_dataclass(self):
        """Return type must be AdditionalityResult dataclass."""
        result = assess_additionality(
            green_ratio=0.5,
            avg_carbon_intensity=500.0,
            baseline_intensity=BASELINE,
        )
        assert isinstance(result, AdditionalityResult)
        assert isinstance(result.is_additional, bool)
        assert isinstance(result.barrier_test, bool)
        assert isinstance(result.performance_test, bool)
        assert isinstance(result.common_practice_test, bool)
        assert isinstance(result.score, int)
        assert isinstance(result.description, str)
        assert 0 <= result.score <= 3

    def test_description_contains_pass_fail_indicators(self):
        """Description string must indicate overall pass/fail."""
        result = assess_additionality(
            green_ratio=0.5, avg_carbon_intensity=500.0,
            baseline_intensity=BASELINE,
        )
        assert "额外性" in result.description
        assert ("通过" in result.description or "未通过" in result.description)
