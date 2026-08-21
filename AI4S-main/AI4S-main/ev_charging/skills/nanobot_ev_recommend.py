"""nanobot skill wrapper: EV充电策略推荐（含路线续航分析+充电站推荐）"""
import argparse
import json
import logging
import math
import sys
import os
import time
from pathlib import Path

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logger = logging.getLogger(__name__)

BATTERY_KWH = 60.0          # 默认电池容量
KWH_PER_KM = 0.165          # 典型城市/高速混合能耗

# ── 地名解析：高德地理编码 API（真实数据，替代硬编码坐标表）──
_PLACE_SEARCH_API = "https://restapi.amap.com/v3/place/text"  # POI 搜索（比 geocode 对地名/地标更准，如「华东理工大学徐汇校区」geocode 会偏到徐家汇）
_GEOCODE_CACHE_PATH = Path(__file__).parent.parent / "data" / "geocode_cache.json"
_GEOCODE_CACHE_TTL_S = 30 * 86400  # 30 天，地名坐标基本不变


def _load_geocode_cache() -> dict:
    if _GEOCODE_CACHE_PATH.exists():
        try:
            data = json.loads(_GEOCODE_CACHE_PATH.read_text())
            if time.time() - data.get("_ts", 0) < _GEOCODE_CACHE_TTL_S:
                return data.get("entries", {})
        except Exception:
            pass
    return {}


def _save_geocode_cache(entries: dict) -> None:
    try:
        _GEOCODE_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _GEOCODE_CACHE_PATH.write_text(
            json.dumps({"_ts": time.time(), "entries": entries}, ensure_ascii=False)
        )
    except Exception as e:
        logger.warning("写入地理编码缓存失败: %s", e)


