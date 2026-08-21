"""P4-2: user_id 贯穿 Recommend / ChatRequest + 画像透传。

DoD:
- RecommendRequest / ChatRequest 含 user_id (Optional[str])
- POST /recommend 带 user_id → config 中权重反映画像
- 不带 user_id 的请求仍正常（向后兼容）
- user_id 经 anon_hash 后传给内部（明文不出现在 config/反馈中）
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from ev_charging.recsys.storage.sqlite_profile_store import SqliteProfileStore


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _seed_profile(db_path: Path, user_id: str, carbon: float = 0.9, cost: float = 0.1) -> None:
    """Create a profile with given sensitivities directly in SQLite."""
    from ev_charging.recsys.profile import BaseProfile
    from ev_charging.recsys.profile_manager import UserProfileManager

    store = SqliteProfileStore(db_path)
    profile = BaseProfile(
        user_id=user_id,
        dynamic_features={
            "carbon_sensitivity": carbon,
            "cost_sensitivity": cost,
            "time_sensitivity": 0.1,
        },
    )
    store.save(user_id, profile.to_dict())


def _base_request_body() -> dict:
    """Minimal valid RecommendRequest body (no user_id)."""
    return {
        "latitude": 31.2304,
        "longitude": 121.4737,
        "kwh": 30.0,
        "preferred_hour": 2,
    }


# ---------------------------------------------------------------------------
# Tests: Request model fields
# ---------------------------------------------------------------------------


class TestRecommendRequestHasUserId:
    """RecommendRequest 模型含 user_id 字段（Optional[str]）。"""

    def test_field_exists(self):
        from ev_charging.recsys.api.recommend import RecommendRequest

        fields = RecommendRequest.model_fields
        assert "user_id" in fields, "RecommendRequest 缺少 user_id 字段"

    def test_default_none(self):
        from ev_charging.recsys.api.recommend import RecommendRequest

        req = RecommendRequest(latitude=31.0, longitude=121.0)
        assert req.user_id is None

    def test_accepts_string(self):
        from ev_charging.recsys.api.recommend import RecommendRequest

        req = RecommendRequest(latitude=31.0, longitude=121.0, user_id="alice")
        assert req.user_id == "alice"


class TestChatRequestHasUserId:
    """ChatRequest 模型含 user_id 字段（P3-2 已加，此处回归验证）。"""

    def test_field_exists(self):
        from ev_charging.recsys.api.chat import ChatRequest

        fields = ChatRequest.model_fields
        assert "user_id" in fields, "ChatRequest 缺少 user_id 字段"

    def test_default_none(self):
        from ev_charging.recsys.api.chat import ChatRequest

        req = ChatRequest(message="hello")
        assert req.user_id is None

    def test_accepts_string(self):
        from ev_charging.recsys.api.chat import ChatRequest

        req = ChatRequest(message="hello", user_id="bob")
        assert req.user_id == "bob"


# ---------------------------------------------------------------------------
# Tests: /recommend with user_id uses profile weights
# ---------------------------------------------------------------------------


class TestRecommendWithUserIdUsesProfile:
    """POST /recommend 带 user_id → config 中权重反映画像。"""

    def test_carbon_heavy_profile_raises_carbon_weight(self, tmp_path):
        """carbon_sensitivity=0.9 的画像 → carbon_weight > cost_weight in config。"""
        from fastapi.testclient import TestClient

        from ev_charging.recsys.api import recommend as rec_mod

        db_path = tmp_path / "profiles.db"
        _seed_profile(db_path, "carbon_user", carbon=0.9, cost=0.1)

        store = SqliteProfileStore(db_path)
        rec_mod.init_profile_dependencies(store)

        try:
            client = TestClient(rec_mod.app)
            # Manually initialize app state (lifespan not triggered in tests)
            from ev_charging.recsys.tariff import TariffModel
            from ev_charging.recsys.optimizer import ChargingOptimizer
            from ev_charging.recsys.station import SHANGHAI_DEMO_STATIONS
            rec_mod.app.state.tariff = TariffModel()
            rec_mod.app.state.optimizer = ChargingOptimizer(tariff=rec_mod.app.state.tariff)
            rec_mod.app.state.stations = SHANGHAI_DEMO_STATIONS
            body = _base_request_body()
            body["user_id"] = "carbon_user"
            body["cost_weight"] = 0.5  # neutral request

            resp = client.post("/recommend", json=body)
            assert resp.status_code == 200, resp.text

            data = resp.json()
            config = data["config"]
            # carbon_weight should dominate cost_weight because profile says so
            assert config["carbon_weight"] > config["cost_weight"], (
                f"画像 carbon_sensitivity=0.9 → carbon_weight ({config['carbon_weight']:.3f}) "
                f"应 > cost_weight ({config['cost_weight']:.3f})"
            )
        finally:
            rec_mod._profile_store = None

    def test_cost_heavy_profile_raises_cost_weight(self, tmp_path):
        """cost_sensitivity=0.9 的画像 → cost_weight > carbon_weight in config。"""
        from fastapi.testclient import TestClient

        from ev_charging.recsys.api import recommend as rec_mod

        db_path = tmp_path / "profiles.db"
        _seed_profile(db_path, "cost_user", carbon=0.1, cost=0.9)

        store = SqliteProfileStore(db_path)
        rec_mod.init_profile_dependencies(store)

        try:
            client = TestClient(rec_mod.app)
            # Manually initialize app state (lifespan not triggered in tests)
            from ev_charging.recsys.tariff import TariffModel
            from ev_charging.recsys.optimizer import ChargingOptimizer
            from ev_charging.recsys.station import SHANGHAI_DEMO_STATIONS
            rec_mod.app.state.tariff = TariffModel()
            rec_mod.app.state.optimizer = ChargingOptimizer(tariff=rec_mod.app.state.tariff)
            rec_mod.app.state.stations = SHANGHAI_DEMO_STATIONS
            body = _base_request_body()
            body["user_id"] = "cost_user"
            body["cost_weight"] = 0.5

            resp = client.post("/recommend", json=body)
            assert resp.status_code == 200, resp.text

            data = resp.json()
            config = data["config"]
            assert config["cost_weight"] > config["carbon_weight"], (
                f"画像 cost_sensitivity=0.9 → cost_weight ({config['cost_weight']:.3f}) "
                f"应 > carbon_weight ({config['carbon_weight']:.3f})"
            )
        finally:
            rec_mod._profile_store = None

    def test_cross_request_hits_same_profile(self, tmp_path):
        """同一 user_id 跨请求命中同一画像（权重一致）。"""
        from fastapi.testclient import TestClient

        from ev_charging.recsys.api import recommend as rec_mod

        db_path = tmp_path / "profiles.db"
        _seed_profile(db_path, "repeat_user", carbon=0.8, cost=0.15)

        store = SqliteProfileStore(db_path)
        rec_mod.init_profile_dependencies(store)

        try:
            client = TestClient(rec_mod.app)
            # Manually initialize app state (lifespan not triggered in tests)
            from ev_charging.recsys.tariff import TariffModel
            from ev_charging.recsys.optimizer import ChargingOptimizer
            from ev_charging.recsys.station import SHANGHAI_DEMO_STATIONS
            rec_mod.app.state.tariff = TariffModel()
            rec_mod.app.state.optimizer = ChargingOptimizer(tariff=rec_mod.app.state.tariff)
            rec_mod.app.state.stations = SHANGHAI_DEMO_STATIONS
            body = _base_request_body()
            body["user_id"] = "repeat_user"

            resp1 = client.post("/recommend", json=body)
            resp2 = client.post("/recommend", json=body)
            assert resp1.status_code == 200
            assert resp2.status_code == 200

            c1 = resp1.json()["config"]
            c2 = resp2.json()["config"]
            assert c1["carbon_weight"] == c2["carbon_weight"]
            assert c1["cost_weight"] == c2["cost_weight"]
        finally:
            rec_mod._profile_store = None


# ---------------------------------------------------------------------------
# Tests: backward compatibility
# ---------------------------------------------------------------------------


class TestRecommendWithoutUserId:
    """不带 user_id 的请求仍正常（向后兼容）。"""

    def test_no_user_id_uses_request_weights(self):
        from fastapi.testclient import TestClient

        from ev_charging.recsys.api import recommend as rec_mod

        # Ensure no profile store
        rec_mod._profile_store = None

        client = TestClient(rec_mod.app)
        # Manually initialize app state (lifespan not triggered in tests)
        from ev_charging.recsys.tariff import TariffModel
        from ev_charging.recsys.optimizer import ChargingOptimizer
        from ev_charging.recsys.station import SHANGHAI_DEMO_STATIONS
        rec_mod.app.state.tariff = TariffModel()
        rec_mod.app.state.optimizer = ChargingOptimizer(tariff=rec_mod.app.state.tariff)
        rec_mod.app.state.stations = SHANGHAI_DEMO_STATIONS
        body = _base_request_body()
        body["cost_weight"] = 0.7

        resp = client.post("/recommend", json=body)
        assert resp.status_code == 200, resp.text

        data = resp.json()
        config = data["config"]
        assert config["cost_weight"] > config["carbon_weight"], (
            f"无画像时 cost_weight ({config['cost_weight']:.3f}) "
            f"应 > carbon_weight ({config['carbon_weight']:.3f})（请求 cost_weight=0.7）"
        )
        assert "distance_weight" in config
        assert "availability_weight" in config
        assert "satisfaction_weight" in config

    def test_no_user_id_no_crash(self):
        from fastapi.testclient import TestClient

        from ev_charging.recsys.api.recommend import app

        client = TestClient(app)
        # Manually initialize app state (lifespan not triggered in tests)
        from ev_charging.recsys.tariff import TariffModel
        from ev_charging.recsys.optimizer import ChargingOptimizer
        from ev_charging.recsys.station import SHANGHAI_DEMO_STATIONS
        app.state.tariff = TariffModel()
        app.state.optimizer = ChargingOptimizer(tariff=app.state.tariff)
        app.state.stations = SHANGHAI_DEMO_STATIONS
        body = _base_request_body()
        resp = client.post("/recommend", json=body)
        assert resp.status_code == 200
        assert "recommendations" in resp.json()


# ---------------------------------------------------------------------------
# Tests: user_id hashing
# ---------------------------------------------------------------------------


class TestUserIdHashedBeforeInternalUse:
    """API 层 user_id 经 anon_hash 后传给内部（明文不出现在 config 中）。"""

    def test_user_hash_in_response_not_plaintext(self, tmp_path):
        from fastapi.testclient import TestClient

        from ev_charging.recsys.api import recommend as rec_mod
        from ev_charging.recsys.storage.ids import anon_hash

        db_path = tmp_path / "profiles.db"
        _seed_profile(db_path, "privacy_user", carbon=0.7, cost=0.3)

        store = SqliteProfileStore(db_path)
        rec_mod.init_profile_dependencies(store)

        try:
            client = TestClient(rec_mod.app)
            # Manually initialize app state (lifespan not triggered in tests)
            from ev_charging.recsys.tariff import TariffModel
            from ev_charging.recsys.optimizer import ChargingOptimizer
            from ev_charging.recsys.station import SHANGHAI_DEMO_STATIONS
            rec_mod.app.state.tariff = TariffModel()
            rec_mod.app.state.optimizer = ChargingOptimizer(tariff=rec_mod.app.state.tariff)
            rec_mod.app.state.stations = SHANGHAI_DEMO_STATIONS
            body = _base_request_body()
            body["user_id"] = "privacy_user"

            resp = client.post("/recommend", json=body)
            assert resp.status_code == 200

            data = resp.json()
            expected_hash = anon_hash("privacy_user")
            assert data.get("user_hash") == expected_hash, (
                f"响应中应包含 user_hash={expected_hash}，"
                f"实际: {data.get('user_hash')}"
            )

            config_str = json.dumps(data.get("config", {}))
            assert "privacy_user" not in config_str, (
                "config 中不应出现明文 user_id"
            )
        finally:
            rec_mod._profile_store = None

    def test_policy_sync_prefers_newer_cloud_snapshot(self, tmp_path):
        import os
        import time
        from fastapi.testclient import TestClient

        from ev_charging.recsys.api import recommend as rec_mod

        workspace = tmp_path / "workspace"
        workspace.mkdir()
        local_policy = workspace / "policy.json"
        cloud_policy = workspace / "cloud_policy.json"
        local_policy.write_text(json.dumps({
            "type": "linear_softmax",
            "W": [[0, 0, 0, 0, 0, 0]] * 6,
            "dims": ["carbon", "cost", "distance", "availability", "time", "satisfaction"],
        }), encoding="utf-8")
        time.sleep(0.01)
        cloud_policy.write_text(json.dumps({
            "type": "linear_softmax",
            "W": [[1, 0, 0, 0, 0, 0]] * 6,
            "dims": ["carbon", "cost", "distance", "availability", "time", "satisfaction"],
        }), encoding="utf-8")
        cloud_mtime = local_policy.stat().st_mtime + 5
        os.utime(cloud_policy, (cloud_mtime, cloud_mtime))

        rec_mod.app.state.policy_sync = rec_mod.EdgeCloudPolicySync(local_policy, cloud_policy)
        rec_mod.app.state.rl_strategy = rec_mod.RLStrategy(policy_path=str(local_policy))
        rec_mod.app.state.tariff = rec_mod.TariffModel()
        rec_mod.app.state.optimizer = rec_mod.ChargingOptimizer(tariff=rec_mod.app.state.tariff)
        rec_mod.app.state.stations = rec_mod.SHANGHAI_DEMO_STATIONS

        client = TestClient(rec_mod.app)
        resp = client.post("/recommend", json=_base_request_body())
        assert resp.status_code == 200, resp.text
        config = resp.json()["config"]
        assert config["policy_source"] == "cloud"
        assert config["policy_synced_at"] is not None
        assert config["policy_local_path"] == str(local_policy)

    def test_health_reports_policy_status(self, tmp_path):
        from fastapi.testclient import TestClient

        from ev_charging.recsys.api import recommend as rec_mod

        workspace = tmp_path / "workspace"
        workspace.mkdir()
        bundled = tmp_path / "bundled_policy.json"
        bundled.write_text(json.dumps({
            "type": "sac_compat",
            "actor_W": [[0, 0, 0, 0, 0, 0]] * 6,
            "actor_b": [0, 0, 0, 0, 0, 0],
            "alpha": 0.2,
            "dims": ["carbon", "cost", "distance", "availability", "time", "satisfaction"],
        }), encoding="utf-8")
        local_policy = workspace / "policy.json"

        rec_mod.app.state.policy_sync = rec_mod.EdgeCloudPolicySync(local_policy, bundled_path=bundled)
        rec_mod.app.state.tariff = rec_mod.TariffModel()
        rec_mod.app.state.optimizer = rec_mod.ChargingOptimizer(tariff=rec_mod.app.state.tariff)
        rec_mod.app.state.stations = rec_mod.SHANGHAI_DEMO_STATIONS

        client = TestClient(rec_mod.app)
        resp = client.get("/health")
        assert resp.status_code == 200, resp.text
        payload = resp.json()
        assert payload["policy"]["source"] == "bundled"
        assert payload["policy"]["local_path"] == str(local_policy)
        assert payload["policy"]["synced_at"] is not None

    def test_health_reports_cloud_after_refresh(self, tmp_path):
        import os

        from fastapi.testclient import TestClient

        from ev_charging.recsys.api import recommend as rec_mod

        workspace = tmp_path / "workspace"
        workspace.mkdir()
        bundled = tmp_path / "bundled_policy.json"
        bundled.write_text(json.dumps({
            "type": "sac_compat",
            "actor_W": [[0, 0, 0, 0, 0, 0]] * 6,
            "actor_b": [0, 0, 0, 0, 0, 0],
            "alpha": 0.2,
            "dims": ["carbon", "cost", "distance", "availability", "time", "satisfaction"],
        }), encoding="utf-8")
        cloud_policy = workspace / "cloud_policy.json"
        cloud_policy.write_text(json.dumps({
            "type": "sac_compat",
            "actor_W": [[1, 0, 0, 0, 0, 0]] * 6,
            "actor_b": [1, 0, 0, 0, 0, 0],
            "alpha": 0.3,
            "dims": ["carbon", "cost", "distance", "availability", "time", "satisfaction"],
        }), encoding="utf-8")
        local_policy = workspace / "policy.json"

        sync = rec_mod.EdgeCloudPolicySync(local_policy, cloud_policy, bundled)
        cloud_mtime = local_policy.stat().st_mtime + 5
        os.utime(cloud_policy, (cloud_mtime, cloud_mtime))
        sync.refresh()
        rec_mod.app.state.policy_sync = sync
        rec_mod.app.state.tariff = rec_mod.TariffModel()
        rec_mod.app.state.optimizer = rec_mod.ChargingOptimizer(tariff=rec_mod.app.state.tariff)
        rec_mod.app.state.stations = rec_mod.SHANGHAI_DEMO_STATIONS

        client = TestClient(rec_mod.app)
        resp = client.get("/health")
        assert resp.status_code == 200, resp.text
        payload = resp.json()
        assert payload["policy"]["source"] == "cloud"
        assert payload["policy"]["local_path"] == str(local_policy)
        assert payload["policy"]["cloud_path"] == str(cloud_policy)

    def test_anon_hash_deterministic(self):
        """Same user_id → same hash (deterministic)."""
        from ev_charging.recsys.storage.ids import anon_hash

        h1 = anon_hash("test_user_123")
        h2 = anon_hash("test_user_123")
        assert h1 == h2
        assert len(h1) == 16  # 16 hex chars
