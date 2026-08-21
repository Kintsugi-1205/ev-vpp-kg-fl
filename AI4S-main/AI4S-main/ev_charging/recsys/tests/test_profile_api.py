"""P4-1 profile + feedback API 端点测试（TDD RED → GREEN）。

覆盖 recsys/api/profile_api.py 的 5 个端点：
- GET  /profile/{user_id}             → 画像 / 404
- GET  /profile/{user_id}/segment     → 分群字符串
- POST /feedback/satisfaction          → JSONL + 画像更新 + 422 校验
- POST /feedback/adjustment           → JSONL
- POST /feedback/cancel               → JSONL

recsys 自包含：仅 import ev_charging.recsys.* 与标准库，绝不 import credit/ 或 trust/。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ev_charging.recsys.profile import BaseProfile
from ev_charging.recsys.profile_manager import UserProfileManager
from ev_charging.recsys.storage.jsonl_feedback_log import JsonlFeedbackLog
from ev_charging.recsys.storage.sqlite_profile_store import SqliteProfileStore


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def store(tmp_path: Path) -> SqliteProfileStore:
    return SqliteProfileStore(tmp_path / "test_profiles.db")


@pytest.fixture()
def log(tmp_path: Path) -> JsonlFeedbackLog:
    return JsonlFeedbackLog(tmp_path / "feedback_logs")


@pytest.fixture()
def manager(store: SqliteProfileStore) -> UserProfileManager:
    return UserProfileManager(store=store)


@pytest.fixture()
def client(
    store: SqliteProfileStore,
    log: JsonlFeedbackLog,
    manager: UserProfileManager,
) -> TestClient:
    """构建挂载了 profile_api router 的 FastAPI TestClient，注入测试依赖。"""
    from ev_charging.recsys.api.profile_api import init_dependencies, router

    init_dependencies(store=store, log=log, manager=manager)

    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _jsonl_line_count(log: JsonlFeedbackLog) -> int:
    return len(log.read_all())


def _save_profile(store: SqliteProfileStore, user_id: str) -> BaseProfile:
    profile = BaseProfile(user_id=user_id)
    store.save(user_id, profile.to_dict())
    return profile


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestGetProfile:
    """GET /profile/{user_id}"""

    def test_get_profile_not_found(self, client: TestClient) -> None:
        """不存在的 user_id → 404。"""
        resp = client.get("/profile/ghost-user")
        assert resp.status_code == 404

    def test_get_profile_returns_saved(
        self, client: TestClient, store: SqliteProfileStore
    ) -> None:
        """先 save profile → GET 返回正确画像。"""
        user_id = "user-42"
        _save_profile(store, user_id)

        resp = client.get(f"/profile/{user_id}")
        assert resp.status_code == 200

        body = resp.json()
        assert body["user_id"] == user_id
        # 画像应包含完整的结构键
        for key in (
            "static_features",
            "dynamic_features",
            "behavioral_patterns",
            "preference_weights",
            "metadata",
        ):
            assert key in body


class TestGetSegment:
    """GET /profile/{user_id}/segment"""

    def test_get_segment_returns_valid_segment(self, client: TestClient, store: SqliteProfileStore) -> None:
        """GET /segment → 有效分群字符串。"""
        user_id = "user-seg-1"
        _save_profile(store, user_id)

        resp = client.get(f"/profile/{user_id}/segment")
        assert resp.status_code == 200

        body = resp.json()
        assert "segment" in body
        assert isinstance(body["segment"], str)
        assert len(body["segment"]) > 0


class TestPostSatisfaction:
    """POST /feedback/satisfaction"""

    def test_post_satisfaction_writes_jsonl(
        self, client: TestClient, log: JsonlFeedbackLog
    ) -> None:
        """POST /feedback/satisfaction → JSONL +1 行。"""
        before = _jsonl_line_count(log)
        resp = client.post(
            "/feedback/satisfaction",
            json={
                "user_id": "user-fb-1",
                "rating": 4.0,
                "strategy_id": "strat-1",
                "session_id": "sess-1",
            },
        )
        assert resp.status_code == 200
        assert _jsonl_line_count(log) == before + 1

        body = resp.json()
        assert "feedback_id" in body
        assert body["feedback_id"].startswith("FB-")

    def test_post_satisfaction_updates_profile(
        self,
        client: TestClient,
        store: SqliteProfileStore,
    ) -> None:
        """POST 后画像 data_confidence 增加。"""
        user_id = "user-fb-2"
        _save_profile(store, user_id)
        old_confidence = store.load(user_id)["metadata"]["data_confidence"]

        resp = client.post(
            "/feedback/satisfaction",
            json={
                "user_id": user_id,
                "rating": 5.0,
                "strategy_id": "strat-1",
                "session_id": "sess-1",
            },
        )
        assert resp.status_code == 200

        new_profile = store.load(user_id)
        assert new_profile is not None
        new_confidence = new_profile["metadata"]["data_confidence"]
        assert new_confidence > old_confidence

    def test_post_satisfaction_rating_out_of_range_422(
        self, client: TestClient
    ) -> None:
        """rating=0 或 rating=6 → 422（Pydantic ge/le 校验）。"""
        for bad_rating in (0.0, 6.0):
            resp = client.post(
                "/feedback/satisfaction",
                json={
                    "user_id": "user-fb-bad",
                    "rating": bad_rating,
                    "strategy_id": "strat-1",
                    "session_id": "sess-1",
                },
            )
            assert resp.status_code == 422, f"rating={bad_rating} should be 422"


class TestPostAdjustment:
    """POST /feedback/adjustment"""

    def test_post_adjustment_writes_jsonl(
        self, client: TestClient, log: JsonlFeedbackLog
    ) -> None:
        """POST /feedback/adjustment → JSONL +1。"""
        before = _jsonl_line_count(log)
        resp = client.post(
            "/feedback/adjustment",
            json={
                "user_id": "user-adj-1",
                "original_strategy_id": "strat-orig",
                "adjusted_strategy_id": "strat-new",
                "adjustment_type": "time_shift",
                "reason": "会议延后",
            },
        )
        assert resp.status_code == 200
        assert _jsonl_line_count(log) == before + 1

        body = resp.json()
        assert "feedback_id" in body
        assert body["feedback_id"].startswith("FB-")


class TestPostCancel:
    """POST /feedback/cancel"""

    def test_post_cancel_writes_jsonl(
        self, client: TestClient, log: JsonlFeedbackLog
    ) -> None:
        """POST /feedback/cancel → JSONL +1。"""
        before = _jsonl_line_count(log)
        resp = client.post(
            "/feedback/cancel",
            json={
                "user_id": "user-cancel-1",
                "strategy_id": "strat-1",
                "reason": "不想充了",
            },
        )
        assert resp.status_code == 200
        assert _jsonl_line_count(log) == before + 1

        body = resp.json()
        assert "feedback_id" in body
        assert body["feedback_id"].startswith("FB-")