def _resolve_location(name: str, region: str = "上海") -> tuple[float, float] | None:
    """通过高德地理编码 API 将地名解析为坐标（带本地缓存，无硬编码坐标表）。"""
    if not name:
        return None

    cache = _load_geocode_cache()
    if name in cache:
        lat, lon = cache[name]
        return lat, lon

    api_key = os.environ.get("AMAP_API_KEY", "")
    if not api_key:
        logger.warning("AMAP_API_KEY 未设置，无法解析地名 %r", name)
        return None

    try:
        resp = requests.get(
            _PLACE_SEARCH_API,
            params={"key": api_key, "keywords": name, "city": region,
                    "citylimit": "true", "output": "json"},
            timeout=8,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") == "1" and data.get("pois"):
            location = data["pois"][0]["location"]  # "lon,lat"
            lon_str, lat_str = location.split(",")
            lat, lon = float(lat_str), float(lon_str)
            cache[name] = (lat, lon)
            _save_geocode_cache(cache)
            return lat, lon
        logger.warning("高德 POI 搜索未找到结果: %s (status=%s)", name, data.get("status"))
    except Exception as e:
        logger.warning("高德 POI 搜索请求失败: %s — %s", name, e)

    return None


def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat = (lat2 - lat1) * math.pi / 180
    dlon = (lon2 - lon1) * math.pi / 180
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1 * math.pi / 180) * math.cos(
        lat2 * math.pi / 180
    ) * math.sin(dlon / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def carbon_only(region: str):
    cef = 570.0
    source_name = "fallback"
    try:
        from infrastructure.data_sources.grid_carbon import MEEAnnualSource
        from datetime import datetime as _dt
        _now = _dt.now()
        _result = MEEAnnualSource().fetch(_now.year, _now.month, _now.day)
        if _result is not None:
            _row = _result.cef_hourly[_result.cef_hourly["Hour"] == _now.hour]
            if not _row.empty:
                cef = float(_row.iloc[0]["CEF_g_kWh"])
                source_name = _result.source_name
    except Exception:
        pass
    label = "优质绿电窗口" if cef < 450 else ("一般" if cef < 650 else "高碳时段")
    print(json.dumps({
        "region": region,
        "carbon_intensity_g_kwh": round(cef, 1),
        "source": source_name,
        "label": label,
    }, ensure_ascii=False, indent=2))


def recommend(
    user: str,
    soc: float,
    target_soc: float,
    dest_lat: float,
    dest_lon: float,
    from_lat: float | None,
    from_lon: float | None,
    from_name: str,
    dest_name: str,
    hours: float,
    region: str,
):
    from datetime import datetime
    from ev_charging.stations.charging_stations import nearest_stations
    from ev_charging.stations.station_routing import simulate_availability, get_route

    # ── 1. 续航分析（仅当提供起点时）──────────────────────────────
    trip_analysis = None
    charge_lat, charge_lon = dest_lat, dest_lon
    charge_label = dest_name or "目的地"

    if from_lat is not None and from_lon is not None:
        straight_km = _haversine(from_lat, from_lon, dest_lat, dest_lon)
        road_km = round(straight_km * 1.35, 1)
        available_kwh = soc / 100.0 * BATTERY_KWH
        trip_kwh = round(road_km * KWH_PER_KM, 1)
        arrival_kwh = available_kwh - trip_kwh
        arrival_soc = round(arrival_kwh / BATTERY_KWH * 100, 1)

        if arrival_soc >= 20:
            strategy = "charge_at_destination"
        elif arrival_soc >= 5:
            strategy = "charge_at_destination_low"
        else:
            # 续航不够，找中途补电点
            strategy = "charge_en_route"
            charge_lat = (from_lat + dest_lat) / 2
            charge_lon = (from_lon + dest_lon) / 2
            charge_label = "中途补电点"

        trip_analysis = {
            "from": from_name,
            "to": dest_name,
            "road_km": road_km,
            "trip_energy_kwh": trip_kwh,
            "current_soc_pct": soc,
            "estimated_arrival_soc_pct": max(arrival_soc, 0),
            "strategy": strategy,
            "feasible": arrival_soc > 5,
        }
    else:
        strategy = "charge_at_destination"

    # ── 2. 获取充电站 ────────────────────────────────────────────
    stations = nearest_stations(lat=charge_lat, lon=charge_lon, region=region, top_n=3)
    hour = datetime.now().hour
    stations = [simulate_availability(s, hour) for s in stations]

    # ── 3. 碳强度 ────────────────────────────────────────────────
    carbon_intensity = 570.0  # fallback
    try:
        from infrastructure.data_sources.grid_carbon import MEEAnnualSource
        from datetime import datetime as _dt
        _now = _dt.now()
        _result = MEEAnnualSource().fetch(_now.year, _now.month, _now.day)
        if _result is not None:
            _row = _result.cef_hourly[_result.cef_hourly["Hour"] == _now.hour]
            if not _row.empty:
                carbon_intensity = float(_row.iloc[0]["CEF_g_kWh"])
    except Exception:
        pass
    carbon_label = "优质" if carbon_intensity < 450 else ("一般" if carbon_intensity < 650 else "偏高")

    # ── 4. 权重评分 (Unified 6-D) ──────────────────────────────────
    from datetime import datetime as _dt
    from ev_charging.recsys.scoring import UnifiedScorer, LiveStationData
    from ev_charging.recsys.station import Station as _RecStation
    from ev_charging.recsys.optimizer import CandidatePlan as _CandidatePlan
    from ev_charging.recsys.tariff import TariffModel as _TariffModel
    from ev_charging.recsys.ci_forecast import get_provider as _get_ci_provider

    _tariff = _TariffModel()
    _ci_provider = _get_ci_provider()

    # Get weights from RL strategy (6-dim, with policy auto-load)
    try:
        from ev_charging.recsys.rl.rl_strategy import RLStrategy
        _hour = _dt.now().hour
        _reading = _ci_provider.get_ci(_hour, "shanghai_public")
        context = {
            "soc": soc / 100.0,
            "ci": carbon_intensity,
            "tariff": _tariff.get_period(_hour, "shanghai_public").price_cny_kwh,
            "hours_left": hours,
            "distance": stations[0]["distance_km"] if stations else 10.0,
            "availability": (stations[0]["available_connectors"] / max(stations[0]["connector_count"], 1)) if stations else 0.5,
        }
        _policy_path = os.path.join(os.path.dirname(__file__), "..", "recsys", "workspace", "policy.json")
        weights = RLStrategy(policy_path=_policy_path).recommend_weights(context)
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("RL strategy unavailable: %s — using uniform", e)
        weights = None  # UnifiedScorer uses equal weights

    _scorer = UnifiedScorer(
        tariff=_tariff,
        ci_provider=_ci_provider,
        weights=weights,
        max_radius_km=20.0,
    )

    results = []
    for s in stations:
        # 目的地→充电站的最后一公里路线
        last_mile = get_route(charge_lat, charge_lon, s["lat"], s["lon"])

        # Build CandidatePlan + LiveStationData for unified scoring
        _power = s["max_power_kw"]
        _charger = "ultra_fast" if _power >= 150 else ("fast" if _power >= 50 else "slow")
        _rec_station = _RecStation(
            station_id=str(s["id"]),
            name=s["name"],
            latitude=s["lat"],
            longitude=s["lon"],
            charger_type=_charger,
            rated_power_kw=_power,
            region="shanghai_public",
        )
        _plan = _CandidatePlan(
            station=_rec_station,
            hour=_dt.now().hour,
            kwh=(target_soc - soc) / 100.0 * BATTERY_KWH,
            ci_g_kwh=carbon_intensity,
            distance_km=s["distance_km"],
            available_connectors=s.get("available_connectors", 0),
            connector_count=s.get("connector_count", 0),
            wait_min=s.get("wait_min", 0),
        )
        _live = LiveStationData(
            distance_km=s["distance_km"],
            available_connectors=s.get("available_connectors", 0),
            connector_count=s.get("connector_count", 0),
            wait_min=s.get("wait_min", 0),
        )
        _breakdown = _scorer.score(_plan, live=_live)
        # Invert: UnifiedScorer is lower=better; skill output expects higher=better for ranking
        score = round(1.0 - _breakdown.total_score, 3)

        # 从出发地到充电站的总路线（起点→目的地→充电站）
        total_km: float | None = None
        if from_lat is not None:
            origin_to_dest = _haversine(from_lat, from_lon, charge_lat, charge_lon) * 1.35
            total_km = round(origin_to_dest + last_mile["distance_km"], 1)

        results.append({
            "rank": 0,
            "station": {
                "id": s["id"], "name": s["name"], "operator": s["operator"],
                "address": s["address"], "max_power_kw": s["max_power_kw"],
                "dist_from_dest_km": s["distance_km"],   # 目的地到充电站
                "dist_from_origin_km": total_km,          # 出发地到充电站（含行程）
                "available": s["available_connectors"],
                "total": s["connector_count"],
                "wait_min": s["wait_min"],
            },
            "last_mile_route": last_mile,
            "score": score,
            "score_breakdown": _breakdown.to_dict(),
        })

    results.sort(key=lambda x: -x["score"])
    for i, r in enumerate(results):
        r["rank"] = i + 1

    # ── 5. 充电时长估算 ───────────────────────────────────────────
    charge_needed_kwh = (target_soc - soc) / 100.0 * BATTERY_KWH
    best_kw = results[0]["station"]["max_power_kw"] if results else 60.0
    charge_min = round(charge_needed_kwh / best_kw * 60)

    output = {
        "user": user,
        "current_soc": soc,
        "target_soc": target_soc,
        "carbon_intensity": {"value_g_kwh": round(carbon_intensity, 1), "label": carbon_label},
        "charge_estimate": {"energy_needed_kwh": round(charge_needed_kwh, 1), "at_max_power_min": charge_min},
        "charging_area": charge_label,
        "recommended_stations": results,
        "advice": _advice(results, carbon_intensity, hours, charge_min, trip_analysis),
    }
    if trip_analysis:
        output["trip_analysis"] = trip_analysis

    print(json.dumps(output, ensure_ascii=False, indent=2))


def _advice(results: list, ci: float, hours: float, charge_min: int, trip: dict | None) -> str:
    lines = []

    # 续航摘要
    if trip:
        a_soc = trip["estimated_arrival_soc_pct"]
        feasible = trip["feasible"]
        strategy = trip["strategy"]
        lines.append(
            f"📍 {trip['from']} → {trip['to']}，"
            f"约 {trip['road_km']} km，预计到达时 SOC 约 {max(a_soc, 0):.0f}%。"
        )
        if not feasible:
            lines.append("⚠️ 当前电量不足以直达，已在中途规划补电站。")
        elif strategy == "charge_at_destination_low":
            lines.append("⚠️ 到达时电量偏低（<20%），建议抵达后立即充电。")

    if not results:
        lines.append("附近暂未找到充电站数据。")
        return " ".join(lines)

    best = results[0]["station"]
    wait = best["wait_min"]
    drive_min = results[0]["last_mile_route"]["duration_min"]
    total_min = drive_min + wait + charge_min
    avail_str = "空位充足" if best["available"] > 2 else (
        "仅剩少量空位" if best["available"] > 0 else f"当前满桩，预计等待 {wait} 分钟")

    # 距离描述：有起点时显示完整路程，否则显示距目的地
    if best["dist_from_origin_km"] is not None:
        dist_desc = (
            f"全程约 {best['dist_from_origin_km']} km（含末程 {best['dist_from_dest_km']} km 停车）"
        )
    else:
        dist_desc = f"距目的地 {best['dist_from_dest_km']} km"

    lines.append(
        f"⚡ 推荐：{best['name']}，{dist_desc}。"
        f"{avail_str}，{best['max_power_kw']} kW，充电约 {charge_min} 分钟。"
    )

    # 对比说明（次选更近但空位少）
    if len(results) > 1:
        second = results[1]["station"]
        if second["dist_from_dest_km"] < best["dist_from_dest_km"]:
            lines.append(
                f"（{second['name']} 距目的地更近 {second['dist_from_dest_km']} km，"
                f"但当前仅 {second['available']} 个空位）"
            )

    if ci < 450:
        lines.append("🌿 当前绿电比例高，建议现在充电。")
    elif ci > 650:
        lines.append("⏰ 碳强度偏高，时间充裕可等凌晨低谷再充。")

    return " ".join(lines)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--mode", default="recommend", choices=["recommend", "carbon_only"])
    p.add_argument("--user", default="anonymous")
    p.add_argument("--soc", type=float, default=50.0)
    p.add_argument("--target-soc", type=float, default=90.0)
    # 目的地：优先用 --dest 名称（自动解析坐标）
    p.add_argument("--dest", default=None, help="目的地名称，自动转坐标")
    p.add_argument("--lat", type=float, default=31.2304)
    p.add_argument("--lon", type=float, default=121.4737)
    # 起点（可选）：提供后进行续航分析
    p.add_argument("--from-loc", default=None, dest="from_loc", help="出发地名称（如'浦东机场'）")
    p.add_argument("--from-lat", type=float, default=None)
    p.add_argument("--from-lon", type=float, default=None)
    # 可用时间
    p.add_argument("--hours", type=float, default=2.0, help="在目的地停留时间（小时），默认2小时")
    p.add_argument("--region", default="shanghai")
    args = p.parse_args()

    # ── H15 fix: SOC bounds validation ──
    if not (0.0 <= args.soc <= 100.0):
        print(f"错误: --soc 必须在 [0, 100] 范围内，当前值 {args.soc}", file=sys.stderr)
        sys.exit(1)
    if not (0.0 <= args.target_soc <= 100.0):
        print(f"错误: --target-soc 必须在 [0, 100] 范围内，当前值 {args.target_soc}", file=sys.stderr)
        sys.exit(1)
    if args.target_soc <= args.soc:
        print(f"警告: --target-soc ({args.target_soc}) ≤ --soc ({args.soc})，无需充电", file=sys.stderr)

    # 解析目的地坐标
    dest_lat, dest_lon = args.lat, args.lon
    dest_name = args.dest or ""
    if args.dest:
        coord = _resolve_location(args.dest)
        if coord:
            dest_lat, dest_lon = coord

    # 解析起点坐标
    from_lat, from_lon = args.from_lat, args.from_lon
    from_name = args.from_loc or ""
    if args.from_loc:
        coord = _resolve_location(args.from_loc)
        if coord:
            from_lat, from_lon = coord

    if args.mode == "carbon_only":
        carbon_only(args.region)
    else:
        recommend(
            user=args.user,
            soc=args.soc,
            target_soc=args.target_soc,
            dest_lat=dest_lat,
            dest_lon=dest_lon,
            from_lat=from_lat,
            from_lon=from_lon,
            from_name=from_name,
            dest_name=dest_name,
            hours=args.hours,
            region=args.region,
        )
