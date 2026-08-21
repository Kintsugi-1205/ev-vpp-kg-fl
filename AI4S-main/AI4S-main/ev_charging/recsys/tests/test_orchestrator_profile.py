"""P3-2: Orchestrator 外侧补 load_profile / collect_feedback 确定性节点。

DoD:
- chat 后画像被读取注入
- 末尾 JSONL+1 含稳定 strategy_id
- 端到端集成通过
- 无 profile_store 时向后兼容
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from ev_charging.recsys.agents.intent_parser import ChargingIntent
from ev_charging.recsys.agents.orchestrator import ChatResult, Orchestrator
from ev_charging.recsys.storage.jsonl_feedback_log import JsonlFeedbackLog
from ev_charging.recsys.storage.sqlite_profile_store import SqliteProfileStore
from ev_charging.recsys.storage.strategy_cache import StrategyCache


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_orchestrator(
    fake_llm,
    profile_store=None,
    feedback_log=None,
) -> Orchestrator:
    """Create an Orchestrator with test doubles."""
    return Orchestrator(
        llm_client=fake_llm,
        profile_store=profile_store,
        feedback_log=feedback_log,
    )


def _intent_json() -> str:
    """Return a valid intent JSON string for the fake LLM."""
    return json.dumps({
        "charge_to": 80,
        "charge_to_unit": "percent",
        "deadline": None,
        "deadline_hour": None,
        "budget": "别太贵",
        "budget_max_cny": None,
        "green_pref": None,
        "green_pref_weight": 0.3,
        "speed_pref": None,
        "charger_type": None,
        "exclude": [],
        "route": None,
        "time_context": None,
        "preferred_hour": None,
        "confidence": 0.8,
    })


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestOrchestratorAcceptsProfileStore:
    """test_orchestrator_accepts_profile_store: Orchestrator 构造接受 profile_store 参数"""

    def test_accepts_profile_store(self, fake_llm_client, tmp_db_path):
        store = SqliteProfileStore(tmp_db_path)
        orch = _make_orchestrator(fake_llm_client, profile_store=store)
        assert orch._profile_store is store

    def test_profile_store_defaults_none(self, fake_llm_client):
        orch = _make_orchestrator(fake_llm_client)
        assert orch._profile_store is None


class TestOrchestratorAcceptsFeedbackLog:
    """test_orchestrator_accepts_feedback_log: Orchestrator 构造接受 feedback_log 参数"""

    def test_accepts_feedback_log(self, fake_llm_client, tmp_path):
        log = JsonlFeedbackLog(tmp_path / "feedback")
        orch = _make_orchestrator(fake_llm_client, feedback_log=log)
        assert orch._feedback_log is log

    def test_feedback_log_defaults_none(self, fake_llm_client):
        orch = _make_orchestrator(fake_llm_client)
        assert orch._feedback_log is None


class TestChatLoadsProfile:
    """test_chat_loads_profile: chat 调用时如果有 user_id + profile_store，画像被加载"""

    def test_loads_profile_when_user_and_store(
        self, fake_llm_client, tmp_db_path, monkeypatch
    ):
        store = SqliteProfileStore(tmp_db_path)
        orch = _make_orchestrator(fake_llm_client, profile_store=store)

        # Spy on UserProfileManager.get_or_create
        from ev_charging.recsys.profile_manager import UserProfileManager

        original_get_or_create = UserProfileManager.get_or_create
        called_with = {}

        def spy_get_or_create(self, user_id):
            called_with["user_id"] = user_id
            return original_get_or_create(self, user_id)

        monkeypatch.setattr(UserProfileManager, "get_or_create", spy_get_or_create)

        fake_llm_client.set_response(_intent_json())
        orch.chat("便宜点充电", user_id="alice")

        assert called_with.get("user_id") == "alice", (
            "get_or_create 未被调用或 user_id 不对"
        )

    def test_skips_profile_when_default_user(
        self, fake_llm_client, tmp_db_path, monkeypatch
    ):
        store = SqliteProfileStore(tmp_db_path)
        orch = _make_orchestrator(fake_llm_client, profile_store=store)

        from ev_charging.recsys.profile_manager import UserProfileManager

        called = {"count": 0}

        def spy_get_or_create(self, user_id):
            called["count"] += 1
            return UserProfileManager.get_or_create.__wrapped__(self, user_id)

        # No monkeypatch needed — just check that default user doesn't trigger load
        fake_llm_client.set_response(_intent_json())
        orch.chat("便宜点充电")  # user_id defaults to "default"

        # profile should NOT be loaded for "default" user
        # Verify by checking the store has no entries
        assert not store.exists("default"), (
            "default 用户不应触发画像加载"
        )


class TestChatCollectsFeedback:
    """test_chat_collects_feedback: chat 后 JSONL 新增 1 条反馈事件（含 strategy_id）"""

    def test_collects_feedback_event(self, fake_llm_client, tmp_path):
        log = JsonlFeedbackLog(tmp_path / "feedback")
        orch = _make_orchestrator(fake_llm_client, feedback_log=log)

        fake_llm_client.set_response(_intent_json())
        orch.chat("便宜点充电", user_id="bob")

        events = log.read_all()
        assert len(events) == 1, f"期望 1 条反馈事件，实际 {len(events)}"
        assert "strategy_id" in events[0], "反馈事件缺少 strategy_id"

    def test_no_feedback_when_no_log(self, fake_llm_client):
        orch = _make_orchestrator(fake_llm_client)
        fake_llm_client.set_response(_intent_json())
        # Should not raise
        result = orch.chat("便宜点充电", user_id="bob")
        assert result.narrative is not None


class TestFeedbackHasStableStrategyId:
    """test_feedback_has_stable_strategy_id: 反馈事件的 strategy_id 非空且确定性"""

    def test_strategy_id_non_empty(self, fake_llm_client, tmp_path):
        log = JsonlFeedbackLog(tmp_path / "feedback")
        orch = _make_orchestrator(fake_llm_client, feedback_log=log)

        fake_llm_client.set_response(_intent_json())
        orch.chat("便宜点充电", user_id="charlie")

        events = log.read_all()
        sid = events[0]["strategy_id"]
        assert sid, "strategy_id 不能为空"
        assert sid.startswith("STG-"), f"strategy_id 应以 STG- 开头，实际: {sid}"

    def test_strategy_id_deterministic(self, fake_llm_client, tmp_path):
        """同输入 → 同 strategy_id（确定性）。"""
        log = JsonlFeedbackLog(tmp_path / "feedback")
        orch = _make_orchestrator(fake_llm_client, feedback_log=log)

        # Call twice with same inputs
        fake_llm_client.set_response(_intent_json())
        orch.chat("便宜点充电", user_id="dave")
        events_1 = log.read_all()

        orch.clear_history()
        fake_llm_client.set_response(_intent_json())
        orch.chat("便宜点充电", user_id="dave")
        events_2 = log.read_all()

        assert events_1[0]["strategy_id"] == events_2[1]["strategy_id"], (
            "同输入应产出相同 strategy_id"
        )


class TestUserIdPropagated:
    """test_user_id_propagated: user_id 传递到 load_profile 和 collect_feedback"""

    def test_user_id_in_feedback_event(self, fake_llm_client, tmp_path):
        log = JsonlFeedbackLog(tmp_path / "feedback")
        orch = _make_orchestrator(fake_llm_client, feedback_log=log)

        fake_llm_client.set_response(_intent_json())
        orch.chat("便宜点充电", user_id="eve")

        events = log.read_all()
        assert events[0]["user_id"] == "eve", (
            f"user_id 应为 'eve'，实际: {events[0].get('user_id')}"
        )

    def test_user_id_in_profile_load(self, fake_llm_client, tmp_db_path, monkeypatch):
        store = SqliteProfileStore(tmp_db_path)
        orch = _make_orchestrator(fake_llm_client, profile_store=store)

        from ev_charging.recsys.profile_manager import UserProfileManager

        captured = {}
        original = UserProfileManager.get_or_create

        def spy_get_or_create(self, user_id):
            captured["user_id"] = user_id
            return original(self, user_id)

        monkeypatch.setattr(UserProfileManager, "get_or_create", spy_get_or_create)

        fake_llm_client.set_response(_intent_json())
        orch.chat("便宜点充电", user_id="frank")

        assert captured.get("user_id") == "frank"


class TestProfileWeightsInjected:
    """test_profile_weights_injected: chat 中 optimizer 使用了画像派生权重"""

    def test_fuse_weights_called(self, fake_llm_client, tmp_db_path, monkeypatch):
        store = SqliteProfileStore(tmp_db_path)
        orch = _make_orchestrator(fake_llm_client, profile_store=store)

        # Spy on fuse_weights — patch where it's imported (orchestrator module)
        import ev_charging.recsys.agents.orchestrator as orch_mod

        original_fuse = orch_mod.fuse_weights
        fuse_calls = []

        def spy_fuse(profile_weights, explicit_weights=None):
            fuse_calls.append({
                "profile_weights": profile_weights,
                "explicit_weights": explicit_weights,
            })
            return original_fuse(profile_weights, explicit_weights)

        monkeypatch.setattr(orch_mod, "fuse_weights", spy_fuse)

        fake_llm_client.set_response(_intent_json())
        orch.chat("便宜点充电", user_id="grace")

        assert len(fuse_calls) >= 1, "fuse_weights 未被调用"

    def test_optimizer_params_contain_weights(
        self, fake_llm_client, tmp_db_path, monkeypatch
    ):
        """真闭环：carbon_sensitivity=0.9 画像 → rank_stations 收到 carbon_weight > 0.5。

        改写前（假闭环）：空 store + 条件断言，即使 rank_stations 未调用也通过。
        改写后（真闭环）：seed 高碳画像 → 无条件断言 carbon_weight > 0.5（值来自画像）。
        """
        from ev_charging.recsys.profile import BaseProfile

        store = SqliteProfileStore(tmp_db_path)
        # 写入 carbon_sensitivity=0.9 的画像，确保权重来自画像而非默认值
        profile = BaseProfile(
            user_id="hank",
            dynamic_features={
                "carbon_sensitivity": 0.9,
                "cost_sensitivity": 0.05,
                "time_sensitivity": 0.05,
            },
        )
        store.save("hank", profile.to_dict())

        orch = _make_orchestrator(fake_llm_client, profile_store=store)

        captured: dict = {}

        def spy_dispatch(tool_name, params):
            if tool_name == "rank_stations":
                captured["params"] = dict(params)
            return {"recommendations": []}

        monkeypatch.setattr(orch._tools, "dispatch", spy_dispatch)

        fake_llm_client.set_response(_intent_json())
        orch.chat(
            "便宜点充电",
            location=(31.23, 121.47),
            user_id="hank",
        )

        assert "params" in captured, "location 已提供，rank_stations 必须被调用"
        params = captured["params"]
        assert "carbon_weight" in params, "optimizer_params 缺少 carbon_weight"
        assert params["carbon_weight"] > 0.5, (
            f"carbon_sensitivity=0.9 画像 → carbon_weight 应 > 0.5，"
            f"实际: {params.get('carbon_weight', 'missing')}"
        )

    def test_rl_weights_fill_missing_dimensions(self, fake_llm_client, monkeypatch, tmp_path):
        cache = StrategyCache(tmp_path / "strategy_cache.jsonl")
        orch = Orchestrator(fake_llm_client, strategy_cache=cache)

        fake_llm_client.set_response(_intent_json())
        monkeypatch.setattr(
            orch._rl_strategy,
            "recommend_weights",
            lambda context, profile=None: {
                "carbon": 0.1,
                "cost": 0.2,
                "distance": 0.3,
                "availability": 0.15,
                "time": 0.15,
                "satisfaction": 0.1,
            },
        )

        captured = {}

        def spy_dispatch(tool_name, params):
            if tool_name == "rank_stations":
                captured["params"] = dict(params)
            return {"recommendations": []}

        monkeypatch.setattr(orch._tools, "dispatch", spy_dispatch)
        result = orch.chat("便宜点充电", location=(31.23, 121.47), user_id="iris")

        params = captured["params"]
        assert params["distance_weight"] == 0.3
        assert params["availability_weight"] == 0.15
        assert params["satisfaction_weight"] == 0.1
        assert "source" in result.policy_status
        assert "local_path" in result.policy_status


class TestOfflineFallback:
    def test_chat_falls_back_to_cached_result(self, fake_llm_client, tmp_path, monkeypatch):
        cache = StrategyCache(tmp_path / "strategy_cache.jsonl")
        orch = Orchestrator(fake_llm_client, strategy_cache=cache)

        cached_intent = ChargingIntent(raw_text="缓存推荐", confidence=0.9)
        cached_result = ChatResult(
            narrative="使用本地缓存策略推荐",
            intent=cached_intent,
            recommendations=[{"station_id": "S1", "hour": 2}],
            tool_calls=[],
            proactive=[],
            latency_ms=3.0,
            grounded=True,
        )
        cache.append({
            "user_key": None,
            "location": {"latitude": 31.23, "longitude": 121.47},
            "response": cached_result.to_dict(),
        })

        def boom(*args, **kwargs):
            raise RuntimeError("llm unavailable")

        monkeypatch.setattr(orch._intent_parser, "parse", boom)
        append_calls = []
        monkeypatch.setattr(
            orch,
            "_append_strategy_cache",
            lambda user_hash, location, result: append_calls.append((user_hash, location, result)),
        )

        result = orch.chat("便宜点充电", location=(31.23, 121.47))

        assert result.narrative == "使用本地缓存策略推荐"
        assert result.recommendations == [{"station_id": "S1", "hour": 2}]
        assert isinstance(result.intent, ChargingIntent)
        assert append_calls == [], "缓存回放不应再次写回缓存"


class TestBackwardCompat:
    """test_chat_without_profile_backward_compat: 无 profile_store 时 chat 仍正常工作"""

    def test_chat_without_profile_store(self, fake_llm_client):
        orch = _make_orchestrator(fake_llm_client)
        fake_llm_client.set_response(_intent_json())
        result = orch.chat("便宜点充电")
        assert result.narrative is not None
        assert isinstance(result.narrative, str)

    def test_chat_without_feedback_log(self, fake_llm_client):
        orch = _make_orchestrator(fake_llm_client)
        fake_llm_client.set_response(_intent_json())
        result = orch.chat("便宜点充电", user_id="test_user")
        assert result.narrative is not None

    def test_chat_default_user_id(self, fake_llm_client):
        orch = _make_orchestrator(fake_llm_client)
        fake_llm_client.set_response(_intent_json())
        result = orch.chat("便宜点充电")  # no user_id
        assert result.narrative is not None
