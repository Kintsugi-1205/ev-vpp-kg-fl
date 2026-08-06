"""Canonical schema for the EV-VPP vehicle-grid-carbon graph."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


KG_SCHEMA_VERSION = "2.0"
TRAIN_DAYS = tuple(range(1, 11))
VAL_DAYS = (11, 12)
TEST_DAYS = (13, 14)
SCENARIOS = ("Commercial", "Highway", "Office", "Residential")

NODE_TYPES = (
    "Region", "GridNode", "VPP", "Station", "Charger", "VehicleSession",
    "InferredVehicleClass", "ChargingEvent", "ParkingEvent", "CarbonRecord",
    "PolicyRule", "DemandResponseEvent", "DispatchPolicyProfile", "Episode",
    "TimeSlot", "TariffPeriod", "ChargerType", "SOCLevel", "Weather",
    "DayType", "Day", "FlexibilityClass",
)

RELATION_TYPES = (
    "located_in", "connected_to", "aggregated_by", "uses_charger", "has_vehicle_session",
    "inferred_as", "describes", "accounts_for", "contains_rule", "correlated_with",
    "occurs_on", "starts_at", "uses_tariff", "has_charger_type", "has_soc_level",
    "has_weather", "has_day_type", "classified_as", "affects",
)


@dataclass(frozen=True)
class NodeRecord:
    node_id: str
    node_type: str
    scenario: str = ""
    provenance: str = "main_raw"
    version: str = KG_SCHEMA_VERSION
    attributes_json: str = "{}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EdgeRecord:
    edge_id: str
    source: str
    relation: str
    target: str
    weight: float = 1.0
    confidence: float = 1.0
    provenance: str = "main_raw"
    version: str = KG_SCHEMA_VERSION
    attributes_json: str = "{}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def stable_id(*parts: object) -> str:
    return "_".join(str(part).strip().replace(" ", "_") for part in parts)
