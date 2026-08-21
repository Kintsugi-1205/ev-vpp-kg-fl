"""Charging station data model and geospatial utilities.

Provides Station dataclass for representing EV charging stations and
haversine-based distance calculation for proximity queries.

Usage:
    from ev_charging.recsys.station import Station, haversine_km, find_nearby

    station = Station(
        station_id="SH-PD-001",
        name="浦东世纪公园充电站",
        latitude=31.2150,
        longitude=121.5440,
        charger_type="fast",
        rated_power_kw=120.0,
        region="shanghai_public",
    )
    dist = haversine_km(31.2304, 121.4737, station.latitude, station.longitude)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

EARTH_RADIUS_KM = 6371.0  # Mean Earth radius in kilometers

CHARGER_TYPES = {
    "slow": {"code": 1, "typical_power_kw": 7.0, "label": "慢充 (AC)"},
    "fast": {"code": 2, "typical_power_kw": 60.0, "label": "快充 (DC)"},
    "ultra_fast": {"code": 3, "typical_power_kw": 150.0, "label": "超充 (DC)"},
}


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Station:
    """Single EV charging station.

    Immutable — safe for concurrent reads and use as dict keys.
    """

    station_id: str  # Unique identifier (e.g., "SH-PD-001")
    name: str  # Human-readable name
    latitude: float  # Decimal degrees (WGS84)
    longitude: float  # Decimal degrees (WGS84)
    charger_type: str = "fast"  # "slow" | "fast" | "ultra_fast"
    rated_power_kw: float = 60.0  # Charger rated capacity
    region: str = "shanghai_public"  # Tariff region key
    available: bool = True  # Whether station is currently operational
    amenities: tuple[str, ...] = ()  # e.g., ("restroom", "wifi", "cafe")

    def __post_init__(self) -> None:
        if not -90 <= self.latitude <= 90:
            raise ValueError(
                f"latitude must be in [-90, 90], got {self.latitude}"
            )
        if not -180 <= self.longitude <= 180:
            raise ValueError(
                f"longitude must be in [-180, 180], got {self.longitude}"
            )
        if self.charger_type not in CHARGER_TYPES:
            raise ValueError(
                f"charger_type must be one of {list(CHARGER_TYPES)}, "
                f"got '{self.charger_type}'"
            )
        if self.rated_power_kw <= 0:
            raise ValueError(
                f"rated_power_kw must be > 0, got {self.rated_power_kw}"
            )

    @property
    def charger_code(self) -> int:
        """Numeric charger type code (matches EpisodeData.charger_type_code)."""
        return CHARGER_TYPES[self.charger_type]["code"]

    @property
    def charger_label(self) -> str:
        """Human-readable charger type label."""
        return CHARGER_TYPES[self.charger_type]["label"]


@dataclass(frozen=True)
class StationWithDistance:
    """Station annotated with distance from a query point."""

    station: Station
    distance_km: float


@dataclass(frozen=True)
class UserLocation:
    """User's current position for proximity queries."""

    latitude: float
    longitude: float

    def __post_init__(self) -> None:
        if not -90 <= self.latitude <= 90:
            raise ValueError(
                f"latitude must be in [-90, 90], got {self.latitude}"
            )
        if not -180 <= self.longitude <= 180:
            raise ValueError(
                f"longitude must be in [-180, 180], got {self.longitude}"
            )


# ---------------------------------------------------------------------------
# Geospatial Functions
# ---------------------------------------------------------------------------


def haversine_km(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> float:
    """Calculate great-circle distance between two points using haversine formula.

    Args:
        lat1, lon1: First point (decimal degrees)
        lat2, lon2: Second point (decimal degrees)

    Returns:
        Distance in kilometers.
    """
    lat1_r, lon1_r = math.radians(lat1), math.radians(lon1)
    lat2_r, lon2_r = math.radians(lat2), math.radians(lon2)

    dlat = lat2_r - lat1_r
    dlon = lon2_r - lon1_r

    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(dlon / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return EARTH_RADIUS_KM * c


def distance_to_station(
    user: UserLocation, station: Station
) -> float:
    """Calculate distance from user to station in km."""
    return haversine_km(
        user.latitude, user.longitude,
        station.latitude, station.longitude,
    )


def find_nearby(
    stations: Sequence[Station],
    user: UserLocation,
    max_radius_km: float = 10.0,
    available_only: bool = True,
) -> list[StationWithDistance]:
    """Find stations within a radius of the user, sorted by distance.

    Args:
        stations: Collection of stations to search
        user: User's current location
        max_radius_km: Maximum search radius in km
        available_only: If True, exclude stations where available=False

    Returns:
        List of StationWithDistance, sorted by distance ascending.
    """
    results: list[StationWithDistance] = []
    for s in stations:
        if available_only and not s.available:
            continue
        dist = distance_to_station(user, s)
        if dist <= max_radius_km:
            results.append(StationWithDistance(station=s, distance_km=round(dist, 3)))

    results.sort(key=lambda x: x.distance_km)
    return results


def filter_by_charger_type(
    stations: Sequence[Station],
    charger_type: str,
) -> list[Station]:
    """Filter stations by charger type.

    Args:
        stations: Collection of stations
        charger_type: "slow" | "fast" | "ultra_fast"

    Returns:
        Filtered list of matching stations.
    """
    if charger_type not in CHARGER_TYPES:
        raise ValueError(
            f"charger_type must be one of {list(CHARGER_TYPES)}, "
            f"got '{charger_type}'"
        )
    return [s for s in stations if s.charger_type == charger_type]


# ---------------------------------------------------------------------------
# Sample Data (Shanghai demo stations)
# ---------------------------------------------------------------------------

SHANGHAI_DEMO_STATIONS: tuple[Station, ...] = (
    Station(
        station_id="SH-PD-001",
        name="浦东世纪公园充电站",
        latitude=31.2150,
        longitude=121.5440,
        charger_type="fast",
        rated_power_kw=120.0,
        region="shanghai_public",
        amenities=("restroom", "cafe"),
    ),
    Station(
        station_id="SH-PD-002",
        name="浦东陆家嘴充电站",
        latitude=31.2363,
        longitude=121.5015,
        charger_type="ultra_fast",
        rated_power_kw=180.0,
        region="shanghai_public",
        amenities=("restroom", "wifi"),
    ),
    Station(
        station_id="SH-HP-001",
        name="黄浦南京路充电站",
        latitude=31.2350,
        longitude=121.4730,
        charger_type="fast",
        rated_power_kw=60.0,
        region="shanghai_public",
    ),
    Station(
        station_id="SH-XH-001",
        name="徐汇漕河泾充电站",
        latitude=31.1700,
        longitude=121.4000,
        charger_type="slow",
        rated_power_kw=7.0,
        region="shanghai_public",
        amenities=("wifi",),
    ),
    Station(
        station_id="SH-JA-001",
        name="静安寺充电站",
        latitude=31.2230,
        longitude=121.4470,
        charger_type="fast",
        rated_power_kw=120.0,
        region="shanghai_public",
        amenities=("restroom", "cafe", "wifi"),
    ),
    Station(
        station_id="SH-MH-001",
        name="闵行虹桥充电站",
        latitude=31.1950,
        longitude=121.3340,
        charger_type="ultra_fast",
        rated_power_kw=200.0,
        region="shanghai_public",
        available=False,  # Under maintenance for demo
    ),
)
