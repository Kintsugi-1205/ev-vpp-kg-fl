"""Multi-objective charging optimizer: cost + carbon Pareto ranking.

Takes candidate (station, hour) combinations and ranks them by a weighted
combination of charging cost and carbon footprint. Supports both weighted
scoring and Pareto-front extraction.

Usage:
    from ev_charging.recsys.optimizer import ChargingOptimizer, CandidatePlan

    optimizer = ChargingOptimizer(cost_weight=0.5, carbon_weight=0.5)
    plans = [
        CandidatePlan(station=station_a, hour=14, kwh=30, ci_g_kwh=450),
        CandidatePlan(station=station_b, hour=2, kwh=30, ci_g_kwh=180),
    ]
    ranked = optimizer.rank(plans)
    for r in ranked:
        print(f"{r.station.name} @ {r.hour}:00  ¥{r.cost_cny:.1f}  {r.carbon_kg:.2f}kg  score={r.score:.3f}")
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

import yaml

from ev_charging.recsys.station import Station
from ev_charging.recsys.tariff import TariffModel

logger = logging.getLogger(__name__)

# Module-level config path
_CONFIG_DIR = Path(__file__).resolve().parent / "config"
_DEFAULT_CONFIG = _CONFIG_DIR / "recsys.yaml"


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CandidatePlan:
    """A candidate charging plan: one station + one time + one energy amount.

    This is the input to the optimizer — describes "what if I charge here,
    at this time, for this much energy?"
    """

    station: Station
    hour: int  # 0-23, when charging starts
    kwh: float  # Energy to charge
    ci_g_kwh: float  # Carbon intensity at that time (g CO2/kWh, consumption side)
    green_ratio: float = 0.0  # 0.0-1.0, fraction of renewable energy
    duration_hours: Optional[float] = None  # If None, estimated from power

    # --- 6-dim scoring extensions (all optional, backward compat) ---
    distance_km: float = 0.0  # haversine or routing distance
    available_connectors: int = 0  # live connector count
    connector_count: int = 0  # total connectors
    wait_min: int = 0  # estimated wait time
    preferred_hours: tuple = ()  # user's preferred charging hours (0-23)
    satisfaction_rating: Optional[float] = None  # historical avg rating [1-5]

    @property
    def estimated_duration_hours(self) -> float:
        """Estimate charging duration from energy and station power."""
        if self.duration_hours is not None:
            return self.duration_hours
        if self.station.rated_power_kw > 0:
            return self.kwh / self.station.rated_power_kw
        return 0.0


@dataclass(frozen=True)
class RankedPlan:
    """Optimizer output: a candidate plan with computed cost, carbon, and score."""

    plan: CandidatePlan
    cost_cny: float  # Total cost in CNY
    carbon_kg: float  # Total carbon in kg CO2
    carbon_intensity_g_kwh: float  # g CO2/kWh (as given)
    period: str  # "peak" / "flat" / "valley"
    green_ratio: float  # 0.0-1.0
    grade: str  # "A" / "B" / "C" (based on CI percentile)
    score: float  # Weighted score (lower = better)
    is_pareto: bool = False  # True if on Pareto front
    pareto_rank: int = 0  # 0 = best (on Pareto front), 1 = next layer, etc.

    # --- 6-dim scoring extensions (all optional, backward compat) ---
    score_breakdown: Optional[dict] = None  # ScoreBreakdown.to_dict() output
    distance_km: float = 0.0
    availability_pct: float = 0.0  # 0-100 percent available
    satisfaction_rating: Optional[float] = None

    @property
    def station(self) -> Station:
        return self.plan.station

    @property
    def hour(self) -> int:
        return self.plan.hour

    @property
    def save_cny(self) -> float:
        """Cost savings vs peak-hour worst case (for narrative use)."""
        # This is a relative metric — actual savings depend on user's baseline
        return 0.0  # Placeholder; computed externally with baseline


@dataclass(frozen=True)
class OptimizationResult:
    """Complete optimization result with ranked plans and metadata."""

    ranked: tuple[RankedPlan, ...]  # All plans sorted by score
    pareto_front: tuple[RankedPlan, ...]  # Only Pareto-optimal plans
    total_candidates: int
    config: dict  # Optimizer config used


# ---------------------------------------------------------------------------
# Grading Helper
# ---------------------------------------------------------------------------


def _time_cost(hour: int, preferred_hours: Sequence[int]) -> float:
    """充电时刻对 preferred_hours 的归一化环形偏离惩罚 ∈[0,1]。

    无 preferred_hours → 0（无 time 惩罚）。否则取到最近偏好时段的 24h 环形距离，
    按最大环形距离 12 归一。
    """
    if not preferred_hours:
        return 0.0
    dists = [min(abs(hour - ph), 24 - abs(hour - ph)) for ph in preferred_hours]
    return min(dists) / 12.0


def _ci_to_grade(ci_g_kwh: float, baseline_ci: float = 400.0) -> str:
    """Simple CI-based grading (standalone, no StreamingRanker dependency).

    A: CI < 60% of baseline (significantly greener than average)
    B: CI < 90% of baseline (somewhat greener)
    C: CI >= 90% of baseline (not significantly greener)

    This is a simplified version for the optimizer. The full grading
    uses StreamingRanker with percentile-based thresholds.
    """
    ratio = ci_g_kwh / baseline_ci if baseline_ci > 0 else 1.0
    if ratio < 0.6:
        return "A"
    elif ratio < 0.9:
        return "B"
    else:
        return "C"


# ---------------------------------------------------------------------------
# Optimizer
# ---------------------------------------------------------------------------


def _load_optimizer_config(config_path: Optional[Path] = None) -> dict:
    """Load optimizer configuration from YAML."""
    path = config_path or _DEFAULT_CONFIG
    if not path.exists():
        return {"cost_weight": 0.5, "carbon_weight": 0.5, "pareto_top_k": 5, "min_green_ratio": 0.3}
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return data.get("optimizer", {})


class ChargingOptimizer:
    """Multi-objective charging optimizer.

    Combines cost (from TariffModel) and carbon (from CI data) into a
    weighted score. Supports Pareto front extraction for trade-off analysis.

    All computation is pure and deterministic — safe for concurrent use.
    """

    def __init__(
        self,
        tariff: Optional[TariffModel] = None,
        cost_weight: Optional[float] = None,
        carbon_weight: Optional[float] = None,
        time_weight: Optional[float] = None,
        preferred_hours: Optional[Sequence[int]] = None,
        pareto_top_k: int = 5,
        min_green_ratio: float = 0.0,
        baseline_ci: float = 400.0,
        config_path: Optional[Path] = None,
        # --- 6-dim unified scoring ---
        scorer=None,
    ):
        """Initialize optimizer.

        Args:
            tariff: TariffModel instance. If None, creates default.
            cost_weight: Weight for cost objective (0-1). If None, loads from config.
            carbon_weight: Weight for carbon objective (0-1). If None, loads from config.
            time_weight: Weight for time objective (0-1). Default 0 → 退化为旧两维行为
                （向后兼容）。time 成本 = 充电时刻对 preferred_hours 的环形偏离惩罚。
            preferred_hours: 用户常充时段（0-23）。仅当 time_weight>0 时影响评分；
                为空 → time 成本恒 0。
            pareto_top_k: Max number of Pareto-optimal plans to return.
            min_green_ratio: Minimum green_ratio for a plan to be recommended.
            baseline_ci: Baseline carbon intensity for grading (g/kWh).
            config_path: Path to recsys.yaml.
            scorer: Optional UnifiedScorer for 6-dim scoring. When provided,
                evaluate() delegates to the scorer instead of the legacy 3-dim formula.
        """
        config = _load_optimizer_config(config_path)

        self._tariff = tariff or TariffModel(config_path=config_path)
        self._cost_weight = cost_weight if cost_weight is not None else config.get("cost_weight", 0.5)
        self._carbon_weight = carbon_weight if carbon_weight is not None else config.get("carbon_weight", 0.5)
        self._time_weight = time_weight if time_weight is not None else config.get("time_weight", 0.0)
        self._preferred_hours = tuple(preferred_hours) if preferred_hours else ()
        self._pareto_top_k = pareto_top_k or config.get("pareto_top_k", 5)
        self._min_green_ratio = min_green_ratio or config.get("min_green_ratio", 0.0)
        self._baseline_ci = baseline_ci
        self._scorer = scorer  # UnifiedScorer or None (legacy mode)

        # Validate weights (三维：cost + carbon + time) — only for legacy mode
        if scorer is None:
            total = self._cost_weight + self._carbon_weight + self._time_weight
            if abs(total - 1.0) > 0.01:
                logger.warning(
                    "Weights sum to %.2f, not 1.0. Normalizing.", total
                )
                if total > 0:
                    self._cost_weight /= total
                    self._carbon_weight /= total
                    self._time_weight /= total

        logger.info(
            "ChargingOptimizer: mode=%s cost_w=%.2f carbon_w=%.2f time_w=%.2f pareto_k=%d min_green=%.0f%%",
            "unified" if scorer else "legacy",
            self._cost_weight, self._carbon_weight, self._time_weight,
            self._pareto_top_k, self._min_green_ratio * 100,
        )

    def evaluate(self, plan: CandidatePlan) -> RankedPlan:
        """Evaluate a single candidate plan.

        Dispatches to unified (6-dim) or legacy (3-dim) mode based on
        whether a UnifiedScorer was injected.
        """
        if self._scorer is not None:
            return self._evaluate_unified(plan)
        return self._evaluate_legacy(plan)

    def _evaluate_legacy(self, plan: CandidatePlan) -> RankedPlan:
        """Original 3-dim evaluation (unchanged for backward compat)."""
        # Cost from tariff
        cost_estimate = self._tariff.estimate_cost(
            kwh=plan.kwh,
            hour=plan.hour,
            region=plan.station.region,
        )

        # Carbon = CI * energy / 1000 (g/kWh * kWh / 1000 = kg)
        carbon_kg = plan.ci_g_kwh * plan.kwh / 1000.0

        # Grade from CI
        grade = _ci_to_grade(plan.ci_g_kwh, self._baseline_ci)

        # Weighted score (normalized 0-1, lower = better)
        # Cost: normalized against max possible cost (peak price)
        max_cost = plan.kwh * max(
            p.price_cny_kwh
            for t in self._tariff._tariffs.values()
            for p in [t.peak]
        ) if self._tariff._tariffs else plan.kwh * 1.5
        norm_cost = cost_estimate.cost_cny / max_cost if max_cost > 0 else 0.0

        # Carbon: normalized against worst-case CI (baseline)
        norm_carbon = plan.ci_g_kwh / self._baseline_ci if self._baseline_ci > 0 else 0.0

        # Time: 偏离 preferred_hours 的环形惩罚（time_weight=0 时不参与，向后兼容）
        norm_time = _time_cost(plan.hour, self._preferred_hours)

        score = (
            self._cost_weight * norm_cost
            + self._carbon_weight * norm_carbon
            + self._time_weight * norm_time
        )

        return RankedPlan(
            plan=plan,
            cost_cny=cost_estimate.cost_cny,
            carbon_kg=round(carbon_kg, 4),
            carbon_intensity_g_kwh=plan.ci_g_kwh,
            period=cost_estimate.period,
            green_ratio=plan.green_ratio,
            grade=grade,
            score=round(score, 6),
        )

    def _evaluate_unified(self, plan: CandidatePlan) -> RankedPlan:
        """6-dim evaluation via UnifiedScorer."""
        from ev_charging.recsys.scoring import LiveStationData

        live = LiveStationData(
            distance_km=plan.distance_km,
            available_connectors=plan.available_connectors,
            connector_count=plan.connector_count,
            wait_min=plan.wait_min,
        )
        breakdown = self._scorer.score(plan, live=live)
        cost_estimate = self._tariff.estimate_cost(
            kwh=plan.kwh, hour=plan.hour, region=plan.station.region
        )
        carbon_kg = plan.ci_g_kwh * plan.kwh / 1000.0
        grade = _ci_to_grade(plan.ci_g_kwh, self._baseline_ci)

        total_connectors = plan.connector_count or 1
        avail_pct = (
            plan.available_connectors / total_connectors * 100
            if total_connectors > 0 else 0.0
        )

        return RankedPlan(
            plan=plan,
            cost_cny=cost_estimate.cost_cny,
            carbon_kg=round(carbon_kg, 4),
            carbon_intensity_g_kwh=plan.ci_g_kwh,
            period=cost_estimate.period,
            green_ratio=plan.green_ratio,
            grade=grade,
            score=round(breakdown.total_score, 6),
            score_breakdown=breakdown.to_dict(),
            distance_km=plan.distance_km,
            availability_pct=round(avail_pct, 1),
            satisfaction_rating=plan.satisfaction_rating,
        )

    def rank(
        self,
        plans: Sequence[CandidatePlan],
        apply_green_filter: bool = False,
    ) -> OptimizationResult:
        """Rank multiple candidate plans.

        Args:
            plans: Collection of CandidatePlans to evaluate and rank
            apply_green_filter: If True, exclude plans below min_green_ratio

        Returns:
            OptimizationResult with all plans ranked + Pareto front
        """
        # Evaluate all plans
        evaluated = [self.evaluate(p) for p in plans]

        # Optional green filter
        if apply_green_filter and self._min_green_ratio > 0:
            evaluated = [
                r for r in evaluated
                if r.green_ratio >= self._min_green_ratio
            ]

        # Sort by score (lower = better)
        evaluated.sort(key=lambda r: r.score)

        # Compute Pareto front (non-dominated in cost-carbon space)
        pareto = self._compute_pareto(evaluated)

        # Mark Pareto membership and rank
        pareto_ids = {id(p) for p in pareto[:self._pareto_top_k]}
        final: list[RankedPlan] = []
        for i, r in enumerate(evaluated):
            is_pareto = id(r) in pareto_ids
            final.append(RankedPlan(
                plan=r.plan,
                cost_cny=r.cost_cny,
                carbon_kg=r.carbon_kg,
                carbon_intensity_g_kwh=r.carbon_intensity_g_kwh,
                period=r.period,
                green_ratio=r.green_ratio,
                grade=r.grade,
                score=r.score,
                is_pareto=is_pareto,
                pareto_rank=i if is_pareto else -1,
                # Carry over 6-dim fields
                score_breakdown=r.score_breakdown,
                distance_km=r.distance_km,
                availability_pct=r.availability_pct,
                satisfaction_rating=r.satisfaction_rating,
            ))

        pareto_final = tuple(r for r in final if r.is_pareto)

        return OptimizationResult(
            ranked=tuple(final),
            pareto_front=pareto_final,
            total_candidates=len(plans),
            config={
                "cost_weight": self._cost_weight,
                "carbon_weight": self._carbon_weight,
                "time_weight": self._time_weight,
                "pareto_top_k": self._pareto_top_k,
                "min_green_ratio": self._min_green_ratio,
            },
        )

    @staticmethod
    def _compute_pareto(ranked: Sequence[RankedPlan]) -> list[RankedPlan]:
        """Extract Pareto front from ranked plans (cost-carbon space).

        A plan is Pareto-optimal if no other plan is strictly better in
        BOTH cost and carbon simultaneously.

        Args:
            ranked: Plans sorted by score

        Returns:
            List of Pareto-optimal plans, in score order
        """
        if not ranked:
            return []

        pareto: list[RankedPlan] = []
        for candidate in ranked:
            dominated = False
            for p in pareto:
                # p dominates candidate if p is better in at least one dimension
                # and not worse in the other
                if (p.cost_cny <= candidate.cost_cny
                        and p.carbon_kg <= candidate.carbon_kg
                        and (p.cost_cny < candidate.cost_cny
                             or p.carbon_kg < candidate.carbon_kg)):
                    dominated = True
                    break
            if not dominated:
                # Remove any existing Pareto members dominated by this candidate
                pareto = [
                    p for p in pareto
                    if not (
                        candidate.cost_cny <= p.cost_cny
                        and candidate.carbon_kg <= p.carbon_kg
                        and (candidate.cost_cny < p.cost_cny
                             or candidate.carbon_kg < p.carbon_kg)
                    )
                ]
                pareto.append(candidate)

        return pareto

    @staticmethod
    def _compute_pareto_nd(
        ranked: Sequence[RankedPlan],
        dimensions: tuple[str, ...] = ("cost_cny", "carbon_kg"),
    ) -> list[RankedPlan]:
        """Extract Pareto front in N-dimensional space.

        Default: 2-D (cost, carbon) for backward compatibility.
        Supports "breakdown:dim_name" syntax for score_breakdown dimensions.

        Args:
            ranked: Plans sorted by score
            dimensions: Tuple of attribute names to use as Pareto axes

        Returns:
            List of Pareto-optimal plans, in score order
        """
        def _get_value(plan: RankedPlan, dim: str) -> float:
            if dim.startswith("breakdown:"):
                bd = plan.score_breakdown or {}
                d_name = dim.split(":", 1)[1]
                entry = bd.get(d_name, {})
                return entry.get("normalized", 0.5)
            return getattr(plan, dim, 0.0)

        if not ranked:
            return []

        pareto: list[RankedPlan] = []
        for candidate in ranked:
            dominated = False
            c_vals = [_get_value(candidate, d) for d in dimensions]
            for p in pareto:
                p_vals = [_get_value(p, d) for d in dimensions]
                if (all(pv <= cv for pv, cv in zip(p_vals, c_vals))
                        and any(pv < cv for pv, cv in zip(p_vals, c_vals))):
                    dominated = True
                    break
            if not dominated:
                pareto = [
                    p for p in pareto
                    if not (
                        all(_get_value(candidate, d) <= _get_value(p, d) for d in dimensions)
                        and any(_get_value(candidate, d) < _get_value(p, d) for d in dimensions)
                    )
                ]
                pareto.append(candidate)
        return pareto
