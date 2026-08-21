"""Amap (高德地图) routing wrapper + simulated availability model."""
from __future__ import annotations

import logging
import math
import os
import random
import time
from typing import Optional

import requests

logger = logging.getLogger(__name__)

_AMAP_BASE = "https://restapi.amap.com/v3/direction/driving"

# ── Named constants (M17 fix: replace magic numbers) ──
_URBAN_DETOUR_FACTOR = 1.35   # straight-line → road distance multiplier
_URBAN_AVG_SPEED_KMH = 30.0   # average urban driving speed


def get_route(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    api_key: Optional[str] = None,
) -> dict:
    """Return driving route from origin to destination.

    Falls back to straight-line distance estimate if API key not set.
    """
    api_key = api_key or os.environ.get("AMAP_API_KEY", "")
    if api_key:
        try:
            resp = requests.get(
                _AMAP_BASE,
                params={
                    "key": api_key,
                    "origin": f"{origin_lon},{origin_lat}",
                    "destination": f"{dest_lon},{dest_lat}",
                    "strategy": 0,
                    "extensions": "all",
                    "output": "json",
                },
                timeout=8,
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("status") == "1":
                route = data["route"]["paths"][0]
                steps_raw = route.get("steps", [])
                # 高德 driving 的完整 polyline 分布在每个 step.polyline，拼接为整条路线
                full_polyline = ";".join(s.get("polyline", "") for s in steps_raw)
                return {
                    "distance_km": round(int(route["distance"]) / 1000, 1),
                    "duration_min": round(int(route["duration"]) / 60),
                    "steps": _format_steps(steps_raw[:4]),
                    "polyline": parse_amap_polyline(full_polyline),
                    "source": "amap",
                }
        except Exception as e:
            logger.warning("Amap API request failed: %s — falling back to estimate", e)

    return _estimate_route(origin_lat, origin_lon, dest_lat, dest_lon)


def _format_steps(steps: list) -> list[str]:
    out = []
    for s in steps:
        inst = s.get("instruction", "")
        road = s.get("road", "")
        dist = s.get("distance", "")
        if inst:
            out.append(f"{inst}（{road} {dist}m）" if road else inst)
    return out


def parse_amap_polyline(raw: str) -> list[list[float]]:
    """解析高德 driving ``polyline`` 字符串为 ``[[lat, lng], ...]``。

    高德格式：``"lng,lat;lng,lat;..."``（部分响应带海拔 ``lng,lat,0``）。
    空串/异常段跳过；**相邻重复点去重**（拼接多 step polyline 时边界点会重复）。
    """
    points: list[list[float]] = []
    prev: list[float] | None = None
    if not raw:
        return points
    for seg in raw.split(";"):
        seg = seg.strip()
        if not seg:
            continue
        parts = seg.split(",")
        if len(parts) < 2:
            continue
        try:
            lng = float(parts[0])
            lat = float(parts[1])
        except ValueError:
            continue
        pt = [lat, lng]
        if pt != prev:
            points.append(pt)
            prev = pt
    return points


def _estimate_route(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> dict:
    """Straight-line distance * urban detour factor as fallback."""
    dlat = (lat2 - lat1) * math.pi / 180
    dlon = (lon2 - lon1) * math.pi / 180
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1 * math.pi / 180) * math.cos(
        lat2 * math.pi / 180
    ) * math.sin(dlon / 2) ** 2
    straight_km = 6371 * 2 * math.asin(math.sqrt(a))
    road_km = round(straight_km * _URBAN_DETOUR_FACTOR, 1)
    duration = round(road_km / _URBAN_AVG_SPEED_KMH * 60)
    return {
        "distance_km": road_km,
        "duration_min": duration,
        "steps": [f"沿主干道行驶约 {road_km} km（预计 {duration} 分钟）"],
        "polyline": [[lat1, lon1], [lat2, lon2]],
        "source": "estimate",
    }


# ---------------------------------------------------------------------------
# Simulated availability
# ---------------------------------------------------------------------------

_PEAK_HOURS = {7, 8, 9, 17, 18, 19, 20, 21}
_VALLEY_HOURS = {0, 1, 2, 3, 4, 5}


def simulate_availability(station: dict, hour: Optional[int] = None) -> dict:
    """Add simulated real-time availability to a station dict.

    Returns a new dict (does not mutate the input).
    Guards against connector_count=0 (M15 fix).

    Availability varies by:
    - Time of day (peak/valley/normal)
    - Station power level (high-power stations attract more users)
    - Station-specific randomness (seeded by station id + hour)
    """
    if hour is None:
        hour = time.localtime().tm_hour

    # Base occupancy by time of day
    if hour in _PEAK_HOURS:
        base_occupancy = 0.70
    elif hour in _VALLEY_HOURS:
        base_occupancy = 0.15
    else:
        base_occupancy = 0.40

    # Station-specific adjustments
    total = station.get("connector_count", 4)
    power = station.get("max_power_kw", 60.0)

    # High-power stations are more popular (more EV drivers seek them out)
    if power >= 180:
        base_occupancy = min(base_occupancy + 0.15, 0.95)
    elif power >= 120:
        base_occupancy = min(base_occupancy + 0.08, 0.90)

    # Named brand stations (Tesla, XPeng, NIO) tend to be busier
    name = station.get("name", "")
    if any(kw in name for kw in ("特斯拉", "Tesla", "小鹏", "蔚来", "NIO")):
        base_occupancy = min(base_occupancy + 0.10, 0.90)

    # Guard against zero connectors
    if total <= 0:
        return {
            **station,
            "available_connectors": 0,
            "occupied_connectors": 0,
            "wait_min": 0,
            "availability_pct": 0,
            "simulated": True,
        }

    rng = random.Random(station["id"] + str(hour))
    # Per-station variance: ±20% around base occupancy
    variance = 0.8 + 0.4 * rng.random()
    occupancy = min(base_occupancy * variance, 0.98)
    occupied = min(round(total * occupancy), total)
    available_count = max(0, total - occupied)

    wait_min = 0 if available_count > 0 else round(8 + rng.random() * 25)

    return {
        **station,
        "available_connectors": available_count,
        "occupied_connectors": occupied,
        "wait_min": wait_min,
        "availability_pct": round(available_count / total * 100),
        "simulated": True,
    }
