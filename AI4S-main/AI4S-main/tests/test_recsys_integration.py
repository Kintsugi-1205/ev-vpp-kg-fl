"""
Phase 21A: 层1确定性推荐引擎 — 端到端集成测试
=============================================
验证完整推荐链路: Station → Tariff → Optimizer → API → Receipt溯源。

测试策略:
  - 固定 CI fixture (确定性碳强度数据)
  - 固定 station fixture (上海示范区站点)
  - 验证推荐结果确定性可复现
  - 验证 receipt_id 溯源链完整
  - 验证谷时 vs 峰时成本节约 ≥ 15% (KPI)
"""

import asyncio
import hashlib
from pathlib import Path
from unittest.mock import Mock

import pytest

from ev_charging.recsys.api.recommend import (
    RecommendRequest,
    RecommendResponse,
    recommend,
)
from ev_charging.recsys.optimizer import (
    CandidatePlan,
    ChargingOptimizer,
)
from ev_charging.recsys.station import (
    SHANGHAI_DEMO_STATIONS,
    Station,
    UserLocation,
    distance_to_station,
    find_nearby,
    haversine_km,
)
from ev_charging.recsys.tariff import TariffModel


def _make_mock_request():
    """Create a mock FastAPI Request object for testing."""
    from ev_charging.recsys.api.recommend import app
    from ev_charging.recsys.tariff import TariffModel
    from ev_charging.recsys.optimizer import ChargingOptimizer

    # Initialize app state if not already done
    if not hasattr(app.state, 'tariff'):
        app.state.tariff = TariffModel()
    if not hasattr(app.state, 'optimizer'):
        app.state.optimizer = ChargingOptimizer(tariff=app.state.tariff)
    if not hasattr(app.state, 'stations'):
        app.state.stations = SHANGHAI_DEMO_STATIONS
    if not hasattr(app.state, 'profile_store'):
        app.state.profile_store = None

    mock_req = Mock()
    mock_req.app = app
    return mock_req


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

PEOPLE_SQUARE = UserLocation(latitude=31.2304, longitude=121.4737)

# 固定 CI profile (确定性, 不依赖外部数据)
FIXED_CI_PROFILE = {
    "valley": {"ci": 150.0, "green": 0.85},
    "flat":   {"ci": 350.0, "green": 0.45},
    "peak":   {"ci": 520.0, "green": 0.20},
}


def _build_candidate_plans_fixed(stations, kwh, hours):
    """Build candidate plans with FIXED_CI_PROFILE for deterministic testing."""
    tariff = TariffModel()
    plans = []
    for s in stations:
        for hour in hours:
            period = tariff.get_period(hour, s.region)
            ci_data = FIXED_CI_PROFILE[period.name]
            plans.append(CandidatePlan(
                station=s,
                hour=hour,
                kwh=kwh,
                ci_g_kwh=ci_data["ci"],
                green_ratio=ci_data["green"],
            ))
    return plans


# ---------------------------------------------------------------------------
# Test: Station Module
# ---------------------------------------------------------------------------

class TestStationModule:
    """充电站数据模型和地理计算验证。"""

    @pytest.mark.unit
    def test_haversine_known_distance(self):
        """外滩 → 陆家嘴 ≈ 1.2km (已知距离验证)。"""
        d = haversine_km(31.2400, 121.4900, 31.2363, 121.5015)
        assert 0.8 < d < 2.0, f"Expected ~1.2km, got {d:.2f}km"

    @pytest.mark.unit
    def test_station_validation_rejects_bad_lat(self):
        """纬度超出范围应抛异常。"""
        with pytest.raises(ValueError, match="latitude"):
            Station(
                station_id="BAD", name="bad",
                latitude=91.0, longitude=121.0,
            )

    @pytest.mark.unit
    def test_station_validation_rejects_bad_charger(self):
        """无效充电器类型应抛异常。"""
        with pytest.raises(ValueError, match="charger_type"):
            Station(
                station_id="BAD", name="bad",
                latitude=31.0, longitude=121.0,
                charger_type="invalid",
            )

    @pytest.mark.unit
    def test_find_nearby_excludes_unavailable(self):
        """find_nearby 应排除 available=False 的站点。"""
        nearby = find_nearby(
            SHANGHAI_DEMO_STATIONS, PEOPLE_SQUARE,
            max_radius_km=15.0, available_only=True,
        )
        ids = [sw.station.station_id for sw in nearby]
        assert "SH-MH-001" not in ids, "Unavailable station should be excluded"

    @pytest.mark.unit
    def test_find_nearby_sorted_by_distance(self):
        """结果应按距离升序排列。"""
        nearby = find_nearby(
            SHANGHAI_DEMO_STATIONS, PEOPLE_SQUARE,
            max_radius_km=15.0, available_only=True,
        )
        distances = [sw.distance_km for sw in nearby]
        assert distances == sorted(distances), "Results must be sorted by distance"


