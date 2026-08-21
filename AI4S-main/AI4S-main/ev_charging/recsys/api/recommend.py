"""Charging recommendation API — deterministic engine (Layer 1, no LLM).

FastAPI endpoint that accepts user location + constraints and returns
ranked charging station recommendations with cost, carbon, and grade.

Run:
    .venv/bin/uvicorn recsys.api.recommend:app --host 0.0.0.0 --port 8000

Test:
    curl -X POST http://localhost:8000/recommend \\
      -H "Content-Type: application/json" \\
      -d '{"latitude": 31.2304, "longitude": 121.4737, "kwh": 30.0, "preferred_hour": 2}'
"""

from __future__ import annotations

import hashlib
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from ev_charging.recsys.optimizer import (
    CandidatePlan,
    ChargingOptimizer,
    OptimizationResult,
    RankedPlan,
)
from ev_charging.recsys.profile_manager import UserProfileManager
from ev_charging.recsys.protocols import ProfileStore
from ev_charging.recsys.rl.policy_sync import EdgeCloudPolicySync
from ev_charging.recsys.rl.rl_strategy import RLStrategy
from ev_charging.recsys.scoring import UnifiedScorer
from ev_charging.recsys.station import (
    SHANGHAI_DEMO_STATIONS,
    Station,
    UserLocation,
    find_nearby,
)
from ev_charging.recsys.storage.ids import anon_hash
from ev_charging.recsys.storage.strategy_cache import StrategyCache
from ev_charging.recsys.strategy_adjuster import ProfileBasedStrategyAdjuster
from ev_charging.recsys.tariff import TariffModel
from ev_charging.recsys.ci_forecast import get_provider
from ev_charging.recsys.weather import get_weather_provider

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# App with Lifespan
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize dependencies on startup, cleanup on shutdown."""
    # Startup: initialize dependencies and store in app.state
    app.state.tariff = TariffModel()
    app.state.optimizer = ChargingOptimizer(tariff=app.state.tariff)
    app.state.stations = SHANGHAI_DEMO_STATIONS
    app.state.profile_store = None  # Injected via init_profile_dependencies()
    workspace = Path(__file__).resolve().parent.parent / "workspace"
    bundled_policy = Path(__file__).resolve().parent.parent / "rl" / "policy.json"
    app.state.strategy_cache = StrategyCache(workspace / "strategy_cache.jsonl")
    app.state.policy_sync = EdgeCloudPolicySync(
        local_path=workspace / "policy.json",
        cloud_path=workspace / "cloud_policy.json",
        bundled_path=bundled_policy,
    )
    app.state.rl_strategy = RLStrategy(policy_path=str(workspace / "policy.json"))
    yield
    # Shutdown: cleanup (if needed)


app = FastAPI(
    title="VPP-EV Charging Recommendation Engine",
    description="Layer 1: Deterministic cost+carbon optimizer (no LLM)",
    version="0.1.0",
    lifespan=lifespan,
)


def init_profile_dependencies(store, request: Optional[Request] = None) -> None:
    """注入画像依赖（测试 / app startup 调用）。

    Args:
        store: ProfileStore 实例（SqliteProfileStore 等）
        request: FastAPI Request object (optional, for app.state access)
    """
    if request is not None:
        request.app.state.profile_store = store
    else:
        # Fallback for tests without request context
        app.state.profile_store = store


def _get_tariff(request: Request) -> TariffModel:
    return request.app.state.tariff


def _get_optimizer(request: Request) -> ChargingOptimizer:
    return request.app.state.optimizer


def _get_stations(request: Request) -> tuple[Station, ...]:
    return request.app.state.stations


def _get_profile_store(request: Request):
    return request.app.state.profile_store


def _get_strategy_cache(request: Request) -> StrategyCache:
    cache = getattr(request.app.state, "strategy_cache", None)
    if cache is None:
        cache = StrategyCache(Path(__file__).resolve().parent.parent / "workspace" / "strategy_cache.jsonl")
        request.app.state.strategy_cache = cache
    return cache


def _get_policy_sync(request: Request) -> EdgeCloudPolicySync:
    sync = getattr(request.app.state, "policy_sync", None)
    if sync is None:
        workspace = Path(__file__).resolve().parent.parent / "workspace"
        bundled_policy = Path(__file__).resolve().parent.parent / "rl" / "policy.json"
        sync = EdgeCloudPolicySync(
            local_path=workspace / "policy.json",
            cloud_path=workspace / "cloud_policy.json",
            bundled_path=bundled_policy,
        )
        request.app.state.policy_sync = sync
    return sync


def _get_rl_strategy(request: Request) -> RLStrategy:
    strategy = getattr(request.app.state, "rl_strategy", None)
    if strategy is None:
        _get_policy_sync(request)
        workspace = Path(__file__).resolve().parent.parent / "workspace"
        strategy = RLStrategy(policy_path=str(workspace / "policy.json"))
        request.app.state.rl_strategy = strategy
    return strategy


# ---------------------------------------------------------------------------
# Request / Response Models
# ---------------------------------------------------------------------------


class RecommendRequest(BaseModel):
    """Input: user location + charging constraints."""

    latitude: float = Field(..., ge=-90, le=90, description="User latitude (WGS84)")
    longitude: float = Field(..., ge=-180, le=180, description="User longitude (WGS84)")
    kwh: float = Field(30.0, gt=0, le=200, description="Energy to charge (kWh)")
    preferred_hour: Optional[int] = Field(None, ge=0, le=23, description="Preferred start hour (0-23), None = auto")
    max_radius_km: float = Field(10.0, gt=0, le=50, description="Max search radius (km)")
    cost_weight: float = Field(0.5, ge=0, le=1, description="Cost weight (0-1, carbon=1-cost)")
    min_green_ratio: float = Field(0.0, ge=0, le=1, description="Minimum green ratio filter")
    charger_type: Optional[str] = Field(None, description="Filter by charger type: slow/fast/ultra_fast")
    user_id: Optional[str] = Field(None, description="User identifier for profile loading (P4-2)")


class StationResponse(BaseModel):
    """Single station in the recommendation list."""

    station_id: str
    name: str
    distance_km: float
    latitude: float
    longitude: float
    charger_type: str
    rated_power_kw: float
    amenities: list[str]


class RecommendationResponse(BaseModel):
    """Single ranked recommendation."""

    rank: int
    station: StationResponse
    hour: int
    period: str  # peak / flat / valley
    cost_cny: float
    carbon_kg: float
    carbon_intensity_g_kwh: float
    green_ratio: float
    grade: str  # A / B / C
    score: float
    is_pareto: bool
    estimated_duration_hours: float


class RecommendResponse(BaseModel):
    """Complete recommendation result."""

    recommendations: list[RecommendationResponse]
    total_candidates: int
    pareto_count: int
    receipt_id: str
    generated_at: str
    config: dict
    user_hash: Optional[str] = None  # P4-2: anon_hash of user_id (traceability)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _generate_receipt_id(
    lat: float, lon: float, kwh: float, hour: Optional[int], cost_w: float
) -> str:
    """Generate deterministic receipt ID from inputs (traceability)."""
    payload = f"{lat:.6f}|{lon:.6f}|{kwh:.2f}|{hour}|{cost_w:.3f}"
    ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    h = hashlib.sha256(payload.encode()).hexdigest()[:12]
    return f"REC-{ts}-{h}"


def _build_candidate_plans(
    request: Request,
    stations: list,
    kwh: float,
    preferred_hour: Optional[int],
) -> list[CandidatePlan]:
    """Build candidate plans for each station at relevant hours."""
    ci_provider = get_provider()
    tariff = _get_tariff(request)
    plans = []
    for sw in stations:
        s = sw.station
        hours_to_check = (
            [preferred_hour] if preferred_hour is not None
            else [2, 8, 12, 14, 19, 22]
        )
        for hour in hours_to_check:
            reading = ci_provider.get_ci(hour, s.region)
            weather = get_weather_provider().get_weather(hour, s.region)
            plans.append(CandidatePlan(
                station=s,
                hour=hour,
                kwh=kwh,
                ci_g_kwh=reading.ci_g_kwh,
                green_ratio=reading.green_ratio,
                duration_hours=kwh / s.rated_power_kw if s.rated_power_kw > 0 else None,
                distance_km=sw.distance_km,
                preferred_hours=(preferred_hour,) if preferred_hour is not None else (),
                wait_min=round(weather.travel_penalty * 20),
            ))
    return plans


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------


@app.post("/recommend", response_model=RecommendResponse)
async def recommend(req: RecommendRequest, request: Request):
    """Generate ranked charging recommendations.

    Returns a list of (station, hour) combinations ranked by weighted
    cost+carbon score, with Pareto-optimal plans marked.
    """
    user_hash: Optional[str] = anon_hash(req.user_id) if req.user_id else None
    try:
        return await _recommend_online(req, request, user_hash=user_hash)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Online recommendation failed, attempting offline cache fallback: %s", exc)
        cached = _get_strategy_cache(request).latest_for(
            user_key=user_hash,
            location=(req.latitude, req.longitude),
        )
        if cached is None:
            raise
        return RecommendResponse(**cached["response"])


async def _recommend_online(req: RecommendRequest, request: Request, user_hash: Optional[str]) -> RecommendResponse:
    # 1. Validate inputs
    try:
        user = UserLocation(latitude=req.latitude, longitude=req.longitude)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    policy_sync = _get_policy_sync(request)
    sync_status = policy_sync.refresh()
    request.app.state.rl_strategy = RLStrategy(policy_path=sync_status.local_path)

    # 2. Find nearby stations
    nearby = find_nearby(
        _get_stations(request), user,
        max_radius_km=req.max_radius_km,
        available_only=True,
    )
    if not nearby:
        raise HTTPException(
            status_code=404,
            detail=f"No available stations within {req.max_radius_km}km",
        )

    # Optional charger type filter
    if req.charger_type:
        nearby = [
            sw for sw in nearby
            if sw.station.charger_type == req.charger_type
        ]
        if not nearby:
            raise HTTPException(
                status_code=404,
                detail=f"No {req.charger_type} stations within radius",
            )

    # 3. Build candidate plans
    plans = _build_candidate_plans(request, nearby, req.kwh, req.preferred_hour)

    # 4. Determine optimizer weights (profile-aware if user_id provided)
    cost_weight = req.cost_weight
    carbon_weight = 1.0 - req.cost_weight
    time_weight: float = 0.0
    profile = None

    profile_store = _get_profile_store(request)
    if req.user_id and profile_store is not None:
        profile = UserProfileManager(profile_store).get_or_create(req.user_id)
        adjusted = ProfileBasedStrategyAdjuster().adjust_optimizer_params(profile)
        cost_weight = adjusted.get("cost_weight", cost_weight)
        carbon_weight = adjusted.get("carbon_weight", carbon_weight)
        time_weight = adjusted.get("time_weight", time_weight)

    preferred_hour = req.preferred_hour if req.preferred_hour is not None else 12
    weather = get_weather_provider().get_weather(preferred_hour, "shanghai_public")
    ci = get_provider().get_ci(preferred_hour, "shanghai_public")
    tariff_estimate = _get_tariff(request).estimate_cost(req.kwh, preferred_hour, "shanghai_public")
    rl_weights = _get_rl_strategy(request).recommend_weights(
        {
            "soc": 0.5,
            "ci": ci.ci_g_kwh,
            "tariff": tariff_estimate.price_cny_kwh,
            "hours_left": max(preferred_hour, 1),
            "distance": min((sw.distance_km for sw in nearby), default=5.0),
            "availability": max(0.0, 1.0 - weather.travel_penalty),
        },
        profile=profile,
    )

    weights = {
        "carbon": carbon_weight,
        "cost": cost_weight,
        "time": time_weight,
        "distance": rl_weights.get("distance", 1.0 / 6),
        "availability": rl_weights.get("availability", 1.0 / 6),
        "satisfaction": rl_weights.get("satisfaction", 1.0 / 6),
    }

    scorer = UnifiedScorer(
        tariff=_get_tariff(request),
        ci_provider=get_provider(),
        weights=weights,
        max_radius_km=req.max_radius_km,
        preferred_hours=[req.preferred_hour] if req.preferred_hour is not None else None,
    )

    # 5. Optimize
    optimizer = ChargingOptimizer(
        tariff=_get_tariff(request),
        cost_weight=cost_weight,
        carbon_weight=carbon_weight,
        time_weight=time_weight,
        min_green_ratio=req.min_green_ratio,
        scorer=scorer,
        preferred_hours=[req.preferred_hour] if req.preferred_hour is not None else None,
    )
    result = optimizer.rank(plans, apply_green_filter=req.min_green_ratio > 0)

    # 6. Build response
    receipt_id = _generate_receipt_id(
        req.latitude, req.longitude, req.kwh,
        req.preferred_hour, req.cost_weight,
    )

    recommendations = []
    for i, r in enumerate(result.ranked):
        recommendations.append(RecommendationResponse(
            rank=i + 1,
            station=StationResponse(
                station_id=r.station.station_id,
                name=r.station.name,
                distance_km=0.0,
                latitude=r.station.latitude,
                longitude=r.station.longitude,
                charger_type=r.station.charger_type,
                rated_power_kw=r.station.rated_power_kw,
                amenities=list(r.station.amenities),
            ),
            hour=r.hour,
            period=r.period,
            cost_cny=r.cost_cny,
            carbon_kg=r.carbon_kg,
            carbon_intensity_g_kwh=r.carbon_intensity_g_kwh,
            green_ratio=r.green_ratio,
            grade=r.grade,
            score=r.score,
            is_pareto=r.is_pareto,
            estimated_duration_hours=r.plan.estimated_duration_hours,
        ))

    dist_map = {sw.station.station_id: sw.distance_km for sw in nearby}
    for rec in recommendations:
        rec.station.distance_km = dist_map.get(rec.station.station_id, 0.0)

    config = dict(result.config)
    config["distance_weight"] = scorer.weights["distance"]
    config["availability_weight"] = scorer.weights["availability"]
    config["satisfaction_weight"] = scorer.weights["satisfaction"]
    config["policy_source"] = sync_status.source
    config["policy_synced_at"] = sync_status.synced_at
    config["policy_local_path"] = sync_status.local_path

    response = RecommendResponse(
        recommendations=recommendations,
        total_candidates=result.total_candidates,
        pareto_count=len(result.pareto_front),
        receipt_id=receipt_id,
        generated_at=datetime.now(timezone.utc).isoformat(),
        config=config,
        user_hash=user_hash,
    )
    _get_strategy_cache(request).append({
        "user_key": user_hash,
        "location": {"latitude": req.latitude, "longitude": req.longitude},
        "response": response.model_dump(),
    })
    return response


@app.get("/health")
async def health(request: Request):
    """Health check endpoint."""
    policy_status = _get_policy_sync(request).status()
    return {
        "status": "ok",
        "stations": len(_get_stations(request)),
        "tariff_regions": _get_tariff(request).regions,
        "policy": {
            "source": policy_status.source,
            "synced_at": policy_status.synced_at,
            "local_path": policy_status.local_path,
            "cloud_path": policy_status.cloud_path,
        },
    }
