from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class CandidateInput:
    candidate_id: str
    station_id: str
    station_name: str
    latitude: float
    longitude: float
    charger_type: str
    rated_power_kw: float
    region: str
    start_hour: int
    requested_power_kw: float
    forecast_load_kw: float
    grid_capacity_kw: float
    carbon_intensity_g_kwh: float
    green_ratio: float

    @property
    def available_grid_power_kw(self) -> float:
        return max(0.0, self.grid_capacity_kw - self.forecast_load_kw)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CandidateInput":
        value = cls(
            candidate_id=str(payload["candidate_id"]),
            station_id=str(payload["station_id"]),
            station_name=str(payload["station_name"]),
            latitude=float(payload["latitude"]),
            longitude=float(payload["longitude"]),
            charger_type=str(payload.get("charger_type", "fast")),
            rated_power_kw=float(payload["rated_power_kw"]),
            region=str(payload.get("region", "shanghai_public")),
            start_hour=int(payload["start_hour"]),
            requested_power_kw=float(payload["requested_power_kw"]),
            forecast_load_kw=float(payload["forecast_load_kw"]),
            grid_capacity_kw=float(payload["grid_capacity_kw"]),
            carbon_intensity_g_kwh=float(payload["carbon_intensity_g_kwh"]),
            green_ratio=float(payload.get("green_ratio", 0.0)),
        )
        value.validate()
        return value

    def validate(self) -> None:
        if not self.candidate_id or not self.station_id:
            raise ValueError("candidate_id and station_id are required")
        if not 0 <= self.start_hour <= 23:
            raise ValueError("start_hour must be in [0, 23]")
        if self.requested_power_kw <= 0 or self.rated_power_kw <= 0:
            raise ValueError("power values must be positive")
        if self.forecast_load_kw < 0 or self.grid_capacity_kw <= 0:
            raise ValueError("forecast load must be non-negative and capacity positive")
        if self.carbon_intensity_g_kwh < 0:
            raise ValueError("carbon intensity must be non-negative")
        if not 0 <= self.green_ratio <= 1:
            raise ValueError("green_ratio must be in [0, 1]")


@dataclass(frozen=True)
class FusionScenario:
    scenario_id: str
    run_timestamp: str
    user_id: str
    energy_kwh: float
    initial_soc_percent: float
    temperature_c: float
    scenario_type: str
    scenario_baseline_g_kwh: float
    coal_baseline_g_kwh: float
    minimum_power_ratio: float
    baseline_candidate_id: str
    optimizer_weights: dict[str, float]
    preferred_hours: tuple[int, ...]
    candidates: tuple[CandidateInput, ...]
    data_source: str
    data_kind: str

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "FusionScenario":
        weights = {
            "cost": float(payload.get("optimizer_weights", {}).get("cost", 0.45)),
            "carbon": float(payload.get("optimizer_weights", {}).get("carbon", 0.45)),
            "time": float(payload.get("optimizer_weights", {}).get("time", 0.10)),
        }
        value = cls(
            scenario_id=str(payload["scenario_id"]),
            run_timestamp=str(payload["run_timestamp"]),
            user_id=str(payload["user_id"]),
            energy_kwh=float(payload["energy_kwh"]),
            initial_soc_percent=float(payload.get("initial_soc_percent", 50.0)),
            temperature_c=float(payload.get("temperature_c", 25.0)),
            scenario_type=str(payload.get("scenario_type", "Office")),
            scenario_baseline_g_kwh=float(payload.get("scenario_baseline_g_kwh", 570.0)),
            coal_baseline_g_kwh=float(payload.get("coal_baseline_g_kwh", 793.4)),
            minimum_power_ratio=float(payload.get("minimum_power_ratio", 0.5)),
            baseline_candidate_id=str(payload["baseline_candidate_id"]),
            optimizer_weights=weights,
            preferred_hours=tuple(int(hour) for hour in payload.get("preferred_hours", [])),
            candidates=tuple(CandidateInput.from_dict(item) for item in payload["candidates"]),
            data_source=str(payload.get("data_source", "integration_scenario")),
            data_kind=str(payload.get("data_kind", "synthetic_research_scenario")),
        )
        value.validate()
        return value

    def validate(self) -> None:
        if not self.scenario_id or not self.user_id:
            raise ValueError("scenario_id and user_id are required")
        try:
            parsed_timestamp = datetime.fromisoformat(self.run_timestamp)
        except ValueError as exc:
            raise ValueError("run_timestamp must be an ISO-8601 timestamp") from exc
        if parsed_timestamp.tzinfo is None:
            raise ValueError("run_timestamp must include a timezone")
        if self.energy_kwh <= 0:
            raise ValueError("energy_kwh must be positive")
        if not 0 <= self.initial_soc_percent <= 100:
            raise ValueError("initial_soc_percent must be in [0, 100]")
        if not 0 < self.minimum_power_ratio <= 1:
            raise ValueError("minimum_power_ratio must be in (0, 1]")
        if not self.candidates:
            raise ValueError("at least one candidate is required")
        candidate_ids = [item.candidate_id for item in self.candidates]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("candidate_id values must be unique")
        if self.baseline_candidate_id not in {item.candidate_id for item in self.candidates}:
            raise ValueError("baseline_candidate_id must reference a candidate")
        if abs(sum(self.optimizer_weights.values()) - 1.0) > 1e-6:
            raise ValueError("optimizer weights must sum to 1")
        if set(self.optimizer_weights) != {"cost", "carbon", "time"}:
            raise ValueError("optimizer weights must contain cost, carbon and time")
        if any(value < 0 for value in self.optimizer_weights.values()):
            raise ValueError("optimizer weights must be non-negative")
