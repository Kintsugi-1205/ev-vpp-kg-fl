"""Station data bridge — converts between live station dicts and frozen Station.

Two station data sources exist in the codebase:
- ``recsys/station.py`` Station: frozen dataclass (station_id, name, lat, lon, power, region, available)
- ``data_sources.charging_stations`` + ``station_routing``: live dicts
  (id, name, operator, lat, lon, max_power_kw, connector_count, available_connectors, wait_min, ...)

This module provides bidirectional conversion.
"""

from __future__ import annotations

from ev_charging.recsys.scoring import LiveStationData
from ev_charging.recsys.station import Station


def live_dict_to_station(d: dict, region: str = "shanghai_public") -> Station:
    """Convert a live station dict to a frozen Station dataclass.

    Field mapping:
    - id → station_id
    - name → name
    - lat/lon → latitude/longitude
    - max_power_kw → rated_power_kw
    - power level inferred from max_power_kw → charger_type
    """
    power = d.get("max_power_kw", 60.0)
    if power >= 150:
        charger_type = "ultra_fast"
    elif power >= 50:
        charger_type = "fast"
    else:
        charger_type = "slow"

    return Station(
        station_id=str(d.get("id", "unknown")),
        name=d.get("name", "充电站"),
        latitude=d["lat"],
        longitude=d["lon"],
        charger_type=charger_type,
        rated_power_kw=power,
        region=region,
        available=d.get("status", "available") == "available",
    )


def live_dict_to_live_data(d: dict) -> LiveStationData:
    """Extract live supplementary data from a station dict."""
    return LiveStationData(
        distance_km=d.get("distance_km", 0.0),
        available_connectors=d.get("available_connectors", 0),
        connector_count=d.get("connector_count", 0),
        wait_min=d.get("wait_min", 0),
        max_power_kw=d.get("max_power_kw"),
    )


def station_to_live_dict(s: Station, distance_km: float = 0.0) -> dict:
    """Convert a Station dataclass to a live dict (for skill wrapper compat)."""
    return {
        "id": s.station_id,
        "name": s.name,
        "operator": "unknown",
        "lat": s.latitude,
        "lon": s.longitude,
        "address": "",
        "max_power_kw": s.rated_power_kw,
        "connector_count": 4,
        "available_connectors": 4 if s.available else 0,
        "distance_km": distance_km,
        "wait_min": 0,
        "status": "available" if s.available else "unavailable",
    }
