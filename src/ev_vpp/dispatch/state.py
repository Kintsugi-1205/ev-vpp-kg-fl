"""Typed dispatch inputs and outputs."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DispatchCandidate:
    episode_key: str
    vpp_id: str
    flexible_probability: float
    flex_margin_h: float
    v2g_available_energy_kwh: float
    rated_power_kw: float
    human_interference_flag: int = 0
    current_soc_percent: float = 100.0
    minimum_departure_soc_percent: float = 0.0
    projected_soc_after_discharge_percent: float = 100.0
    owner_authorized: bool = True
    tariff_cny_per_kwh: float = 0.0
    green_energy_kwh: float = 0.0
    green_cert_bonus_per_kwh: float = 0.0


@dataclass(frozen=True)
class DispatchDecision:
    episode_key: str
    vpp_id: str
    enter_v2g_pool: bool
    power_multiplier: float
    expected_carbon_kg: float
    expected_offset_kg: float
    reason: str
