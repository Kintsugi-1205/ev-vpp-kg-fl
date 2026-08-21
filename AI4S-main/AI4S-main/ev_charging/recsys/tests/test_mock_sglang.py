"""mock sglang 服务器的 OpenAI 兼容契约测试 + LLMClient 端到端。

覆盖计划验收点：
- `/health`、`/v1/models`、`/v1/chat/completions` 协议契约；
- tools 请求 → tool_calls 直通；tool 结果 → 中文总结；
- `LLMClient` 指向 mock（真实 HTTP，uvicorn 线程服务器）跑通端到端。
"""
from __future__ import annotations

import socket
import threading
import time

import pytest
from fastapi.testclient import TestClient

from ev_charging.recsys.serving.llm_client import LLMClient
from scripts.mock_sglang_server import MOCK_MODEL_ID, create_app


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


# ── 协议契约（TestClient 直挂）──


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_models(client):
    data = client.get("/v1/models").json()
    assert data["object"] == "list"
    assert data["data"][0]["id"] == MOCK_MODEL_ID


def test_chat_rule_reply(client):
    resp = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "哪里充电比较划算？"}]},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["object"] == "chat.completion"
    choice = data["choices"][0]
    assert choice["finish_reason"] == "stop"
    assert "充电" in choice["message"]["content"]
    assert data["usage"]["total_tokens"] > 0


def test_chat_deterministic_id(client):
    body = {"messages": [{"role": "user", "content": "碳强度多少"}]}
    id1 = client.post("/v1/chat/completions", json=body).json()["id"]
    id2 = client.post("/v1/chat/completions", json=body).json()["id"]
    assert id1 == id2 and id1.startswith("chatcmpl-mock-")


def test_chat_smalltalk_fallback_without_llm(client, monkeypatch):
    """未配置外部 LLM 时，未命中规则的闲聊退回固定兜底文案。"""
    from scripts import mock_sglang_server as mss

    monkeypatch.setattr(mss, "_LLM_BASE_URL", "")  # 确保不发真实请求
    resp = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "今天天气怎么样啊"}]},
    )
    assert resp.json()["choices"][0]["message"]["content"] == mss._DEFAULT_REPLY


def test_chat_smalltalk_passthrough_to_llm(client, monkeypatch):
    """配置外部 LLM 后，闲聊透传并返回大模型内容；充电类仍走本地引擎。"""
    from scripts import mock_sglang_server as mss

    monkeypatch.setattr(
        mss, "_llm_passthrough", lambda messages: "今天上海晴，适合出行～"
    )
    resp = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "今天天气怎么样啊"}]},
    )
    assert resp.json()["choices"][0]["message"]["content"] == "今天上海晴，适合出行～"
    # 充电类请求不受透传影响，仍由本地推荐引擎生成卡片
    resp2 = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "哪里充电比较划算？"}]},
    )
    assert "ev-stations" in resp2.json()["choices"][0]["message"]["content"]


def test_llm_polish_rewrites_prose_and_keeps_cards(monkeypatch):
    """配置 LLM 后充电类文案由 LLM 改写，ev-stations 卡片块原样保留。"""
    from scripts import mock_sglang_server as mss

    monkeypatch.setattr(mss, "_llm_chat", lambda messages, temperature=0.7: "润色后的回复")
    reply = mss._rule_reply("从浦东机场到虹桥机场，电量15%，哪里充电便宜")
    assert reply.startswith("润色后的回复")
    assert "```ev-stations" in reply  # 卡片协议块不参与润色，原样拼回
    # 选站确认同样走润色
    assert mss._rule_reply("我选择：静安寺充电站") == "润色后的回复"


