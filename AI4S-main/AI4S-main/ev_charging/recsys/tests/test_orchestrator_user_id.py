"""P0-2 回归测试：get_proactive_suggestions 必须把 user_id 透传给异常检测。

历史 bug：orchestrator.get_proactive_suggestions(forecast_ci, user_id=...) 接收
user_id 却调用 check_anomalies(forecast_ci) 时丢弃，主动洞察无法个性化。
本测试锁定 user_id 经画像投影参与 check_anomalies 调用。
"""

from __future__ import annotations

from ev_charging.recsys.agents.orchestrator import Orchestrator


def test_get_proactive_suggestions_passes_user_id(monkeypatch):
    orch = Orchestrator()
    captured: dict = {}

    def spy(forecast_ci, user_profile=None, **kwargs):
        captured["user_profile"] = user_profile
        return []

    monkeypatch.setattr(orch._proactive, "check_anomalies", spy)

    orch.get_proactive_suggestions([500.0, 510.0, 520.0], user_id="alice")

    assert captured.get("user_profile") is not None, "user_id 未透传：user_profile 仍为 None"
    assert captured["user_profile"].user_id == "alice"
