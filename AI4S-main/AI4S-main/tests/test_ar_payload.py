"""ev_charging.recsys.modal.ar_payload 单元测试 — route_polyline 注入。"""
from __future__ import annotations

from ev_charging.recsys.modal.ar_payload import build_ar_payload, _normalize_point


def _recommendation() -> dict:
    return {
        "station_id": "S1",
        "station_name": "站A",
        "latitude": 31.24,
        "longitude": 121.48,
        "distance_km": 1.2,
        "charger_type": "fast",
        "rated_power_kw": 60.0,
        "cost_cny": 9.5,
        "carbon_kg": 3.0,
        "grade": "A",
        "period": "valley",
        "green_ratio": 0.6,
    }


def test_route_polyline_injected() -> None:
    # 3 点真实路网 → route.points 长度 = 3，且首点来自 polyline（非两点直线）
    poly = [[31.23, 121.47], [31.235, 121.475], [31.24, 121.48]]
    payload = build_ar_payload(_recommendation(), (31.23, 121.47), route_polyline=poly)
    assert payload.route is not None
    assert len(payload.route.points) == 3
    assert payload.route.points[0] == {"lat": 31.23, "lng": 121.47}


def test_route_polyline_fallback_two_points() -> None:
    # 不传 route_polyline → 回退用户↔站点两点直线（向后兼容）
    payload = build_ar_payload(_recommendation(), (31.23, 121.47))
    assert payload.route is not None
    assert len(payload.route.points) == 2


def test_normalize_point_variants() -> None:
    assert _normalize_point([31.23, 121.47]) == {"lat": 31.23, "lng": 121.47}
    assert _normalize_point({"lat": 31.23, "lng": 121.47}) == {"lat": 31.23, "lng": 121.47}
    assert _normalize_point(None) is None
    assert _normalize_point([1]) is None
    assert _normalize_point("x") is None
