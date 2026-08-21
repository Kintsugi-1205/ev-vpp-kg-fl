"""P3-5: ProactiveEngine 接入 chat 主链 + user_id 透传。

DoD:
- 异常 CI → chat result.proactive 非空
- user_id 透传至 get_proactive_suggestions
- CI provider 异常时 chat 不崩溃，proactive 为空
"""

from __future__ import annotations

import json

import pytest

from ev_charging.recsys.agents.orchestrator import Orchestrator
from ev_charging.recsys.agents.proactive import ProactiveSuggestion


def _intent_json() -> str:
    return json.dumps({
        "charge_to": 80,
        "charge_to_unit": "percent",
        "deadline": None,
        "deadline_hour": None,
        "budget": "便宜",
        "budget_max_cny": None,
        "green_pref": None,
        "preferred_hour": 2,
        "action": "charge",
    })


def _fake_suggestion() -> ProactiveSuggestion:
    return ProactiveSuggestion(
        title="高碳强度预警",
        message="预计明日碳强度偏高，建议调整充电时段",
        trigger="ci_anomaly",
    )


@pytest.mark.unit
def test_chat_passes_user_id_to_proactive(fake_llm_client, monkeypatch):
    """chat() 应把 user_id 透传给 get_proactive_suggestions。"""
    from ev_charging.recsys.agents import orchestrator as orch_mod
    from ev_charging.recsys.ci_forecast import CIReading

    class _HighCIProvider:
        def get_ci(self, hour, region="shanghai_public"):
            return CIReading(hour=hour, region=region, period="peak", ci_g_kwh=800.0, green_ratio=0.0)

    monkeypatch.setattr(orch_mod, "get_provider", lambda: _HighCIProvider())

    orch = Orchestrator(llm_client=fake_llm_client)
    captured: dict = {}

    def _spy(forecast_ci, user_id="default"):
        captured["user_id"] = user_id
        captured["forecast_len"] = len(forecast_ci)
        return [_fake_suggestion()]

    monkeypatch.setattr(orch, "get_proactive_suggestions", _spy)

    fake_llm_client.set_response(_intent_json())
    result = orch.chat("需要充电", user_id="alice_p35")

    assert captured.get("user_id") == "alice_p35", f"user_id 未透传，实际: {captured}"
    assert captured.get("forecast_len") == 24, f"forecast_ci 应有 24 小时，实际: {captured}"
    assert len(result.proactive) == 1, "chat 结果应包含 proactive 建议"


@pytest.mark.unit
def test_chat_proactive_populated_when_proactive_returns_nonempty(fake_llm_client, monkeypatch):
    """get_proactive_suggestions 返回非空列表 → result.proactive 非空。"""
    from ev_charging.recsys.agents import orchestrator as orch_mod
    from ev_charging.recsys.ci_forecast import CIReading

    class _NormalCIProvider:
        def get_ci(self, hour, region="shanghai_public"):
            return CIReading(hour=hour, region=region, period="flat", ci_g_kwh=350.0, green_ratio=0.1)

    monkeypatch.setattr(orch_mod, "get_provider", lambda: _NormalCIProvider())
    monkeypatch.setattr(
        orch_mod.Orchestrator,
        "get_proactive_suggestions",
        lambda self, forecast_ci, user_id="default": [_fake_suggestion()],
    )

    orch = Orchestrator(llm_client=fake_llm_client)
    fake_llm_client.set_response(_intent_json())
    result = orch.chat("需要充电", user_id="bob")

    assert len(result.proactive) > 0


@pytest.mark.unit
def test_chat_proactive_empty_when_ci_provider_fails(fake_llm_client, monkeypatch):
    """CI provider 异常时，chat 不崩溃，proactive 为空列表。"""
    from ev_charging.recsys.agents import orchestrator as orch_mod

    monkeypatch.setattr(orch_mod, "get_provider", lambda: (_ for _ in ()).throw(RuntimeError("CI unavailable")))

    orch = Orchestrator(llm_client=fake_llm_client)
    fake_llm_client.set_response(_intent_json())
    result = orch.chat("需要充电")

    assert result.proactive == [], "CI provider 失败时 proactive 应为空"
