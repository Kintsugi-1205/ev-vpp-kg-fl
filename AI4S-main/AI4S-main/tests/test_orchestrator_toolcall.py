"""Orchestrator + IntentParser + Narrator 的 LLM tool-call 回归测试。

不走真实 sglang：注入 MockLLMClient 按关键词返回预设 LLMResponse，
验证上层 Agent 栈是否：
1. 选对 LLM 路径（intent 解析、叙述生成、主动建议）；
2. LLM 异常时回退到本地 fallback（不崩）；
3. orchestrator.chat 的 tool_calls 序列符合预期（intent_parser 必跑、
   有 location 才调 rank_stations）。

覆盖用户列出的「LLM/Agent 决策层」量化验证空白。
"""
from __future__ import annotations

import json
import re
from typing import Any

import pytest

from ev_charging.recsys.serving.llm_client import LLMResponse


# ---------------------------------------------------------------------------
# MockLLMClient — 按 (system_prompt, user_message) 关键词路由预设响应
# ---------------------------------------------------------------------------


class MockLLMClient:
    """Mock 的 LLMClient，匹配关键词返回预设响应。

    routes: list[(pattern_regex, response_factory)]
        - pattern_regex: 同时匹配 system_prompt + "\\n" + user_message
        - response_factory: () -> LLMResponse（每次匹配新建，避免可变状态串扰）
    第一个匹配的 route 胜出；未匹配抛 RuntimeError（模拟 LLM 故障）。

    calls: list[dict] 记录每次 chat() 调用的 (user_message, system_prompt, tools)，
    供测试断言「LLM 被调用了 X 次」「第 N 次调用的 system_prompt 含 Y」。
    """

    def __init__(
        self,
        routes: list[tuple[str, Any]] | None = None,
        default_response: LLMResponse | None = None,
    ):
        self._routes = routes or []
        self._default = default_response
        self.calls: list[dict] = []

    def chat(
        self,
        user_message: str,
        system_prompt: str = "",
        messages=None,
        tools=None,
        temperature=None,
        max_tokens=None,
        disable_thinking: bool = True,
    ) -> LLMResponse:
        self.calls.append({
            "user": user_message,
            "system": system_prompt,
            "tools": tools,
        })
        combined = f"{system_prompt}\n{user_message}"
        for pattern, factory in self._routes:
            if re.search(pattern, combined, re.DOTALL):
                return factory() if callable(factory) else factory
        if self._default is not None:
            return self._default
        raise RuntimeError("MockLLMClient: no matching route and no default")

    def health_check(self) -> bool:
        return True


def _content(json_obj: dict, model: str = "mock-qwen") -> LLMResponse:
    """便捷构造：把 dict 当作 LLM 输出的 JSON 文本返回。"""
    return LLMResponse(content=json.dumps(json_obj, ensure_ascii=False), model=model)


# ---------------------------------------------------------------------------
# IntentParser：LLM 路径解析正确性
# ---------------------------------------------------------------------------


def test_intent_parser_llm_extracts_green_preference():
    """LLM 返回 green_pref_weight=0.9 → IntentParser 正确提取。"""
    from ev_charging.recsys.agents.intent_parser import IntentParser

    mock = MockLLMClient(
        routes=[(r"绿电|低碳|carbon", lambda: _content({
            "green_pref": "high",
            "green_pref_weight": 0.9,
            "charger_type": None,
            "confidence": 0.95,
        }))]
    )
    parser = IntentParser(llm_client=mock)
    intent = parser.parse("帮我找绿电占比高的充电站")

    assert intent.green_pref == "high"
    assert intent.green_pref_weight == 0.9
    assert intent.confidence == 0.95
    assert len(mock.calls) == 1
    assert "绿电" in mock.calls[0]["user"]


def test_intent_parser_llm_extracts_budget_and_charge_target():
    """LLM 返回 budget_max_cny=50, charge_to=80 → IntentParser 正确提取。"""
    from ev_charging.recsys.agents.intent_parser import IntentParser

    mock = MockLLMClient(
        routes=[(r"预算|50|充满|budget", lambda: _content({
            "budget": "cheap",
            "budget_max_cny": 50,
            "charge_to": 80,
            "charge_to_unit": "percent",
            "confidence": 0.9,
        }))]
    )
    parser = IntentParser(llm_client=mock)
    intent = parser.parse("50 块钱预算充到 80%")

    assert intent.budget_max_cny == 50
    assert intent.charge_to == 80
    assert intent.charge_to_unit == "percent"


