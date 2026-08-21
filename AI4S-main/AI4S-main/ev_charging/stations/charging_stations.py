"""充电站数据源 — 高德 POI 搜索 (主) + Open Charge Map (备) + 本地缓存。

数据优先级：
1. 高德地图周边搜索（AMAP_API_KEY）— 真实上海充电站
2. Open Charge Map（OCM_API_KEY）— 国际数据备用
3. 本地 JSON 缓存（24h TTL）
"""
from __future__ import annotations

import json
import logging
import math
import os
import time
from pathlib import Path
from typing import Optional

import requests

logger = logging.getLogger(__name__)

_CACHE_DIR = Path(__file__).parent.parent / "data" / "charging_stations"
_CACHE_TTL_S = 86400  # 1 day

# Shanghai bounding box
_SHANGHAI_BBOX = {"lat_min": 30.7, "lat_max": 31.5, "lon_min": 121.0, "lon_max": 121.9}

# ── API endpoints ──
AMAP_POI_BASE = "https://restapi.amap.com/v3/place/around"
OCM_API_BASE = "https://api.openchargemap.io/v3/poi/"

# ── Input validation constants ──
_LAT_RANGE = (-90.0, 90.0)
_LON_RANGE = (-180.0, 180.0)
_RADIUS_RANGE = (0.1, 500.0)  # km
_MAX_RESULTS_RANGE = (1, 500)

# 高德充电站 POI 类型编码
_AMAP_CHARGING_TYPES = "011100|011101|011102"  # 充电站/充电桩/换电站


def _validate_coords(lat: float, lon: float) -> None:
    """Validate latitude and longitude are in valid ranges."""
    if not (_LAT_RANGE[0] <= lat <= _LAT_RANGE[1]):
        raise ValueError(f"lat must be in [{_LAT_RANGE[0]}, {_LAT_RANGE[1]}], got {lat}")
    if not (_LON_RANGE[0] <= lon <= _LON_RANGE[1]):
        raise ValueError(f"lon must be in [{_LON_RANGE[0]}, {_LON_RANGE[1]}], got {lon}")


def _cache_path(region: str) -> Path:
    return _CACHE_DIR / f"{region}.json"


def _is_fresh(path: Path) -> bool:
    return path.exists() and (time.time() - path.stat().st_mtime) < _CACHE_TTL_S


def fetch_stations(
    region: str = "shanghai",
    lat: float = 31.23,
    lon: float = 121.47,
    radius_km: float = 10.0,
    max_results: int = 50,
    api_key: Optional[str] = None,
) -> list[dict]:
    """Return list of charging stations near (lat, lon).

    数据源优先级：高德 POI > OCM API > 本地缓存。
    无 API key 时直接使用缓存（不再 fallback 到硬编码 seed）。

    Raises:
        ValueError: If lat/lon/radius_km/max_results are out of valid range.
    """
    # ── Input validation ──
    _validate_coords(lat, lon)
    if not (_RADIUS_RANGE[0] <= radius_km <= _RADIUS_RANGE[1]):
        raise ValueError(f"radius_km must be in [{_RADIUS_RANGE[0]}, {_RADIUS_RANGE[1]}], got {radius_km}")
    if not (_MAX_RESULTS_RANGE[0] <= max_results <= _MAX_RESULTS_RANGE[1]):
        raise ValueError(f"max_results must be in [{_MAX_RESULTS_RANGE[0]}, {_MAX_RESULTS_RANGE[1]}], got {max_results}")

    cache = _cache_path(region)

    # 1. 高德 POI 搜索（优先）
    amap_key = api_key or os.environ.get("AMAP_API_KEY", "")
    if amap_key:
        try:
            stations = _fetch_amap_poi(lat, lon, radius_km, max_results, amap_key)
            if stations:
                _CACHE_DIR.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps(stations, ensure_ascii=False))
                logger.info("Fetched %d stations from Amap POI", len(stations))
                return stations
        except Exception as e:
            logger.warning("Amap POI request failed: %s — trying OCM", e)

    # 2. OCM API（备用）
    ocm_key = os.environ.get("OCM_API_KEY", "")
    if ocm_key:
        try:
            resp = requests.get(
                OCM_API_BASE,
                params={
                    "output": "json",
                    "latitude": lat,
                    "longitude": lon,
                    "distance": radius_km,
                    "distanceunit": "km",
                    "maxresults": max_results,
                    "compact": True,
                    "verbose": False,
                    "key": ocm_key,
                },
                timeout=10,
            )
            resp.raise_for_status()
            stations = _normalize_ocm(resp.json())
            if stations:
                _CACHE_DIR.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps(stations, ensure_ascii=False))
                logger.info("Fetched %d stations from OCM", len(stations))
                return stations
        except Exception as e:
            logger.warning("OCM API request failed: %s — falling back to cache", e)

    # 3. 本地缓存
    if cache.exists():
        logger.info("Using cached station data (%d bytes)", cache.stat().st_size)
        return json.loads(cache.read_text())

    logger.warning("No API key set and no cache available — returning empty list")
    return []


