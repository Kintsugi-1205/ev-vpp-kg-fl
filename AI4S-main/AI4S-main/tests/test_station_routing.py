"""ev_charging.stations.station_routing 单元测试 — polyline 解析与返回。"""
from __future__ import annotations

import ev_charging.stations.station_routing as sr


class _FakeResp:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self._payload = payload
        self.status_code = status

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


def test_parse_amap_polyline_basic() -> None:
    # 高德格式 "lng,lat;lng,lat;..." → [[lat,lng], ...]
    assert sr.parse_amap_polyline("121.47,31.23;121.48,31.24") == [
        [31.23, 121.47],
        [31.24, 121.48],
    ]


def test_parse_amap_polyline_elevation_and_malformed() -> None:
    # 带海拔 ",0"；非法段跳过；空串返回 []
    parsed = sr.parse_amap_polyline("121.47,31.23,0;bad;x,9;121.48,31.24")
    assert parsed == [[31.23, 121.47], [31.24, 121.48]]
    assert sr.parse_amap_polyline("") == []


def test_get_route_amap_returns_polyline(monkeypatch) -> None:
    # Arrange: 真实高德 driving 把 polyline 放在每个 step 下（path 级无 polyline）
    monkeypatch.setenv("AMAP_API_KEY", "testkey")
    amap_payload = {
        "status": "1",
        "route": {"paths": [{
            "distance": "1500",
            "duration": "180",
            "steps": [
                {"instruction": "向前", "road": "南京路", "distance": "700",
                 "polyline": "121.47,31.23;121.475,31.235"},
                {"instruction": "右转", "road": "淮海路", "distance": "800",
                 "polyline": "121.475,31.235;121.48,31.24"},
            ],
        }]},
    }
    monkeypatch.setattr(sr.requests, "get", lambda *a, **k: _FakeResp(amap_payload))

    # Act
    route = sr.get_route(31.23, 121.47, 31.24, 121.48)

    # Assert
    assert route["source"] == "amap"
    assert route["distance_km"] == 1.5
    # 两段 step polyline 拼接，边界重复点 [31.235,121.475] 去重
    assert route["polyline"] == [[31.23, 121.47], [31.235, 121.475], [31.24, 121.48]]


def test_get_route_fallback_returns_two_point_polyline(monkeypatch) -> None:
    # 无 key → 直线估算，polyline 为 [origin, dest] 两点
    monkeypatch.delenv("AMAP_API_KEY", raising=False)
    route = sr.get_route(31.23, 121.47, 31.24, 121.48)
    assert route["source"] == "estimate"
    assert route["polyline"] == [[31.23, 121.47], [31.24, 121.48]]
    assert len(route["polyline"]) == 2
