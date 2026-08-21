"""infrastructure.api.ar_api 端点测试 — /api/ar/route 返回真实路网 + ARPayload。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from scripts.carbon_api_server import create_app


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def test_ar_route_returns_polyline_and_payload(client: TestClient, monkeypatch) -> None:
    # 无 AMAP_API_KEY → 后端走两点直线回退，避免真实网络（测试确定性）
    monkeypatch.delenv("AMAP_API_KEY", raising=False)

    resp = client.get("/api/ar/route", params={
        "user_lat": 31.2304,
        "user_lng": 121.4737,
        "station_lat": 31.2450,
        "station_lng": 121.4800,
        "station_name": "测试充电站",
        "kwh": 30,
    })

    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    data = body["data"]

    # polyline 至少两点
    assert isinstance(data["polyline"], list)
    assert len(data["polyline"]) >= 2

    # ARPayload 结构化：target_station 为对象、route.points 为列表
    ar = data["ar_payload"]
    assert isinstance(ar["target_station"], dict)
    assert ar["target_station"]["name"] == "测试充电站"
    assert isinstance(ar["route"]["points"], list)
    assert len(ar["route"]["points"]) >= 2
    assert "save_cny" in ar and "save_co2_kg" in ar


def test_ar_route_rejects_bad_coords(client: TestClient) -> None:
    # 纬度越界 → 422
    resp = client.get("/api/ar/route", params={
        "user_lat": 999, "user_lng": 121.47,
        "station_lat": 31.24, "station_lng": 121.48,
        "station_name": "x",
    })
    assert resp.status_code == 422