def _fetch_amap_poi(
    lat: float,
    lon: float,
    radius_km: float,
    max_results: int,
    api_key: str,
) -> list[dict]:
    """Fetch charging stations via Amap (高德) POI around-search.

    Docs: https://lbs.amap.com/api/webservice/guide/api/search#around
    """
    # 高德 radius 单位是米，上限 50000
    radius_m = min(int(radius_km * 1000), 50000)
    # 高德每页最多 25 条
    page_size = min(max_results, 25)
    total_pages = math.ceil(max_results / page_size)

    all_stations = []
    for page in range(1, total_pages + 1):
        resp = requests.get(
            AMAP_POI_BASE,
            params={
                "key": api_key,
                "location": f"{lon},{lat}",
                "keywords": "充电站|充电桩",
                "types": _AMAP_CHARGING_TYPES,
                "radius": radius_m,
                "offset": page_size,
                "page": page,
                "output": "json",
                "extensions": "all",
            },
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()

        if data.get("status") != "1":
            logger.warning("Amap POI returned status=%s, info=%s", data.get("status"), data.get("info"))
            break

        pois = data.get("pois", [])
        if not pois:
            break

        all_stations.extend(_normalize_amap(pois))

        # 实际返回数 < page_size → 没有更多了
        if len(pois) < page_size:
            break

    return all_stations


def _normalize_amap(pois: list[dict]) -> list[dict]:
    """Normalize Amap POI response to station schema.

    Amap schema:
        id, name, type, address, location (lon,lat), tel, biz_ext (rating etc.)

    Power and connector count are inferred from name keywords since
    Amap POI API doesn't provide charging-specific details directly.
    """
    out = []
    for poi in pois:
        location = poi.get("location", "")
        if not location or "," not in location:
            continue
        try:
            lon_str, lat_str = location.split(",")
            lat, lon = float(lat_str), float(lon_str)
        except (ValueError, TypeError):
            continue

        # 高德 biz_ext 可能含评分
        biz = poi.get("biz_ext") or {}
        rating = biz.get("rating")
        try:
            rating = float(rating) if rating and rating != "[]" else None
        except (ValueError, TypeError):
            rating = None

        # 从站名推断功率和桩数（高德不直接提供）
        name = poi.get("name", "充电站")
        max_power, connector_count = _infer_charging_specs(name, poi.get("address", ""))

        # 从站名提取运营商（括号外的部分通常是品牌名）
        operator = _extract_operator(name)

        out.append({
            "id": f"amap-{poi.get('id', '')}",
            "name": name,
            "operator": operator,
            "lat": lat,
            "lon": lon,
            "address": poi.get("address", "") if isinstance(poi.get("address"), str) else "",
            "max_power_kw": max_power,
            "connector_count": connector_count,
            "status": "available",
            "rating": rating,
            "source": "amap",
        })
    return out


# ── 功率/桩数推断规则 ──

# 站名关键词 → (功率kW, 桩数)
_POWER_KEYWORDS = [
    # 超充/超级充电
    (["超级充电", "超充站", "超充中心", "液冷超充"], 360.0, 16),
    (["超充"], 240.0, 12),
    # 快充
    (["快充", "直流快充"], 120.0, 8),
    # 大功率
    (["大功率", "高功率"], 180.0, 10),
    # 品牌超充
    (["特斯拉超级充电", "Tesla Supercharger"], 250.0, 8),
    (["埃安超级", "AION"], 180.0, 10),
    (["小鹏超级充电", "小鹏S4"], 480.0, 8),
    (["蔚来换电", "NIO Power"], 0.0, 4),  # 换电站特殊
    # 慢充/交流
    (["慢充", "交流充电", "家用"], 7.0, 2),
]

# 运营商品牌映射
_OPERATOR_KEYWORDS = {
    "特斯拉": "特斯拉",
    "Tesla": "特斯拉",
    "小鹏": "小鹏汽车",
    "蔚来": "蔚来",
    "NIO": "蔚来",
    "埃安": "广汽埃安",
    "AION": "广汽埃安",
    "比亚迪": "比亚迪",
    "国家电网": "国家电网",
    "南方电网": "南方电网",
    "特来电": "特来电",
    "星星充电": "星星充电",
    "普天": "普天新能源",
    "云快充": "云快充",
    "宝马": "宝马",
    "奔驰": "奔驰",
    "保时捷": "保时捷",
}


def _infer_charging_specs(name: str, address: str) -> tuple[float, int]:
    """Infer max_power_kw and connector_count from station name.

    Returns (max_power_kw, connector_count).
    """
    text = f"{name} {address}"
    for keywords, power, connectors in _POWER_KEYWORDS:
        for kw in keywords:
            if kw in text:
                return power, connectors
    # 默认：普通公共充电站
    return 60.0, 6


def _extract_operator(name: str) -> str:
    """Extract operator brand from station name."""
    for keyword, operator in _OPERATOR_KEYWORDS.items():
        if keyword in name:
            return operator
    # 括号里的内容通常是场地名而非运营商
    # 去掉括号内容后取前几个字作为运营商候选
    base = name.split("(")[0].split("（")[0].strip()
    if base and len(base) <= 12:
        return base
    return "未知运营商"


def _normalize_ocm(raw: list[dict]) -> list[dict]:
    """Flatten OCM response to minimal schema.

    Skips entries with missing or invalid coordinates (H6 fix).
    """
    out = []
    for item in raw:
        addr = item.get("AddressInfo", {})
        connections = item.get("Connections", [])
        max_kw = max(
            (c.get("PowerKW") or 0 for c in connections), default=0
        )

        # Guard against None/missing coordinates
        lat = addr.get("Latitude")
        lon = addr.get("Longitude")
        if lat is None or lon is None:
            logger.debug(
                "Skipping OCM station id=%s: missing coordinates (lat=%s, lon=%s)",
                item.get("ID", "?"), lat, lon,
            )
            continue
        try:
            lat, lon = float(lat), float(lon)
        except (TypeError, ValueError):
            logger.debug("Skipping OCM station id=%s: non-numeric coordinates", item.get("ID", "?"))
            continue

        out.append({
            "id": f"ocm-{item.get('ID', '')}",
            "name": addr.get("Title", "充电站"),
            "operator": (item.get("OperatorInfo") or {}).get("Title", "未知运营商"),
            "lat": lat,
            "lon": lon,
            "address": addr.get("AddressLine1", "") + " " + addr.get("Town", ""),
            "max_power_kw": max_kw,
            "connector_count": len(connections),
            "status": "available",
        })
    return out


def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute haversine distance in km between two points."""
    dlat = (lat2 - lat1) * math.pi / 180
    dlon = (lon2 - lon1) * math.pi / 180
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1 * math.pi / 180) * math.cos(
        lat2 * math.pi / 180
    ) * math.sin(dlon / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def nearest_stations(
    lat: float,
    lon: float,
    region: str = "shanghai",
    top_n: int = 3,
    api_key: Optional[str] = None,
) -> list[dict]:
    """Return top_n nearest stations with distance (km) added.

    Returns new dicts (not mutating cached data) — M12 fix.
    """
    stations = fetch_stations(region=region, lat=lat, lon=lon, api_key=api_key)

    def _dist(s: dict) -> float:
        return _haversine(lat, lon, s["lat"], s["lon"])

    ranked = sorted(stations, key=_dist)[:top_n]
    # Return copies with distance_km added — avoids mutating cached dicts
    result = []
    for s in ranked:
        station_copy = {**s, "distance_km": round(_dist(s), 2)}
        result.append(station_copy)
    return result
