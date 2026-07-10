"""Charging-session carbon accounting and attestation payloads."""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ev_vpp.carbon.credits import (
    CarbonCreditPolicy,
    calculate_carbon_credit,
    load_carbon_credit_policy,
)
from ev_vpp.carbon.session_generator import (
    DEFAULT_MODEL_PATH,
    load_session_generator,
    sample_single_session_feature,
    sample_session_features,
)


CARBON_CREDIT_PER_KG = 10.0
BASELINE_CI_G_PER_KWH = 530.6


@dataclass(frozen=True)
class ChargingSession:
    session_id: str
    vehicle_hash: str
    station_id: str
    started_at: str
    charge_kwh: float
    grid_ci_g_per_kwh: float
    green_energy_ratio: float
    region: str
    metering_source: str
    factor_source: str
    claimed_green_ratio: float
    certified_green_ratio: float
    green_certificate_id: str | None
    green_certificate_retired: bool
    green_certificate_time_matched: bool
    green_claim_eligible: bool
    dispatch_reference: str | None
    baseline_source: str
    baseline_ci_g_per_kwh: float
    residual_mix_ci_g_per_kwh: float
    factor_version: str
    credit_policy_version: str
    carbon_kg: float
    location_carbon_kg: float
    market_carbon_kg: float | None
    baseline_carbon_kg: float
    carbon_reduction_kg: float
    reduction_rate: float
    data_quality_factor: float
    verified_green_kwh: float
    carbon_points: float
    carbon_credit: float

    def to_public_payload(self) -> dict[str, Any]:
        return asdict(self)


def hash_subject(raw_subject_id: str) -> str:
    return hashlib.sha256(raw_subject_id.encode("utf-8")).hexdigest()


def create_session_from_input(
    *,
    vehicle_id: str,
    station_id: str,
    charge_kwh: float,
    green_energy_ratio: float,
    grid_ci_g_per_kwh: float,
    started_at: str | None = None,
    session_id: str | None = None,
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
    baseline_ci_g_per_kwh: float | None = None,
    credit_per_kg: float | None = None,
    policy: CarbonCreditPolicy | None = None,
) -> ChargingSession:
    if charge_kwh <= 0:
        raise ValueError("charge_kwh must be greater than 0")
    if not 0 <= green_energy_ratio <= 1:
        raise ValueError("green_energy_ratio must be between 0 and 1")

    actual_policy = policy or load_carbon_credit_policy()
    if credit_per_kg is not None:
        actual_policy = replace(actual_policy, points_per_kg=float(credit_per_kg))
    effective_counterfactual = counterfactual_ci_g_per_kwh
    effective_dispatch_reference = dispatch_reference
    if baseline_ci_g_per_kwh is not None and effective_counterfactual is None:
        effective_counterfactual = float(baseline_ci_g_per_kwh)
        effective_dispatch_reference = effective_dispatch_reference or "legacy-baseline-override"

    credit = calculate_carbon_credit(
        energy_kwh=charge_kwh,
        location_ci_g_per_kwh=grid_ci_g_per_kwh,
        region=region,
        metering_source=metering_source,
        factor_source=factor_source,
        certified_green_ratio=certified_green_ratio,
        green_certificate_id=green_certificate_id,
        green_certificate_retired=green_certificate_retired,
        green_certificate_time_matched=green_certificate_time_matched,
        residual_mix_ci_g_per_kwh=residual_mix_ci_g_per_kwh,
        dispatch_reference=effective_dispatch_reference,
        counterfactual_ci_g_per_kwh=effective_counterfactual,
        policy=actual_policy,
    )

    now = datetime.now(timezone.utc)
    actual_started_at = started_at or now.isoformat()
    actual_session_id = session_id or f"CS-{now.strftime('%Y%m%d%H%M%S%f')}"
    return ChargingSession(
        session_id=actual_session_id,
        vehicle_hash=hash_subject(vehicle_id),
        station_id=station_id,
        started_at=actual_started_at,
        charge_kwh=round(float(charge_kwh), 6),
        grid_ci_g_per_kwh=round(float(grid_ci_g_per_kwh), 6),
        green_energy_ratio=round(float(green_energy_ratio), 6),
        region=credit.region,
        metering_source=credit.metering_source,
        factor_source=credit.factor_source,
        claimed_green_ratio=credit.claimed_green_ratio,
        certified_green_ratio=credit.certified_green_ratio,
        green_certificate_id=credit.green_certificate_id,
        green_certificate_retired=bool(green_certificate_retired),
        green_certificate_time_matched=bool(green_certificate_time_matched),
        green_claim_eligible=credit.green_claim_eligible,
        dispatch_reference=credit.dispatch_reference,
        baseline_source=credit.baseline_source,
        baseline_ci_g_per_kwh=credit.baseline_ci_g_per_kwh,
        residual_mix_ci_g_per_kwh=credit.residual_mix_ci_g_per_kwh,
        factor_version=credit.factor_version,
        credit_policy_version=credit.policy_version,
        carbon_kg=credit.location_emission_kg,
        location_carbon_kg=credit.location_emission_kg,
        market_carbon_kg=credit.market_emission_kg,
        baseline_carbon_kg=credit.baseline_emission_kg,
        carbon_reduction_kg=credit.avoided_emission_kg,
        reduction_rate=credit.reduction_rate,
        data_quality_factor=credit.data_quality_factor,
        verified_green_kwh=credit.verified_green_kwh,
        carbon_points=credit.carbon_points,
        carbon_credit=credit.carbon_points,
    )


