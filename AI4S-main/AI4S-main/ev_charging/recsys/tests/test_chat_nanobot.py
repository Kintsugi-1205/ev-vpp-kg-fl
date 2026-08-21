"""P0-1 回归测试：nanobot 成功路径必须把 tools_used 带回客户端。

历史 bug：ChatResponse 未声明 tools_used 字段，chat.py 在 nanobot 分支
构造 ChatResponse(tools_used=...) 时被 Pydantic v2 静默丢弃，客户端永远
拿不到工具调用信息（契约/可观测缺口）。本测试锁定该字段必须存在并透传。
"""

from __future__ import annotations

import asyncio
from unittest.mock import Mock

from ev_charging.recsys.api import chat as chat_mod
from ev_charging.recsys.api.chat import ChatRequest, chat


class _FakeResult:
    """模拟 nanobot AgentLoop.run() 的返回对象。"""

    def __init__(self) -> None:
        self.content = "已为你推荐碳强度最低的充电站。"
        self.tools_used = ["recommend_charging", "get_carbon_forecast"]


class _FakeNanobot:
    def run(self, message: str, session_key: str | None = None):  # noqa: D401
        return _FakeResult()


def _make_mock_request():
    """创建 FastAPI Request mock 对象。"""
    mock_req = Mock()
    mock_req.app.state.nanobot_instance = None
    return mock_req


def test_nanobot_branch_carries_tools_used(monkeypatch):
    """nanobot 成功时，响应应保留 tools_used 且 engine=='nanobot'。"""
    monkeypatch.setattr(chat_mod, "_get_nanobot", lambda req: _FakeNanobot())
    monkeypatch.setattr(
        chat_mod,
        "_current_policy_status",
        lambda: {
            "source": "bundled",
            "local_path": "/tmp/policy.json",
            "cloud_path": None,
            "synced_at": "2026-07-08T00:00:00+00:00",
        },
    )

    req = ChatRequest(message="推荐便宜的充电站", session_id="p0_1")
    mock_request = _make_mock_request()
    resp = asyncio.run(chat(req, mock_request))

    assert resp.engine == "nanobot"
    assert resp.response == "已为你推荐碳强度最低的充电站。"
    assert resp.tools_used == ["recommend_charging", "get_carbon_forecast"]
    assert resp.policy_status["source"] == "bundled"
    assert resp.policy_status["local_path"] == "/tmp/policy.json"


def test_fallback_branch_carries_policy_status(monkeypatch):
    monkeypatch.setattr(chat_mod, "_get_nanobot", lambda req: None)

    monkeypatch.setattr(
        chat_mod,
        "_fallback_chat",
        lambda message, session_id, location=None, user_id=None: {
            "response": "使用 fallback 推荐",
            "recommendations": [],
            "intent": None,
            "context": {},
            "latency_ms": 12.0,
            "grounded": True,
            "policy_status": {
                "source": "bundled",
                "local_path": "/tmp/policy.json",
                "cloud_path": None,
                "synced_at": "2026-07-08T00:00:00+00:00",
            },
        },
    )

    req = ChatRequest(message="推荐便宜的充电站", session_id="p0_fallback")
    mock_request = _make_mock_request()
    resp = asyncio.run(chat(req, mock_request))

    assert resp.engine == "fallback"
    assert resp.policy_status["source"] == "bundled"
    assert resp.policy_status["local_path"] == "/tmp/policy.json"


class _ResultNoTools:
    """模拟 nanobot result 缺少 tools_used 属性的情形（不同 provider/版本）。"""

    def __init__(self) -> None:
        self.content = "已为你规划充电。"


class _NanobotNoTools:
    def run(self, message: str, session_key: str | None = None):
        return _ResultNoTools()


def test_nanobot_missing_tools_used_does_not_fall_back(monkeypatch):
    """nanobot result 缺 tools_used 时，应防御性取空列表并保持 nanobot 路径，

    而非抛 AttributeError 整体降级到 fallback（浪费延迟、体验不一致）。
    """
    monkeypatch.setattr(chat_mod, "_get_nanobot", lambda req: _NanobotNoTools())
    monkeypatch.setattr(
        chat_mod,
        "_current_policy_status",
        lambda: {
            "source": "local",
            "local_path": "/tmp/policy.json",
            "cloud_path": None,
            "synced_at": None,
        },
    )

    req = ChatRequest(message="规划今晚充电", session_id="p0_1b")
    mock_request = _make_mock_request()
    resp = asyncio.run(chat(req, mock_request))

    assert resp.engine == "nanobot"  # 未降级
    assert resp.response == "已为你规划充电。"
    assert resp.tools_used == []
    assert resp.policy_status["source"] == "local"
