"""Versioned internal carbon-efficiency points for EV-VPP governance."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from ev_vpp.paths import CONFIG_DIR


DEFAULT_POLICY_PATH = CONFIG_DIR / "carbon_credit_policy.json"


@dataclass(frozen=True)
class CarbonCreditPolicy:
    policy_version: str
    factor_version: str
    points_per_kg: float
    efficiency_bonus_weight: float
    carbon_score_scale_points: float
    abatement_score_weight: float
    green_score_weight: float
    priority_contribution_weight: float
    priority_carbon_weight: float
    green_emission_factor_g_per_kwh: float
    regional_baseline_ci_g_per_kwh: dict[str, float]
    metering_quality: dict[str, float]
    factor_quality: dict[str, float]
    source_url: str

    @classmethod
    def from_mapping(cls, payload: dict[str, Any]) -> "CarbonCreditPolicy":
        policy = cls(
            policy_version=str(payload["policy_version"]),
            factor_version=str(payload["factor_version"]),
            points_per_kg=float(payload["points_per_kg"]),
            efficiency_bonus_weight=float(payload["efficiency_bonus_weight"]),
            carbon_score_scale_points=float(payload["carbon_score_scale_points"]),
            abatement_score_weight=float(payload["abatement_score_weight"]),
            green_score_weight=float(payload["green_score_weight"]),
            priority_contribution_weight=float(payload["priority_contribution_weight"]),
            priority_carbon_weight=float(payload["priority_carbon_weight"]),
            green_emission_factor_g_per_kwh=float(payload["green_emission_factor_g_per_kwh"]),
            regional_baseline_ci_g_per_kwh={
                str(key): float(value) for key, value in payload["regional_baseline_ci_g_per_kwh"].items()
            },
            metering_quality={str(key): float(value) for key, value in payload["metering_quality"].items()},
            factor_quality={str(key): float(value) for key, value in payload["factor_quality"].items()},
            source_url=str(payload.get("source_url", "")),
        )
        if policy.points_per_kg < 0 or policy.carbon_score_scale_points <= 0:
            raise ValueError("carbon credit policy point parameters must be non-negative")
        if not math.isclose(policy.abatement_score_weight + policy.green_score_weight, 1.0):
            raise ValueError("carbon score weights must sum to 1")
        if not math.isclose(policy.priority_contribution_weight + policy.priority_carbon_weight, 1.0):
            raise ValueError("priority score weights must sum to 1")
        if any(value < 0 for value in policy.regional_baseline_ci_g_per_kwh.values()):
            raise ValueError("regional baseline factors must be non-negative")
        if any(not 0 <= value <= 1 for value in [*policy.metering_quality.values(), *policy.factor_quality.values()]):
            raise ValueError("data quality factors must be between 0 and 1")
        return policy


@dataclass(frozen=True)
class CarbonCreditResult:
    policy_version: str
    factor_version: str
    region: str
    baseline_source: str
    baseline_ci_g_per_kwh: float
    location_ci_g_per_kwh: float
    residual_mix_ci_g_per_kwh: float
    location_emission_kg: float
    market_emission_kg: float | None
    baseline_emission_kg: float
    avoided_emission_kg: float
    reduction_rate: float
    data_quality_factor: float
    metering_source: str
    factor_source: str
    claimed_green_ratio: float
    certified_green_ratio: float
    verified_green_kwh: float
    green_certificate_id: str | None
    green_claim_eligible: bool
    dispatch_reference: str | None
    carbon_points: float

    @property
    def carbon_credit(self) -> float:
        """Compatibility alias for legacy callers and ledger readers."""
        return self.carbon_points


@dataclass(frozen=True)
class CarbonPeriodScore:
    period_points: float
    verified_green_ratio: float
    abatement_score: float
    carbon_priority_score: float


def load_carbon_credit_policy(path: str | Path = DEFAULT_POLICY_PATH) -> CarbonCreditPolicy:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return CarbonCreditPolicy.from_mapping(payload)


def calculate_carbon_credit(
    *,
    energy_kwh: float,
    location_ci_g_per_kwh: float,
    region: str = "national",
    metering_source: str = "self_reported",
    factor_source: str = "manual",
    certified_green_ratio: float = 0.0,
    green_certificate_id: str | None = None,
    green_certificate_retired: bool = False,
    green_certificate_time_matched: bool = False,
    residual_mix_ci_g_per_kwh: float | None = None,
    dispatch_reference: str | None = None,
    counterfactual_ci_g_per_kwh: float | None = None,
    policy: CarbonCreditPolicy | None = None,
) -> CarbonCreditResult:
    policy = policy or load_carbon_credit_policy()
    energy = float(energy_kwh)
    location_ci = float(location_ci_g_per_kwh)
    green_ratio = float(certified_green_ratio)
    normalized_region = str(region or "national").lower()

    if energy < 0:
        raise ValueError("energy_kwh must be non-negative")
    if location_ci < 0:
        raise ValueError("location_ci_g_per_kwh must be non-negative")
    if not 0 <= green_ratio <= 1:
        raise ValueError("certified_green_ratio must be between 0 and 1")
    if normalized_region not in policy.regional_baseline_ci_g_per_kwh:
        raise ValueError(f"unknown carbon accounting region: {normalized_region}")
    if metering_source not in policy.metering_quality:
        raise ValueError(f"unknown metering_source: {metering_source}")
    if factor_source not in policy.factor_quality:
        raise ValueError(f"unknown factor_source: {factor_source}")

    has_dispatch_baseline = bool(dispatch_reference) and counterfactual_ci_g_per_kwh is not None
    if has_dispatch_baseline:
        baseline_ci = float(counterfactual_ci_g_per_kwh)
        if baseline_ci < 0:
            raise ValueError("counterfactual_ci_g_per_kwh must be non-negative")
        baseline_source = f"dispatch:{dispatch_reference}"
    else:
        baseline_ci = policy.regional_baseline_ci_g_per_kwh[normalized_region]
        baseline_source = f"official:{policy.factor_version}:{normalized_region}"

    residual_ci = baseline_ci if residual_mix_ci_g_per_kwh is None else float(residual_mix_ci_g_per_kwh)
    if residual_ci < 0:
        raise ValueError("residual_mix_ci_g_per_kwh must be non-negative")

    green_claim_eligible = bool(
        green_ratio > 0
        and green_certificate_id
        and green_certificate_retired
        and green_certificate_time_matched
    )
    eligible_green_ratio = green_ratio if green_claim_eligible else 0.0
    baseline_emission = energy * baseline_ci / 1000.0
    location_emission = energy * location_ci / 1000.0
    market_ci = (
        (1.0 - eligible_green_ratio) * residual_ci
        + eligible_green_ratio * policy.green_emission_factor_g_per_kwh
    )
    market_emission = energy * market_ci / 1000.0

    avoided_emission = max(0.0, baseline_emission - location_emission)
    reduction_rate = avoided_emission / baseline_emission if baseline_emission > 0 else 0.0
    data_quality = min(
        policy.metering_quality[metering_source],
        policy.factor_quality[factor_source],
    )
    carbon_points = (
        policy.points_per_kg
        * avoided_emission
        * (1.0 + policy.efficiency_bonus_weight * reduction_rate)
        * data_quality
    )

    return CarbonCreditResult(
        policy_version=policy.policy_version,
        factor_version=policy.factor_version,
        region=normalized_region,
        baseline_source=baseline_source,
        baseline_ci_g_per_kwh=round(baseline_ci, 6),
        location_ci_g_per_kwh=round(location_ci, 6),
        residual_mix_ci_g_per_kwh=round(residual_ci, 6),
        location_emission_kg=round(location_emission, 6),
        market_emission_kg=round(market_emission, 6),
        baseline_emission_kg=round(baseline_emission, 6),
        avoided_emission_kg=round(avoided_emission, 6),
        reduction_rate=round(reduction_rate, 6),
        data_quality_factor=round(data_quality, 6),
        metering_source=metering_source,
        factor_source=factor_source,
        claimed_green_ratio=round(green_ratio, 6),
        certified_green_ratio=round(eligible_green_ratio, 6),
        verified_green_kwh=round(energy * eligible_green_ratio, 6),
        green_certificate_id=str(green_certificate_id) if green_certificate_id else None,
        green_claim_eligible=green_claim_eligible,
        dispatch_reference=str(dispatch_reference) if has_dispatch_baseline else None,
        carbon_points=round(carbon_points, 6),
    )


def calculate_period_score(
    results: Iterable[CarbonCreditResult],
    *,
    total_energy_kwh: float,
    policy: CarbonCreditPolicy | None = None,
) -> CarbonPeriodScore:
    policy = policy or load_carbon_credit_policy()
    rows = list(results)
    period_points = sum(max(0.0, row.carbon_points) for row in rows)
    verified_green_kwh = sum(max(0.0, row.verified_green_kwh) for row in rows)
    total_energy = max(0.0, float(total_energy_kwh))
    verified_green_ratio = min(1.0, verified_green_kwh / total_energy) if total_energy > 0 else 0.0
    scale = max(policy.carbon_score_scale_points, 1e-9)
    abatement_score = 1.0 - math.exp(-period_points / scale)
    carbon_priority_score = (
        policy.abatement_score_weight * abatement_score
        + policy.green_score_weight * verified_green_ratio
    )
    return CarbonPeriodScore(
        period_points=round(period_points, 6),
        verified_green_ratio=round(verified_green_ratio, 6),
        abatement_score=round(abatement_score, 6),
        carbon_priority_score=round(max(0.0, min(1.0, carbon_priority_score)), 6),
    )