def generate_sample_sessions(
    seed: int = 42,
    count: int = 36,
    model_path: str | Path = DEFAULT_MODEL_PATH,
) -> list[ChargingSession]:
    """Generate new synthetic sessions from a persisted distribution model."""

    model = load_session_generator(model_path)
    features = sample_session_features(model, count=count, seed=seed)
    return _build_generated_sessions(features, seed=seed)


def generate_random_session(
    *,
    seed: int,
    model_path: str | Path = DEFAULT_MODEL_PATH,
) -> ChargingSession:
    """Generate one session while sampling the scenario probability directly."""

    model = load_session_generator(model_path)
    feature = sample_single_session_feature(model, seed=seed)
    return _build_generated_sessions([feature], seed=seed)[0]


def _build_generated_sessions(
    features: list[dict[str, Any]],
    *,
    seed: int,
) -> list[ChargingSession]:
    rng = random.Random(seed ^ 0xE7C0A11)
    start = datetime(2026, 6, 1, tzinfo=timezone.utc)
    policy = load_carbon_credit_policy()
    baseline_ci = policy.regional_baseline_ci_g_per_kwh["national"]
    station_ids = {
        "Commercial": "ST-COMMERCIAL",
        "Highway": "ST-HIGHWAY",
        "Office": "ST-OFFICE",
        "Residential": "ST-RESIDENTIAL",
    }
    sessions: list[ChargingSession] = []
    ordered_features = sorted(
        features,
        key=lambda row: (int(row["day_id"]), float(row["start_hour"]), str(row["scenario"])),
    )
    for row in ordered_features:
        scenario = str(row["scenario"])
        if scenario not in station_ids:
            raise ValueError(f"unsupported scenario in session generator model: {scenario}")
        hour = float(row["start_hour"])
        day_id = int(row["day_id"])
        started_at = start + timedelta(days=day_id - 1, hours=hour)
        solar = max(0.0, math.sin(math.pi * (hour - 6.0) / 12.0)) if 6.0 <= hour <= 18.0 else 0.0
        green_ratio = min(0.75, max(0.08, 0.18 + 0.46 * solar + rng.gauss(0.0, 0.055)))
        grid_ci = min(
            baseline_ci,
            max(
                0.15 * baseline_ci,
                baseline_ci * (1.0 - 0.85 * green_ratio) + rng.gauss(0.0, 18.0),
            ),
        )
        vehicle_token = rng.getrandbits(64)
        session_token = rng.getrandbits(48)
        sessions.append(
            create_session_from_input(
                vehicle_id=f"SYN-EV-{vehicle_token:016x}",
                station_id=station_ids[scenario],
                charge_kwh=round(float(row["charge_kwh"]), 3),
                green_energy_ratio=round(green_ratio, 4),
                grid_ci_g_per_kwh=round(grid_ci, 3),
                started_at=started_at.isoformat(),
                session_id=f"CS-SYN-{started_at:%Y%m%d}-{session_token:012X}",
                metering_source="platform",
                factor_source="modeled",
                policy=policy,
            )
        )
    return sessions