# ---------------------------------------------------------------------------
# Test: Tariff Module
# ---------------------------------------------------------------------------

class TestTariffModule:
    """分时电价模型验证。"""

    @pytest.mark.unit
    def test_valley_cheaper_than_peak(self):
        """谷时电价必须低于峰时。"""
        m = TariffModel()
        valley = m.estimate_cost(kwh=30.0, hour=2, region="shanghai_public")
        peak = m.estimate_cost(kwh=30.0, hour=19, region="shanghai_public")
        assert valley.cost_cny < peak.cost_cny, "Valley must be cheaper than peak"

    @pytest.mark.unit
    def test_cost_saving_meets_kpi(self):
        """谷时 vs 峰时成本节约 ≥ 15% (KPI要求)。"""
        m = TariffModel()
        valley = m.estimate_cost(kwh=30.0, hour=2, region="shanghai_public")
        peak = m.estimate_cost(kwh=30.0, hour=19, region="shanghai_public")
        saving_pct = (peak.cost_cny - valley.cost_cny) / peak.cost_cny * 100
        assert saving_pct >= 15.0, f"Saving {saving_pct:.1f}% < KPI 15%"

    @pytest.mark.unit
    def test_negative_kwh_rejected(self):
        """负充电量应被拒绝。"""
        m = TariffModel()
        with pytest.raises(ValueError, match="kwh"):
            m.estimate_cost(kwh=-5.0, hour=10, region="shanghai_public")

    @pytest.mark.unit
    def test_default_region_fallback(self):
        """未知区域应回退到 default。"""
        m = TariffModel()
        result = m.estimate_cost(kwh=30.0, hour=10, region="unknown_city")
        assert result.region == "unknown_city"  # Region label preserved
        assert result.cost_cny > 0


# ---------------------------------------------------------------------------
# Test: Optimizer Module
# ---------------------------------------------------------------------------

class TestOptimizerModule:
    """多目标优化器验证。"""

    @pytest.mark.unit
    def test_deterministic_output(self):
        """相同输入必须产生完全相同的输出（确定性验证）。"""
        stations = [s for s in SHANGHAI_DEMO_STATIONS if s.available][:3]
        plans = _build_candidate_plans_fixed(stations, kwh=30.0, hours=[2, 12, 19])
        opt = ChargingOptimizer(cost_weight=0.5, carbon_weight=0.5)

        r1 = opt.rank(plans)
        r2 = opt.rank(plans)

        assert len(r1.ranked) == len(r2.ranked)
        for a, b in zip(r1.ranked, r2.ranked):
            assert a.score == b.score, f"Non-deterministic: {a.score} vs {b.score}"
            assert a.cost_cny == b.cost_cny

    @pytest.mark.unit
    def test_valley_ranked_higher_than_peak(self):
        """谷时方案应排在峰时之前。"""
        stations = [s for s in SHANGHAI_DEMO_STATIONS if s.available][:2]
        plans = _build_candidate_plans_fixed(stations, kwh=30.0, hours=[2, 19])
        opt = ChargingOptimizer(cost_weight=0.5, carbon_weight=0.5)
        result = opt.rank(plans)

        top = result.ranked[0]
        assert top.hour == 2, f"Valley hour (2) should rank first, got hour {top.hour}"

    @pytest.mark.unit
    def test_pareto_front_non_empty(self):
        """Pareto 前沿不应为空。"""
        stations = [s for s in SHANGHAI_DEMO_STATIONS if s.available]
        plans = _build_candidate_plans_fixed(stations, kwh=30.0, hours=[2, 12, 19])
        opt = ChargingOptimizer(cost_weight=0.5, carbon_weight=0.5)
        result = opt.rank(plans)
        assert len(result.pareto_front) > 0, "Pareto front should not be empty"

    @pytest.mark.unit
    def test_carbon_heavy_prefers_low_ci(self):
        """碳权重高时应优先低 CI 方案。"""
        stations = [s for s in SHANGHAI_DEMO_STATIONS if s.available][:2]
        plans = _build_candidate_plans_fixed(stations, kwh=30.0, hours=[2, 19])
        opt = ChargingOptimizer(cost_weight=0.2, carbon_weight=0.8)
        result = opt.rank(plans)

        top = result.ranked[0]
        assert top.carbon_intensity_g_kwh == 150.0, (
            f"Carbon-heavy should pick CI=150, got {top.carbon_intensity_g_kwh}"
        )