def test_intent_parser_llm_invalid_json_falls_back():
    """LLM 返回非 JSON 文本 → 走 fallback_parse，不崩。"""
    from ev_charging.recsys.agents.intent_parser import IntentParser

    mock = MockLLMClient(
        default_response=LLMResponse(content="对不起，我无法理解这个请求。", model="mock")
    )
    parser = IntentParser(llm_client=mock)
    intent = parser.parse("充满")  # fallback 应能从"充满"提取 charge_to=100

    assert intent.charge_to == 100.0  # fallback 规则命中
    assert intent.raw_text == "充满"


def test_intent_parser_llm_normalize_clamps_weights():
    """LLM 返回 green_pref_weight=5.0（越界）→ normalize 夹到 [0,1]。"""
    from ev_charging.recsys.agents.intent_parser import IntentParser

    mock = MockLLMClient(
        default_response=LLMResponse(
            content=json.dumps({"green_pref_weight": 5.0, "preferred_hour": 30}),
            model="mock",
        )
    )
    parser = IntentParser(llm_client=mock)
    intent = parser.parse("随便")

    assert intent.green_pref_weight == 1.0  # clamped to [0,1]
    assert intent.preferred_hour == 23      # clamped to [0,23]


def test_intent_parser_llm_runtime_error_falls_back():
    """LLM 抛 RuntimeError（sglang 不可用）→ 走 fallback，不向上传播。"""
    from ev_charging.recsys.agents.intent_parser import IntentParser

    mock = MockLLMClient()  # 无 routes、无 default → 抛 RuntimeError
    parser = IntentParser(llm_client=mock)
    intent = parser.parse("找个快充站")  # fallback 应能识别"快充"

    assert intent.charger_type == "fast"
    assert intent.speed_pref == "快充"


# ---------------------------------------------------------------------------
# Narrator：LLM 生成叙述正确性
# ---------------------------------------------------------------------------


def test_narrator_uses_llm_response_as_narrative():
    """Narrator.narrate 用 MockLLMClient 返回的文本作为叙述。"""
    from ev_charging.recsys.agents.narrator import Narrator

    mock = MockLLMClient(
        default_response=LLMResponse(
            content="推荐您去 A 站，谷电时段最划算，预计节省 30%。", model="mock"
        )
    )
    narrator = Narrator(llm_client=mock)
    # Narrator.narrate(recommendation: dict, user_intent=None)
    narrative = narrator.narrate(
        recommendation={"station_name": "A 站", "cost_cny": 30, "carbon_kg": 5},
        user_intent="哪里充电便宜",
    )
    assert "推荐" in narrative
    assert "A 站" in narrative


def test_narrator_falls_back_when_llm_fails():
    """Narrator LLM 异常 → 走本地模板，仍返回非空叙述。"""
    from ev_charging.recsys.agents.narrator import Narrator

    mock = MockLLMClient()  # 无 default → RuntimeError
    narrator = Narrator(llm_client=mock)
    # Narrator.narrate(recommendation: dict, user_intent=None)
    narrative = narrator.narrate(
        recommendation={"station_name": "X 站", "cost_cny": 25, "carbon_kg": 4, "hour": 12, "grade": "B"},
        user_intent="便宜",
    )
    # 即使 LLM 失败，narrator 应回退到结构化模板而非 None/异常
    assert isinstance(narrative, str)
    assert len(narrative) > 0


# ---------------------------------------------------------------------------
# Orchestrator.chat：端到端 tool_calls 序列
# ---------------------------------------------------------------------------


@pytest.fixture
def orchestrator_with_mock_llm(monkeypatch):
    """构造 Orchestrator + Mock LLM，避免真实 sglang / 真实 station API。

    Mock 路由：
    - IntentParser 调用（system_prompt 含 INTENT 解析提示词）→ 返回合法 intent JSON
    - Narrator 调用（system_prompt 含叙述提示词）→ 返回简单叙述
    - 其他一律 RuntimeError（让 fallback 兜底）
    """
    # 避免真实 sglang 配置干扰（recsys.yaml 里默认 base_url）
    monkeypatch.setenv("SGLANG_BASE_URL", "http://mock.invalid")

    from ev_charging.recsys.agents.orchestrator import Orchestrator
    from ev_charging.recsys.agents.intent_parser import IntentParser
    from ev_charging.recsys.agents.narrator import Narrator

    mock_intent = _content({
        "green_pref": "medium",
        "green_pref_weight": 0.6,
        "budget": "balanced",
        "charger_type": None,
        "preferred_hour": None,
        "confidence": 0.85,
    })
    mock_narrative = LLMResponse(content="已为您找到候选站（mock）。", model="mock")

    routes = [
        (r"intent|解析|意图|JSON", lambda: mock_intent),
        (r"narrat|叙述|回答|story", lambda: mock_narrative),
    ]
    client = MockLLMClient(routes=routes)

    orch = Orchestrator(llm_client=client)
    return orch, client


