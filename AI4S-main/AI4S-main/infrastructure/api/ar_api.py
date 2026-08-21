"""AR 导航路由端点 — 选站后取真实路网 polyline + ARPayload。

GET /ar/route（由 scripts/carbon_api_server.py 以 /api 前缀挂载，对外即
/api/ar/route）：

  输入用户位置 + 选中充电站坐标/名称 → 返回
    1. 高德 driving **真实路网 polyline**（无 AMAP_API_KEY 时 get_route
       自动回退用户↔站点两点直线）；
    2. 距离 / 时长 / 路线步骤；
    3. ARPayload（站点 marker + 路线 + HUD + 节费/减碳），供 nanobot 前端
       overlay 的 ArNavigator 渲染 WebXR AR + Leaflet 路线。

薄封装：仅做 envelope 化 + 组装；业务在 stations/recsys 服务层。
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Query

from ev_charging.recsys.ci_forecast import get_provider
from ev_charging.recsys.modal.ar_payload import build_ar_payload
from ev_charging.recsys.tariff import TariffModel
from ev_charging.stations.station_routing import get_route
from infrastructure.core.envelope import ApiEnvelope

router = APIRouter(tags=["ar"])

_tariff = TariffModel()
_ci_provider = get_provider()


def _grade(ci_g_kwh: float, baseline: float = 400.0) -> str:
    """AR 展示用的简易碳信用评级（A/B/C）；权威评级在 /trip/complete。"""
    ratio = ci_g_kwh / baseline if baseline > 0 else 1.0
    if ratio < 0.6:
        return "A"
    if ratio < 0.9:
        return "B"
    return "C"


@router.get("/ar/route")
def ar_route(
    user_lat: float = Query(..., ge=-90, le=90, description="用户纬度 WGS84"),
    user_lng: float = Query(..., ge=-180, le=180, description="用户经度 WGS84"),
    station_lat: float = Query(..., ge=-90, le=90, description="充电站纬度"),
    station_lng: float = Query(..., ge=-180, le=180, description="充电站经度"),
    station_name: str = Query(..., min_length=1, description="充电站名称"),
    kwh: float = Query(30.0, gt=0, le=200, description="预估充电量 kWh"),
    region: str = Query("shanghai_public", description="电价/CI 区域"),
    max_power_kw: float = Query(60.0, gt=0, description="站点额定功率 kW"),
) -> dict:
    """选中充电站 → 真实路网路线 + ARPayload（envelope）。"""
    # 1. 真实路网 polyline（高德 driving；无 key 回归直线）
    route = get_route(user_lat, user_lng, station_lat, station_lng)
    polyline = route.get("polyline") or [
        [user_lat, user_lng],
        [station_lat, station_lng],
    ]

    # 2. 碳强度 + 电价 + 费用/碳/评级（开充时段取当前）
    hour = datetime.now().hour
    ci_reading = _ci_provider.get_ci(hour, region)
    ci_g_kwh = ci_reading.ci_g_kwh
    green_ratio = ci_reading.green_ratio
    period = _tariff.get_period(hour, region).name
    cost_cny = _tariff.estimate_cost(kwh=kwh, hour=hour, region=region).cost_cny
    carbon_kg = round(ci_g_kwh * kwh / 1000.0, 4)

    # 3. 组 ARPayload（route_polyline 注入真实路网）
    recommendation = {
        "station_id": station_name,
        "station_name": station_name,
        "latitude": station_lat,
        "longitude": station_lng,
        "distance_km": route.get("distance_km", 0.0),
        "charger_type": "fast",
        "rated_power_kw": max_power_kw,
        "cost_cny": cost_cny,
        "carbon_kg": carbon_kg,
        "grade": _grade(ci_g_kwh),
        "period": period,
        "green_ratio": green_ratio,
    }
    ar_payload = build_ar_payload(
        recommendation=recommendation,
        user_location=(user_lat, user_lng),
        route_polyline=polyline,
    )

    return ApiEnvelope.ok(
        data={
            "polyline": polyline,
            "distance_km": route.get("distance_km", 0.0),
            "duration_min": route.get("duration_min", 0),
            "steps": route.get("steps", []),
            "route_source": route.get("source"),
            "ar_payload": ar_payload.to_dict(),
        }
    ).to_dict()