def test_llm_polish_falls_back_on_failure_or_fence(monkeypatch):
    """LLM 未配置/失败（None）或输出混入代码围栏 → 退回引擎模板底稿。"""
    from scripts import mock_sglang_server as mss

    monkeypatch.setattr(mss, "_llm_chat", lambda messages, temperature=0.7: None)
    reply = mss._rule_reply("哪里充电比较划算？")
    assert "充电站推荐" in reply and "```ev-stations" in reply

    monkeypatch.setattr(
        mss, "_llm_chat", lambda messages, temperature=0.7: "```ev-stations\n[]\n```伪造卡片"
    )
    reply2 = mss._rule_reply("哪里充电比较划算？")
    assert reply2 == reply  # 围栏输出不可靠 → 底稿原样返回


def test_chosen_station_reply_with_trip_context_green_guidance(monkeypatch):
    """「我选择」携带行程上下文：解包 _trip_decision 8 元组不报错，
    峰电时段等待建议附带碳积分提升引导（省钱 + 积分双引导）。"""
    from scripts import mock_sglang_server as mss

    monkeypatch.setattr(mss, "_now_hour", lambda: 14)  # 峰电时段
    history = [
        {"role": "user", "content": "从人民广场到静安寺，电量80%，哪里充电"},
        {"role": "assistant", "content": "已推荐充电站"},
        {"role": "user", "content": "我选择：静安寺充电站"},
    ]
    reply = mss._chosen_station_reply("我选择：静安寺充电站", history)
    assert "静安寺充电站" in reply
    # 峰电 vs 谷电积分差异显著 → 等待建议附带积分提升引导
    assert "更省、碳积分由约 +" in reply
    # 确定性
    assert reply == mss._chosen_station_reply("我选择：静安寺充电站", history)


def test_chat_tool_call_passthrough(client):
    tools = [
        {
            "type": "function",
            "function": {
                "name": "ev_charging_recommend",
                "description": "推荐充电站，规划充电时段",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
    resp = client.post(
        "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": "帮我推荐充电站"}],
            "tools": tools,
        },
    )
    choice = resp.json()["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    calls = choice["message"]["tool_calls"]
    assert calls[0]["function"]["name"] == "ev_charging_recommend"


def test_chat_tool_result_summarized(client):
    resp = client.post(
        "/v1/chat/completions",
        json={
            "messages": [
                {"role": "user", "content": "帮我推荐充电站"},
                {
                    "role": "tool",
                    "tool_call_id": "call_x",
                    "content": '{"stations": [], "route": {}}',
                },
            ],
            "tools": [
                {
                    "type": "function",
                    "function": {"name": "ev_charging_recommend", "description": "推荐充电站"},
                }
            ],
        },
    )
    choice = resp.json()["choices"][0]
    assert choice["finish_reason"] == "stop"
    assert "总结" in choice["message"]["content"]


def test_chat_accepts_chat_template_kwargs(client):
    """sglang 特有的 chat_template_kwargs 顶层字段不应导致 422。"""
    resp = client.post(
        "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": "你好"}],
            "chat_template_kwargs": {"enable_thinking": False},
        },
    )
    assert resp.status_code == 200


# ── LLMClient 端到端（真实 HTTP）──


@pytest.fixture(scope="module")
def live_base_url():
    """uvicorn 线程服务器承载 mock app（随机空闲端口）。"""
    uvicorn = pytest.importorskip("uvicorn")

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    config = uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started:
        if time.time() > deadline:
            pytest.fail("mock sglang uvicorn 服务器 10s 内未启动")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


def test_llm_client_end_to_end(live_base_url):
    llm = LLMClient(base_url=live_base_url, model=MOCK_MODEL_ID, timeout=10.0)
    assert llm.health_check() is True

    resp = llm.chat("从浦东机场到虹桥机场，电量40%，哪里充电")
    assert resp.content and not resp.has_tool_calls

    tools = [
        {
            "type": "function",
            "function": {
                "name": "ev_charging_recommend",
                "description": "推荐充电站，规划充电时段",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
    resp2 = llm.chat("帮我推荐充电站", tools=tools)
    assert resp2.has_tool_calls
    assert resp2.tool_calls[0].name == "ev_charging_recommend"