def test_orchestrator_chat_records_intent_parser_tool_call(orchestrator_with_mock_llm):
    """orchestrator.chat 必在 tool_calls 中记录 intent_parser 调用结果。"""
    orch, mock = orchestrator_with_mock_llm
    result = orch.chat("找个充电站", user_id="default")

    tool_names = [tc["tool"] for tc in result.tool_calls]
    assert "intent_parser" in tool_names
    intent_record = next(tc for tc in result.tool_calls if tc["tool"] == "intent_parser")
    assert "green_pref_weight" in intent_record["result"]
    assert intent_record["result"]["green_pref_weight"] == 0.6


def test_orchestrator_chat_skips_rank_stations_without_location(orchestrator_with_mock_llm):
    """无 location → 不调 rank_stations（避免外部 station API）。"""
    orch, _ = orchestrator_with_mock_llm
    result = orch.chat("帮我找便宜的充电站", user_id="default")  # 无 location

    tool_names = [tc["tool"] for tc in result.tool_calls]
    assert "rank_stations" not in tool_names
    assert "intent_parser" in tool_names


def test_orchestrator_chat_records_rank_stations_with_location(orchestrator_with_mock_llm):
    """有 location → 调 rank_stations（若 tool registry 真实注册则走真实路径，
    否则降级记录失败但不崩）。本测试断言：tool_calls 含 rank_stations 字段。
    """
    orch, _ = orchestrator_with_mock_llm
    # 上海浦东机场坐标
    result = orch.chat("浦东机场附近充电", location=(31.144, 121.808), user_id="default")

    tool_names = [tc["tool"] for tc in result.tool_calls]
    # 有 location 时应当 dispatch rank_stations（intent_parser 必跑，不能作为 rank_stations 的判据）
    assert "rank_stations" in tool_names, f"expected rank_stations in tool_calls, got: {tool_names}"


def test_orchestrator_chat_does_not_crash_on_llm_failure(orchestrator_with_mock_llm):
    """LLM 全部失败 → orchestrator 走 fallback，仍返回 ChatResult（不抛异常）。"""
    orch, mock = orchestrator_with_mock_llm
    # 清空 routes 让所有 LLM 调用抛 RuntimeError
    mock._routes = []
    mock._default = None

    result = orch.chat("随便", user_id="default")
    # 关键：返回了 ChatResult 而不是抛异常
    assert result is not None
    assert isinstance(result.tool_calls, list)
    # intent_parser 仍出现在 tool_calls（fallback 解析结果）
    assert any(tc["tool"] == "intent_parser" for tc in result.tool_calls)


# ---------------------------------------------------------------------------
# Narrator.validate：grounding check（无需 LLM）
# ---------------------------------------------------------------------------


def test_narrator_validate_detects_ungrounded_claim():
    """Narrator.validate 检测叙述里出现 source_data 没有的数字（幻觉）。"""
    from ev_charging.recsys.agents.narrator import Narrator

    narrator = Narrator(MockLLMClient())
    source_data = {"recommendations": [{"station_id": "A", "cost_cny": 30, "carbon_kg": 5}]}
    # 叙述里出现了 source_data 没有的金额 999 → 数字 grounding 失败
    result = narrator.validate("推荐 A 站，费用约 ¥999。", source_data)
    assert result.is_grounded is False
    assert 999 in result.ungrounded


def test_narrator_validate_accepts_grounded_claim():
    """Narrator.validate 接受叙述仅含 source_data 内的数字。"""
    from ev_charging.recsys.agents.narrator import Narrator

    narrator = Narrator(MockLLMClient())
    source_data = {"recommendations": [
        {"station_id": "A", "cost_cny": 30, "carbon_kg": 5},
        {"station_id": "B", "cost_cny": 25, "carbon_kg": 6},
    ]}
    # 30 / 5 都在 source_data 中
    grounded = narrator.validate("推荐 A 站，费用 ¥30，碳排 5 kg。", source_data).is_grounded
    assert grounded is True
