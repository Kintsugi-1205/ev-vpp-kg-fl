"""统一 6 维评分模型 — 碳排/费用/距离/可用性/时间/满意度。

Usage:
    from ev_charging.recsys.scoring import UnifiedScorer, LiveStationData
    from ev_charging.recsys.tariff import TariffModel
    from ev_charging.recsys.ci_forecast import get_provider

    scorer = UnifiedScorer(
        tariff=TariffModel(),
        ci_provider=get_provider(),
        weights={"carbon": 0.2, "cost": 0.2, "distance": 0.15,
                 "availability": 0.15, "time": 0.15, "satisfaction": 0.15},
    )
    breakdown = scorer.score(plan, live=live_data)
    print(breakdown.total_score)  # lower = better
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional, Protocol, Sequence, runtime_checkable

from ev_charging.recsys.tariff import TariffModel

logger = logging.getLogger(__name__)

# ── Canonical dimension order ──
DIMENSIONS = ("carbon", "cost", "distance", "availability", "time", "satisfaction")

# Coal baseline for carbon normalization (g CO2/kWh).
# BUG FIX #4: old baseline_ci=400 caused norm > 1.0 when CI peaked at 520.
COAL_BASELINE_CI = 800.0

# Default max search radius for distance normalization (km).
DEFAULT_MAX_RADIUS_KM = 20.0

# Max circular deviation in hours (half a day).
MAX_CIRCULAR_DEVIATION_HOURS = 12.0


# ---------------------------------------------------------------------------
# Supplementary live station data
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LiveStationData:
    """Bridges the gap between frozen Station and rich live station dicts.

    Carries real-time fields (distance, connector availability, wait time)
    that Station deliberately omits.
    """

    distance_km: float = 0.0
    available_connectors: int = 0
    connector_count: int = 0
    wait_min: int = 0
    max_power_kw: Optional[float] = None


# ---------------------------------------------------------------------------
# Score breakdown
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DimensionScore:
    """A single normalized dimension score."""

    name: str          # dimension name from DIMENSIONS
    raw_value: float   # original unnormalized value
    normalized: float  # [0, 1], lower = better
    weight: float      # weight applied


@dataclass(frozen=True)
class ScoreBreakdown:
    """Complete breakdown of all 6 dimension scores for a candidate."""

    dimensions: tuple[DimensionScore, ...]

    @property
    def total_score(self) -> float:
        """Weighted sum of all normalized dimensions."""
        return sum(d.normalized * d.weight for d in self.dimensions)

    @property
    def by_name(self) -> dict[str, DimensionScore]:
        return {d.name: d for d in self.dimensions}

    def to_dict(self) -> dict:
        """Serialize for JSON output."""
        return {
            d.name: {
                "raw": round(d.raw_value, 4),
                "normalized": round(d.normalized, 4),
                "weight": round(d.weight, 4),
            }
            for d in self.dimensions
        }


# ---------------------------------------------------------------------------
# Satisfaction providers
# ---------------------------------------------------------------------------


@runtime_checkable
class SatisfactionProvider(Protocol):
    """Protocol for looking up historical satisfaction ratings for a station."""

    def get_avg_rating(self, station_id: str) -> Optional[float]:
        """Return average rating [1-5] for station, or None if no data."""
        ...


class NullSatisfactionProvider:
    """No-op provider for cold start (no feedback data)."""

    def get_avg_rating(self, station_id: str) -> Optional[float]:
        return None


class FeedbackSatisfactionProvider:
    """Reads average ratings from JsonlFeedbackLog."""

    def __init__(self, feedback_log=None):
        self._log = feedback_log
        self._cache: dict[str, float] = {}

    def get_avg_rating(self, station_id: str) -> Optional[float]:
        if self._log is None:
            return None
        if station_id in self._cache:
            return self._cache[station_id]
        try:
            events = self._log.read_all()
        except Exception:
            return None
        ratings = [
            float(e.get("rating", e.get("value")))
            for e in events
            if e.get("station_id") == station_id
            and e.get("feedback_type") == "satisfaction_rating"
            and e.get("rating") is not None
        ]
        if not ratings:
            return None
        avg = sum(ratings) / len(ratings)
        self._cache[station_id] = avg
        return avg

    def invalidate_cache(self) -> None:
        self._cache.clear()


# ---------------------------------------------------------------------------
# Unified 6-Dimensional Scorer
# ---------------------------------------------------------------------------


class UnifiedScorer:
    """Unified 6-dimensional scoring for charging recommendations.

    Each dimension is normalized to [0, 1] where **lower = better**.
    Final score = Σ(w_i · d_i).

    Dimensions (canonical order):
        1. carbon      — ci / COAL_BASELINE_CI
        2. cost        — cost / max_cost (peak worst case)
        3. distance    — dist / max_radius
        4. availability— 1 - available/total
        5. time        — circular deviation from preferred hours
        6. satisfaction— 1 - rating/5 (0.5 when no data)
    """

    def __init__(
        self,
        tariff: TariffModel,
        ci_provider=None,
        satisfaction_provider: Optional[SatisfactionProvider] = None,
        weights: Optional[dict[str, float]] = None,
        max_radius_km: float = DEFAULT_MAX_RADIUS_KM,
        preferred_hours: Optional[Sequence[int]] = None,
        coal_baseline_ci: float = COAL_BASELINE_CI,
    ):
        self._tariff = tariff
        self._ci = ci_provider
        self._satisfaction = satisfaction_provider or NullSatisfactionProvider()
        self._max_radius = max_radius_km
        self._preferred_hours = tuple(preferred_hours or [])
        self._coal_baseline = coal_baseline_ci
        self._weights = self._validate_weights(
            weights or {d: 1.0 / len(DIMENSIONS) for d in DIMENSIONS}
        )
        # Pre-compute max price across all regions (public API, no private access)
        self._max_price = self._compute_max_price()

    # ---- Weight helpers ----

    def _validate_weights(self, weights: dict[str, float]) -> dict[str, float]:
        """Normalize weights to sum to 1.0, clamping negatives to 0."""
        clean = {d: max(0.0, float(weights.get(d, 0.0))) for d in DIMENSIONS}
        total = sum(clean.values())
        if total <= 0:
            uniform = 1.0 / len(DIMENSIONS)
            return {d: uniform for d in DIMENSIONS}
        return {d: v / total for d, v in clean.items()}

    @property
    def weights(self) -> dict[str, float]:
        return dict(self._weights)

    # ---- Price normalization ----

    def _compute_max_price(self) -> float:
        """Max peak price across all regions via public API.

        BUG FIX #5: old code reached into TariffModel._tariffs private attr.
        """
        max_price = 0.0
        try:
            for region in self._tariff.regions:
                tariff = self._tariff.get_tariff(region)
                max_price = max(max_price, tariff.peak.price_cny_kwh)
        except Exception:
            max_price = 1.5  # safe fallback
        return max_price if max_price > 0 else 1.5

    # ---- Individual normalizers (all return [0, 1], lower = better) ----

    def norm_carbon(self, ci_g_kwh: float) -> float:
        """Carbon: ci / coal_baseline. Clamped to [0, 1]."""
        if self._coal_baseline <= 0:
            return 0.0
        return min(ci_g_kwh / self._coal_baseline, 1.0)

    def norm_cost(self, cost_cny: float, kwh: float) -> float:
        """Cost: cost / max_cost. Clamped to [0, 1]."""
        max_cost = kwh * self._max_price
        if max_cost <= 0:
            return 0.0
        return min(cost_cny / max_cost, 1.0)

    def norm_distance(self, distance_km: float) -> float:
        """Distance: dist / max_radius. Clamped to [0, 1]."""
        if self._max_radius <= 0:
            return 0.0
        return min(distance_km / self._max_radius, 1.0)

    def norm_availability(self, available: int, total: int) -> float:
        """Availability: 1 - available/total.

        total=0 → 1.0 (worst). available=total → 0.0 (best).
        """
        if total <= 0:
            return 1.0
        return 1.0 - min(available / total, 1.0)

    def norm_time(
        self,
        hour: int,
        preferred_hours: Optional[Sequence[int]] = None,
    ) -> float:
        """Time match: circular deviation / 12. No preferred hours → 0.0."""
        ph = preferred_hours or self._preferred_hours
        if not ph:
            return 0.0
        dists = [min(abs(hour - h), 24 - abs(hour - h)) for h in ph]
        return min(dists) / MAX_CIRCULAR_DEVIATION_HOURS

    def norm_satisfaction(self, station_id: str) -> float:
        """Satisfaction: 1 - rating/5. No data → 0.5 (neutral)."""
        rating = self._satisfaction.get_avg_rating(station_id)
        if rating is None:
            return 0.5
        return 1.0 - min(max(rating, 1.0), 5.0) / 5.0

    # ---- Main scoring ----

    def score(
        self,
        plan,
        live: Optional[LiveStationData] = None,
        weights_override: Optional[dict[str, float]] = None,
    ) -> ScoreBreakdown:
        """Score a single CandidatePlan across all 6 dimensions.

        Args:
            plan: A CandidatePlan (from optimizer.py).
            live: Optional live station data (distance, availability).
            weights_override: Optional per-call weight override.

        Returns:
            ScoreBreakdown with all 6 dimension scores.
        """
        from ev_charging.recsys.station import Station

        w = self._validate_weights(weights_override) if weights_override else self._weights
        live = live or LiveStationData()

        # Compute cost via tariff
        cost_estimate = self._tariff.estimate_cost(
            kwh=plan.kwh, hour=plan.hour, region=plan.station.region
        )

        dims: list[DimensionScore] = []

        # 1. Carbon
        carbon_norm = self.norm_carbon(plan.ci_g_kwh)
        dims.append(DimensionScore("carbon", plan.ci_g_kwh, carbon_norm, w["carbon"]))

        # 2. Cost
        cost_norm = self.norm_cost(cost_estimate.cost_cny, plan.kwh)
        dims.append(DimensionScore("cost", cost_estimate.cost_cny, cost_norm, w["cost"]))

        # 3. Distance
        dist_km = live.distance_km if live.distance_km > 0 else getattr(plan, "distance_km", 0.0)
        dist_norm = self.norm_distance(dist_km)
        dims.append(DimensionScore("distance", dist_km, dist_norm, w["distance"]))

        # 4. Availability
        avail_count = live.available_connectors
        total_count = live.connector_count
        if total_count == 0:
            # Fallback: use CandidatePlan fields, then Station.available bool
            avail_count = getattr(plan, "available_connectors", 0)
            total_count = getattr(plan, "connector_count", 0)
        if total_count == 0:
            # Final fallback: Station.available bool
            avail_count = 1 if plan.station.available else 0
            total_count = 1
        avail_norm = self.norm_availability(avail_count, total_count)
        dims.append(DimensionScore("availability", avail_count, avail_norm, w["availability"]))

        # 5. Time match
        preferred = getattr(plan, "preferred_hours", None) or self._preferred_hours
        time_norm = self.norm_time(plan.hour, preferred)
        dims.append(DimensionScore("time", plan.hour, time_norm, w["time"]))

        # 6. Satisfaction
        sat_norm = self.norm_satisfaction(plan.station.station_id)
        rating = self._satisfaction.get_avg_rating(plan.station.station_id)
        sat_raw = rating if rating is not None else 0.5
        dims.append(DimensionScore("satisfaction", sat_raw, sat_norm, w["satisfaction"]))

        return ScoreBreakdown(dimensions=tuple(dims))
