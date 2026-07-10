"""Time-sliced carbon accounting for EV-VPP governance."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

from ev_vpp.carbon.credits import (
    CarbonCreditPolicy,
    CarbonCreditResult,
    calculate_carbon_credit,
    calculate_period_score,
    load_carbon_credit_policy,
)


@dataclass
class CarbonRecord:
    vpp_id: str
    hour: int
    energy_kwh: float
    carbon_intensity_g_per_kwh: float
    period_id: str = "default"
    region: str = "national"
    metering_source: str = "platform"
    factor_source: str = "modeled"
    certified_green_ratio: float = 0.0
    green_certificate_id: str | None = None
    green_certificate_retired: bool = False
    green_certificate_time_matched: bool = False
    residual_mix_ci_g_per_kwh: float | None = None
    dispatch_reference: str | None = None
    counterfactual_ci_g_per_kwh: float | None = None


@dataclass
class CarbonSummary:
    vpp_id: str
    total_energy_kwh: float
    total_emission_kg: float
    avg_intensity_g_per_kwh: float
    total_location_emission_kg: float
    total_market_emission_kg: float | None
    total_baseline_emission_kg: float
    total_avoided_emission_kg: float
    total_carbon_points: float
    verified_green_ratio: float
    data_quality_factor: float
    carbon_priority_score: float
    credit_policy_version: str
    factor_version: str


class CarbonAccountingService:
    """Produce dual-track emissions and internal carbon-efficiency points."""

    def __init__(
        self,
        default_grid_intensity: float | None = None,
        policy: CarbonCreditPolicy | None = None,
    ):
        self.policy = policy or load_carbon_credit_policy()
        self.default_grid_intensity = (
            float(default_grid_intensity)
            if default_grid_intensity is not None
            else self.policy.regional_baseline_ci_g_per_kwh["national"]
        )

    def intensity_from_green_ratio(self, grid_green_ratio: float) -> float:
        # Demo fallback only. Production records should use a grid-operator time/region factor.
        ratio = max(0.0, min(1.0, grid_green_ratio))
        return round(self.default_grid_intensity * (1.0 - 0.85 * ratio), 2)

    def calculate_record_credit(self, record: CarbonRecord) -> CarbonCreditResult:
        return calculate_carbon_credit(
            energy_kwh=record.energy_kwh,
            location_ci_g_per_kwh=record.carbon_intensity_g_per_kwh,
            region=record.region,
            metering_source=record.metering_source,
            factor_source=record.factor_source,
            certified_green_ratio=record.certified_green_ratio,
            green_certificate_id=record.green_certificate_id,
            green_certificate_retired=record.green_certificate_retired,
            green_certificate_time_matched=record.green_certificate_time_matched,
            residual_mix_ci_g_per_kwh=record.residual_mix_ci_g_per_kwh,
            dispatch_reference=record.dispatch_reference,
            counterfactual_ci_g_per_kwh=record.counterfactual_ci_g_per_kwh,
            policy=self.policy,
        )

    def carbon_credit(self, baseline_kg: float, actual_kg: float, credit_per_kg: float = 10.0) -> float:
        """Compatibility wrapper implementing the v2 rate bonus with trusted data."""
        baseline = max(0.0, float(baseline_kg))
        reduction = max(0.0, baseline - max(0.0, float(actual_kg)))
        rate = reduction / baseline if baseline > 0 else 0.0
        return round(reduction * float(credit_per_kg) * (1.0 + 0.5 * rate), 6)

    def summarize(self, records: Iterable[CarbonRecord]) -> Dict[str, CarbonSummary]:
        grouped: Dict[str, List[CarbonRecord]] = {}
        seen: set[tuple[str, str]] = set()
        for record in records:
            unique_key = (record.vpp_id, record.period_id)
            if unique_key in seen:
                continue
            seen.add(unique_key)
            grouped.setdefault(record.vpp_id, []).append(record)

        summaries: Dict[str, CarbonSummary] = {}
        for vpp_id, items in grouped.items():
            credit_results = [self.calculate_record_credit(record) for record in items]
            total_energy = sum(max(0.0, record.energy_kwh) for record in items)
            total_location = sum(result.location_emission_kg for result in credit_results)
            market_rows = [result.market_emission_kg for result in credit_results if result.market_emission_kg is not None]
            total_market = sum(market_rows) if market_rows else None
            total_baseline = sum(result.baseline_emission_kg for result in credit_results)
            total_avoided = sum(result.avoided_emission_kg for result in credit_results)
            avg_intensity = total_location * 1000.0 / total_energy if total_energy > 0 else 0.0
            weighted_quality = (
                sum(result.data_quality_factor * item.energy_kwh for result, item in zip(credit_results, items))
                / total_energy
                if total_energy > 0
                else 0.0
            )
            period_score = calculate_period_score(
                credit_results,
                total_energy_kwh=total_energy,
                policy=self.policy,
            )
            summaries[vpp_id] = CarbonSummary(
                vpp_id=vpp_id,
                total_energy_kwh=round(total_energy, 3),
                total_emission_kg=round(total_location, 6),
                avg_intensity_g_per_kwh=round(avg_intensity, 2),
                total_location_emission_kg=round(total_location, 6),
                total_market_emission_kg=None if total_market is None else round(total_market, 6),
                total_baseline_emission_kg=round(total_baseline, 6),
                total_avoided_emission_kg=round(total_avoided, 6),
                total_carbon_points=period_score.period_points,
                verified_green_ratio=period_score.verified_green_ratio,
                data_quality_factor=round(weighted_quality, 6),
                carbon_priority_score=period_score.carbon_priority_score,
                credit_policy_version=self.policy.policy_version,
                factor_version=self.policy.factor_version,
            )
        return summaries

    def make_records_from_capacity(
        self,
        capacities_kw: Dict[str, float],
        grid_green_ratio: float,
        duration_h: float = 0.5,
        hour: Optional[int] = None,
    ) -> List[CarbonRecord]:
        intensity = self.intensity_from_green_ratio(grid_green_ratio)
        actual_hour = 0 if hour is None else hour
        return [
            CarbonRecord(
                vpp_id=vpp_id,
                hour=actual_hour,
                energy_kwh=max(0.0, capacity_kw) * duration_h,
                carbon_intensity_g_per_kwh=intensity,
                period_id=f"governance-hour-{actual_hour}",
                metering_source="platform",
                factor_source="modeled",
            )
            for vpp_id, capacity_kw in capacities_kw.items()
        ]