# ---------------------------------------------------------------------------
# Test: API Endpoint
# ---------------------------------------------------------------------------

class TestRecommendAPI:
    """推荐 API 端到端验证。"""

    @pytest.mark.integration
    def test_recommend_returns_valid_response(self):
        """POST /recommend 应返回完整的有效响应。"""
        req = RecommendRequest(
            latitude=31.2304, longitude=121.4737,
            kwh=30.0, preferred_hour=2, cost_weight=0.5,
        )
        result = asyncio.run(recommend(req, _make_mock_request()))

        assert isinstance(result, RecommendResponse)
        assert len(result.recommendations) > 0
        assert result.total_candidates > 0
        assert result.receipt_id.startswith("REC-")
        assert result.generated_at  # Non-empty timestamp

    @pytest.mark.integration
    def test_recommend_receipt_id_deterministic(self):
        """相同输入应生成相同的 receipt_id（溯源确定性）。"""
        req = RecommendRequest(
            latitude=31.2304, longitude=121.4737,
            kwh=30.0, preferred_hour=2, cost_weight=0.5,
        )
        r1 = asyncio.run(recommend(req, _make_mock_request()))
        r2 = asyncio.run(recommend(req, _make_mock_request()))

        # receipt_id includes timestamp, so compare the hash portion
        hash1 = r1.receipt_id.split("-")[-1]
        hash2 = r2.receipt_id.split("-")[-1]
        assert hash1 == hash2, f"Receipt hash mismatch: {hash1} vs {hash2}"

    @pytest.mark.integration
    def test_recommend_includes_required_fields(self):
        """每个推荐项必须包含完整字段（溯源完整度验证）。"""
        req = RecommendRequest(
            latitude=31.2304, longitude=121.4737,
            kwh=30.0, cost_weight=0.5,
        )
        result = asyncio.run(recommend(req, _make_mock_request()))

        required_fields = [
            "rank", "station", "hour", "period", "cost_cny",
            "carbon_kg", "carbon_intensity_g_kwh", "green_ratio",
            "grade", "score", "is_pareto", "estimated_duration_hours",
        ]
        for rec in result.recommendations:
            for field in required_fields:
                assert hasattr(rec, field), f"Missing field: {field}"
                val = getattr(rec, field)
                assert val is not None, f"Field {field} is None"

    @pytest.mark.integration
    def test_recommend_no_stations_returns_404(self):
        """无可用站点时应返回 404。"""
        from fastapi import HTTPException
        req = RecommendRequest(
            latitude=0.0, longitude=0.0,  # Middle of ocean
            kwh=30.0, max_radius_km=1.0,
        )
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(recommend(req, _make_mock_request()))
        assert exc_info.value.status_code == 404

    @pytest.mark.integration
    def test_recommend_traceability_completeness(self):
        """溯源完整度 ≥ 98% (KPI验证)。

        每条推荐必须包含:
        - receipt_id (计算溯源)
        - station_id (站点溯源)
        - cost_cny (费用溯源)
        - carbon_kg (碳溯源)
        - grade (信用分级溯源)
        """
        req = RecommendRequest(
            latitude=31.2304, longitude=121.4737,
            kwh=30.0, cost_weight=0.5,
        )
        result = asyncio.run(recommend(req, _make_mock_request()))

        traceable_fields = ["station", "cost_cny", "carbon_kg", "grade", "receipt_id"]
        total_fields = len(result.recommendations) * len(traceable_fields)
        present_fields = 0

        for rec in result.recommendations:
            if rec.station and rec.station.station_id:
                present_fields += 1
            if rec.cost_cny is not None and rec.cost_cny >= 0:
                present_fields += 1
            if rec.carbon_kg is not None and rec.carbon_kg >= 0:
                present_fields += 1
            if rec.grade in ("A", "B", "C"):
                present_fields += 1
            present_fields += 1  # receipt_id always present

        completeness = present_fields / total_fields * 100
        assert completeness >= 98.0, (
            f"Traceability {completeness:.1f}% < KPI 98%"
        )
