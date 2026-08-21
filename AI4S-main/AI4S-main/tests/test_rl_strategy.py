"""T4-3 RL 策略适配器测试（Phase 23D）。

policy 在且自信→用 RL 权重；缺/低置信→回退确定性（与 ProfileBasedStrategyAdjuster 一致）；
权重始终归一。
"""
from __future__ import annotations

import json

import pytest

from ev_charging.recsys.profile import BaseProfile
from ev_charging.recsys.rl.rl_strategy import RLStrategy
from ev_charging.recsys.strategy_adjuster import ProfileBasedStrategyAdjuster


class _StubPolicy:
    def __init__(self, weights, confidence):
        self._w = weights
        self._c = confidence

    def predict(self, state):
        return {"weights": dict(self._w), "confidence": self._c}


def _profile(carbon=0.9, cost=0.05, time=0.05):
    return BaseProfile(
        user_id="u1",
        dynamic_features={
            "carbon_sensitivity": carbon,
            "cost_sensitivity": cost,
            "time_sensitivity": time,
        },
    )


def _sum_all_dims(w):
    return sum(w[k] for k in ("carbon", "cost", "distance", "availability", "time", "satisfaction"))


class TestFallback:
    def test_no_policy_no_profile_uniform(self):
        strat = RLStrategy(policy=None)
        w = strat.recommend_weights(context={})
        assert abs(_sum_all_dims(w) - 1.0) < 1e-6
        assert abs(w["carbon"] - 1 / 6) < 1e-6
        assert abs(w["distance"] - 1 / 6) < 1e-6

    def test_no_policy_with_profile_matches_adjuster(self):
        profile = _profile()
        strat = RLStrategy(policy=None)
        w = strat.recommend_weights(context={}, profile=profile)
        expected = ProfileBasedStrategyAdjuster().adjust_optimizer_params(profile)
        assert abs(_sum_all_dims(w) - 1.0) < 1e-6
        assert w["carbon"] > w["cost"]
        assert w["carbon"] > w["distance"]
        assert w["availability"] == pytest.approx(w["distance"])
        assert w["satisfaction"] == pytest.approx(w["distance"])
        assert w["time"] == pytest.approx(expected["time_weight"] / (expected["carbon_weight"] + expected["cost_weight"] + expected["time_weight"] + 0.5))


class TestPolicyUsed:
    def test_confident_policy_used(self):
        policy = _StubPolicy(
            {
                "carbon": 0.5,
                "cost": 0.1,
                "distance": 0.15,
                "availability": 0.1,
                "time": 0.1,
                "satisfaction": 0.05,
            },
            confidence=0.9,
        )
        strat = RLStrategy(policy=policy, confidence_threshold=0.5)
        w = strat.recommend_weights(context={"ci": 700, "tariff": 1.0, "soc": 0.3, "hours_left": 4})
        assert abs(_sum_all_dims(w) - 1.0) < 1e-6
        assert w["carbon"] > w["cost"]
        assert w["carbon"] > 0.4

    def test_low_confidence_falls_back(self):
        profile = _profile(carbon=0.9, cost=0.05, time=0.05)
        policy = _StubPolicy({"carbon": 0.1, "cost": 0.8, "time": 0.1}, confidence=0.1)
        strat = RLStrategy(policy=policy, confidence_threshold=0.5)
        w = strat.recommend_weights(context={}, profile=profile)
        assert w["carbon"] > w["cost"]
        assert w["distance"] > 0.0

    def test_sac_compat_policy_path_is_loaded(self, tmp_path):
        policy_path = tmp_path / "policy.json"
        policy_path.write_text(json.dumps({
            "type": "sac_compat",
            "actor_W": [
                [4.0, 0, 0, 0, 0, 0],
                [0.5, 0, 0, 0, 0, 0],
                [0.2, 0, 0, 0, 0, 0],
                [0.1, 0, 0, 0, 0, 0],
                [0.1, 0, 0, 0, 0, 0],
                [0.1, 0, 0, 0, 0, 0],
            ],
            "actor_b": [0, 0, 0, 0, 0, 0],
            "alpha": 0.2,
        }), encoding="utf-8")
        strat = RLStrategy(policy_path=str(policy_path), confidence_threshold=0.05)
        w = strat.recommend_weights(context={"soc": 1.0, "ci": 300, "tariff": 0.5, "hours_left": 4, "distance": 2, "availability": 0.9})
        assert abs(_sum_all_dims(w) - 1.0) < 1e-6
        assert w["carbon"] > w["cost"]
        assert w["carbon"] > w["distance"]


class TestNormalization:
    def test_policy_weights_normalized(self):
        policy = _StubPolicy({"carbon": 8, "cost": 1, "time": 1}, confidence=0.9)
        strat = RLStrategy(policy=policy)
        w = strat.recommend_weights(context={})
        assert abs(_sum_all_dims(w) - 1.0) < 1e-6
