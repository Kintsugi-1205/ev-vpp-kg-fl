"""Charging-session carbon footprint models and calculations."""

from __future__ import annotations

import hashlib
import random
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any


CARBON_CREDIT_PER_KG = 10.0
BASELINE_CI_G_PER_KWH = 570.0


@dataclass(frozen=True)
class ChargingSession:
    session_id: str
    vehicle_hash: str
    station_id: str
    started_at: str
    charge_kwh: float
    grid_ci_g_per_kwh: float
    green_energy_ratio: float
    carbon_kg: float
    baseline_carbon_kg: float
    carbon_reduction_kg: float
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
    baseline_ci_g_per_kwh: float = BASELINE_CI_G_PER_KWH,
    credit_per_kg: float = CARBON_CREDIT_PER_KG,
) -> ChargingSession:
    if charge_kwh <= 0:
        raise ValueError("charge_kwh must be greater than 0")
    if not 0 <= green_energy_ratio <= 1:
        raise ValueError("green_energy_ratio must be between 0 and 1")
    if grid_ci_g_per_kwh < 0:
        raise ValueError("grid_ci_g_per_kwh must be non-negative")

    now = datetime.now(timezone.utc)
    actual_started_at = started_at or now.isoformat()
    actual_session_id = session_id or f"CS-{now.strftime('%Y%m%d%H%M%S')}"
    carbon_kg = round(charge_kwh * grid_ci_g_per_kwh / 1000.0, 6)
    baseline_carbon_kg = round(charge_kwh * baseline_ci_g_per_kwh / 1000.0, 6)
    reduction = round(max(0.0, baseline_carbon_kg - carbon_kg), 6)
    credit = round(reduction * credit_per_kg, 6)

    return ChargingSession(
        session_id=actual_session_id,
        vehicle_hash=hash_subject(vehicle_id),
        station_id=station_id,
        started_at=actual_started_at,
        charge_kwh=round(float(charge_kwh), 6),
        grid_ci_g_per_kwh=round(float(grid_ci_g_per_kwh), 6),
        green_energy_ratio=round(float(green_energy_ratio), 6),
        carbon_kg=carbon_kg,
        baseline_carbon_kg=baseline_carbon_kg,
        carbon_reduction_kg=reduction,
        carbon_credit=credit,
    )


def generate_sample_sessions(seed: int = 42, count: int = 12) -> list[ChargingSession]:
    rng = random.Random(seed)
    start = datetime(2026, 6, 16, 8, 0, tzinfo=timezone.utc)
    sessions = []
    for index in range(count):
        charge_kwh = round(rng.uniform(8.0, 38.0), 3)
        green_ratio = round(rng.uniform(0.28, 0.92), 4)
        grid_ci = round(BASELINE_CI_G_PER_KWH * (1.0 - 0.62 * green_ratio), 3)
        sessions.append(
            create_session_from_input(
                vehicle_id=f"EV{index % 5 + 1:03d}",
                station_id=f"ST-{index % 3 + 1}",
                charge_kwh=charge_kwh,
                green_energy_ratio=green_ratio,
                grid_ci_g_per_kwh=grid_ci,
                started_at=(start + timedelta(minutes=index * 35)).isoformat(),
                session_id=f"CS-{20260616}-{index + 1:03d}",
            )
        )
    return sessions
