"""Tests for UnifiedScorer — 6-dimensional scoring model."""

from __future__ import annotations

import pytest

from ev_charging.recsys.scoring import (
    COAL_BASELINE_CI,
    DEFAULT_MAX_RADIUS_KM,
    DIMENSIONS,
    DimensionScore,
    FeedbackSatisfactionProvider,
    LiveStationData,
    NullSatisfactionProvider,
    ScoreBreakdown,
    UnifiedScorer,
)
from ev_charging.recsys.station import Station
from ev_charging.recsys.tariff import TariffModel


# ── Fixtures ──


@pytest.fixture
def tariff():
    return TariffModel()


@pytest.fixture
def scorer(tariff):
    return UnifiedScorer(tariff=tariff)


@pytest.fixture
def sample_station():
    return Station(
        station_id="SH-TEST-001",
        name="测试充电站",
        latitude=31.23,
        longitude=121.47,
        charger_type="fast",
        rated_power_kw=60.0,
        region="shanghai_public",
        available=True,
    )


@pytest.fixture
def sample_plan(sample_station):
    from ev_charging.recsys.optimizer import CandidatePlan
    return CandidatePlan(
        station=sample_station,
        hour=14,
        kwh=30.0,
        ci_g_kwh=350.0,
        green_ratio=0.45,
        distance_km=3.5,
        available_connectors=2,
        connector_count=4,
    )


# ── Normalizer tests ──


class TestNormalizers:
    def test_norm_carbon_zero(self, scorer):
        assert scorer.norm_carbon(0.0) == 0.0

    def test_norm_carbon_coal_baseline(self, scorer):
        """CI = 800 → normalized = 1.0."""
        assert scorer.norm_carbon(COAL_BASELINE_CI) == 1.0

    def test_norm_carbon_clamped(self, scorer):
        """CI > 800 → clamped to 1.0 (BUG FIX #4)."""
        assert scorer.norm_carbon(1000.0) == 1.0

    def test_norm_carbon_typical(self, scorer):
        """CI = 400 → 0.5."""
        assert abs(scorer.norm_carbon(400.0) - 0.5) < 0.001

    def test_norm_cost_zero(self, scorer):
        assert scorer.norm_cost(0.0, 30.0) == 0.0

    def test_norm_cost_peak_worst(self, scorer):
        """Peak cost should be close to 1.0."""
        max_price = scorer._max_price
        cost = 30.0 * max_price
        assert abs(scorer.norm_cost(cost, 30.0) - 1.0) < 0.01

    def test_norm_cost_clamped(self, scorer):
        """Cost exceeding max → clamped to 1.0 (BUG FIX #5)."""
        assert scorer.norm_cost(9999.0, 30.0) == 1.0

    def test_norm_distance_zero(self, scorer):
        assert scorer.norm_distance(0.0) == 0.0

    def test_norm_distance_max(self, scorer):
        assert scorer.norm_distance(DEFAULT_MAX_RADIUS_KM) == 1.0

    def test_norm_distance_clamped(self, scorer):
        assert scorer.norm_distance(50.0) == 1.0

    def test_norm_availability_all_free(self, scorer):
        assert scorer.norm_availability(4, 4) == 0.0

    def test_norm_availability_all_busy(self, scorer):
        assert scorer.norm_availability(0, 4) == 1.0

    def test_norm_availability_half(self, scorer):
        assert abs(scorer.norm_availability(2, 4) - 0.5) < 0.001

    def test_norm_availability_no_connectors(self, scorer):
        """total=0 → worst case 1.0."""
        assert scorer.norm_availability(0, 0) == 1.0

    def test_norm_time_no_preferred(self, scorer):
        """No preferred hours → 0.0 (no penalty)."""
        assert scorer.norm_time(14) == 0.0

    def test_norm_time_exact_match(self, scorer):
        """Exact match → 0.0."""
        assert scorer.norm_time(14, [14]) == 0.0

    def test_norm_time_6h_off(self, scorer):
        """6 hours off → 0.5."""
        assert abs(scorer.norm_time(14, [8]) - 6.0 / 12.0) < 0.001

    def test_norm_time_circular(self, scorer):
        """Circular: hour=1, preferred=23 → distance=2."""
        assert abs(scorer.norm_time(1, [23]) - 2.0 / 12.0) < 0.001

    def test_norm_satisfaction_no_data(self, scorer):
        """No data → 0.5 (neutral)."""
        assert scorer.norm_satisfaction("nonexistent") == 0.5

    def test_norm_satisfaction_5star(self):
        """5-star → 0.0 (best)."""
        from ev_charging.recsys.tariff import TariffModel

        class MockProvider:
            def get_avg_rating(self, sid):
                return 5.0

        s = UnifiedScorer(tariff=TariffModel(), satisfaction_provider=MockProvider())
        assert s.norm_satisfaction("any") == 0.0

    def test_norm_satisfaction_1star(self):
        """1-star → 0.8 (worst)."""
        from ev_charging.recsys.tariff import TariffModel

        class MockProvider:
            def get_avg_rating(self, sid):
                return 1.0

        s = UnifiedScorer(tariff=TariffModel(), satisfaction_provider=MockProvider())
        assert abs(s.norm_satisfaction("any") - 0.8) < 0.001


# ── Weight validation tests ──


