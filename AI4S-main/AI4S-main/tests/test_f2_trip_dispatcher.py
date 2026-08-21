"""F2 trip_api 遥测分发器：真实遥测 / 模拟兜底切换。"""
from __future__ import annotations

import os

import pytest


@pytest.fixture
def trip_client(tmp_path, monkeypatch):
    """挂载 trip router 的最小 FastAPI 测试客户端。"""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from infrastructure.api import trip_api

    # 测试用 carbon_api 积分账本目录（避免污染源码树）
    monkeypatch.chdir(tmp_path)
    (tmp_path / "carbon_trust" / "trust" / "credit_registry").mkdir(parents=True, exist_ok=True)
    trip_api.init_trip_dependencies(
        registry_dir=str(tmp_path / "carbon_trust" / "trust" / "credit_registry"),
        chain_path=str(tmp_path / "anchor_chain.jsonl"),
    )

    app = FastAPI()
    app.include_router(trip_api.router, prefix="/api")
    return TestClient(app)


def test_trip_complete_simulate_when_no_telemetry(trip_client):
    """无 telemetry → 走 _simulate_session（演示路径）。"""
    resp = trip_client.post("/api/trip/complete", json={
        "user": "alice", "station_name": "SH-PUD-A01",
        "energy_kwh": 30.0, "ended_at": "2025-06-15T10:00:00Z",
    })
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert "ci_g_per_kwh" in body["data"]["accounting"]


def test_trip_complete_telemetry_path(trip_client):
    """有 telemetry → 走 account_from_telemetry（真实 LCA）。"""
    telemetry = {
        "ci_series": [200.0, 210.0, 220.0, 215.0, 205.0],
        "green_ratio": 0.7,
    }
    resp = trip_client.post("/api/trip/complete", json={
        "user": "bob", "station_name": "SH-PUD-B02",
        "energy_kwh": 50.0,
        "ended_at": "2025-06-15T14:00:00Z",
        "telemetry": telemetry,
    })
    assert resp.status_code == 200
    body = resp.json()
    # ci_mean ≈ 210.0（5 个采样均值）
    assert abs(body["data"]["accounting"]["ci_g_per_kwh"] - 210.0) < 1.0
    assert body["data"]["accounting"]["green_ratio"] == 0.7


def test_trip_complete_demo_mode_forces_simulation(trip_client, monkeypatch):
    """TRIP_MODE=demo → 即使有 telemetry 也走模拟。"""
    monkeypatch.setenv("TRIP_MODE", "demo")
    telemetry = {"ci_mean": 100.0, "green_ratio": 0.95}
    resp = trip_client.post("/api/trip/complete", json={
        "user": "carol", "station_name": "SH-PUD-C03",
        "energy_kwh": 30.0,
        "ended_at": "2025-06-15T03:00:00Z",  # valley 时段（低 CI）
        "telemetry": telemetry,
    })
    assert resp.status_code == 200
    body = resp.json()
    # 模拟路径：valley 时段 base CI=150 + 站级 hash 偏移；与 telemetry 100 无关
    assert body["data"]["accounting"]["ci_g_per_kwh"] != 100.0


def test_account_from_telemetry_unit():
    """account_from_telemetry 单元测试：字段对齐 _simulate_session。"""
    from carbon_trust.engine.realtime_engine import account_from_telemetry

    out = account_from_telemetry(
        station="SH-X", energy_kwh=40.0,
        telemetry={"ci_series": [300.0, 320.0, 310.0], "green_ratio": 0.5},
    )
    assert set(out.keys()) == {
        "ci_mean", "ci_low", "ci_high", "green_ratio", "saved_kg", "coal_saved_kg"
    }
    assert abs(out["ci_mean"] - 310.0) < 1.0
    # saved_kg = 40 * (570 - 310) / 1000 = 10.4
    assert abs(out["saved_kg"] - 10.4) < 0.1


def test_account_from_telemetry_defaults():
    """缺省字段：ci_mean 回退 350；CI95 ±5%；green_ratio=0.45。"""
    from carbon_trust.engine.realtime_engine import account_from_telemetry

    out = account_from_telemetry(
        station="SH-Y", energy_kwh=10.0, telemetry={},
    )
    assert out["ci_mean"] == 350.0
    assert out["ci_low"] == 332.5  # 350 * 0.95
    assert out["ci_high"] == 367.5
    assert out["green_ratio"] == 0.45
