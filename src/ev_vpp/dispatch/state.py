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


@dataclass(frozen=True)
class DispatchDecision:
    episode_key: str
    vpp_id: str
    enter_v2g_pool: bool
    power_multiplier: float
    expected_carbon_kg: float
    expected_offset_kg: float
    reason: str