class TestWeightValidation:
    def test_uniform_weights(self, tariff):
        s = UnifiedScorer(tariff=tariff)
        w = s.weights
        assert len(w) == len(DIMENSIONS)
        assert abs(sum(w.values()) - 1.0) < 0.001

    def test_custom_weights_normalized(self, tariff):
        s = UnifiedScorer(tariff=tariff, weights={"carbon": 2.0, "cost": 2.0})
        w = s.weights
        assert abs(sum(w.values()) - 1.0) < 0.001
        # carbon and cost should be equal, others should be 0
        assert abs(w["carbon"] - w["cost"]) < 0.001

    def test_all_zero_weights_fallback(self, tariff):
        """All-zero → uniform fallback."""
        s = UnifiedScorer(tariff=tariff, weights={d: 0.0 for d in DIMENSIONS})
        w = s.weights
        assert abs(sum(w.values()) - 1.0) < 0.001
        for d in DIMENSIONS:
            assert abs(w[d] - 1.0 / len(DIMENSIONS)) < 0.001

    def test_negative_weights_clamped(self, tariff):
        """Negative weights → clamped to 0."""
        s = UnifiedScorer(tariff=tariff, weights={"carbon": -1.0, "cost": 1.0})
        w = s.weights
        assert w["carbon"] == 0.0 or abs(w["carbon"]) < 0.001


# ── Score tests ──


class TestScore:
    def test_score_returns_breakdown(self, scorer, sample_plan):
        breakdown = scorer.score(sample_plan)
        assert isinstance(breakdown, ScoreBreakdown)
        assert len(breakdown.dimensions) == len(DIMENSIONS)

    def test_score_all_dims_present(self, scorer, sample_plan):
        breakdown = scorer.score(sample_plan)
        names = {d.name for d in breakdown.dimensions}
        assert names == set(DIMENSIONS)

    def test_score_total_in_range(self, scorer, sample_plan):
        breakdown = scorer.score(sample_plan)
        assert 0.0 <= breakdown.total_score <= 1.0

    def test_score_with_live_data(self, scorer, sample_plan):
        live = LiveStationData(
            distance_km=2.0,
            available_connectors=3,
            connector_count=4,
        )
        breakdown = scorer.score(sample_plan, live=live)
        by_name = breakdown.by_name
        # Distance: 2/20 = 0.1
        assert abs(by_name["distance"].normalized - 0.1) < 0.001
        # Availability: 1 - 3/4 = 0.25
        assert abs(by_name["availability"].normalized - 0.25) < 0.001

    def test_score_with_weights_override(self, scorer, sample_plan):
        """Carbon-only scoring should heavily weight carbon."""
        override = {"carbon": 1.0}
        breakdown = scorer.score(sample_plan, weights_override=override)
        by_name = breakdown.by_name
        # Carbon weight should be 1.0, others 0.0
        assert by_name["carbon"].weight == 1.0
        assert by_name["cost"].weight == 0.0

    def test_score_to_dict(self, scorer, sample_plan):
        breakdown = scorer.score(sample_plan)
        d = breakdown.to_dict()
        assert set(d.keys()) == set(DIMENSIONS)
        for dim_name, vals in d.items():
            assert "raw" in vals
            assert "normalized" in vals
            assert "weight" in vals

    def test_score_low_carbon_better(self, tariff, sample_station):
        """Lower CI → lower score (better)."""
        from ev_charging.recsys.optimizer import CandidatePlan

        scorer = UnifiedScorer(tariff=tariff, weights={"carbon": 1.0})
        low_ci = CandidatePlan(station=sample_station, hour=14, kwh=30, ci_g_kwh=150)
        high_ci = CandidatePlan(station=sample_station, hour=14, kwh=30, ci_g_kwh=600)
        assert scorer.score(low_ci).total_score < scorer.score(high_ci).total_score

    def test_score_cold_start_satisfaction(self, scorer, sample_plan):
        """No satisfaction data → 0.5 neutral."""
        breakdown = scorer.score(sample_plan)
        by_name = breakdown.by_name
        assert abs(by_name["satisfaction"].normalized - 0.5) < 0.001


# ── fuse_weights_6d tests ──


class TestFuseWeights6d:
    def test_profile_only(self):
        from ev_charging.recsys.preference_fusion import fuse_weights_6d

        profile = {d: 1.0 / 6 for d in DIMENSIONS}
        result = fuse_weights_6d(profile)
        assert abs(sum(result.values()) - 1.0) < 0.001

    def test_explicit_overrides_profile(self):
        from ev_charging.recsys.preference_fusion import fuse_weights_6d

        profile = {d: 1.0 / 6 for d in DIMENSIONS}
        explicit = {"carbon": 0.5}  # override carbon
        result = fuse_weights_6d(profile, explicit_weights=explicit)
        # carbon should dominate
        assert result["carbon"] > result["cost"]

    def test_rl_middle_priority(self):
        from ev_charging.recsys.preference_fusion import fuse_weights_6d

        profile = {d: 1.0 / 6 for d in DIMENSIONS}
        rl = {"distance": 0.4}
        result = fuse_weights_6d(profile, rl_weights=rl)
        # RL distance should override profile
        assert result["distance"] > 1.0 / 6

    def test_explicit_beats_rl(self):
        from ev_charging.recsys.preference_fusion import fuse_weights_6d

        profile = {d: 1.0 / 6 for d in DIMENSIONS}
        rl = {"carbon": 0.3}
        explicit = {"carbon": 0.8}
        result = fuse_weights_6d(profile, rl_weights=rl, explicit_weights=explicit)
        # explicit should win
        # After normalization, carbon should be the dominant weight
        assert result["carbon"] == max(result.values())

    def test_none_explicit_falls_through(self):
        from ev_charging.recsys.preference_fusion import fuse_weights_6d

        profile = {d: 1.0 / 6 for d in DIMENSIONS}
        explicit = {"carbon": None}  # None = not expressed
        rl = {"carbon": 0.5}
        result = fuse_weights_6d(profile, rl_weights=rl, explicit_weights=explicit)
        # None explicit → should fall through to RL
        assert result["carbon"] > 1.0 / 6
