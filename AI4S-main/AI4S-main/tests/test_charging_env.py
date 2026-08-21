"""T4-1 充电 RL 环境测试（Phase 23D）。

gym 风格接口（reset/step 5-tuple）；reward 方向正确（低碳低费时段充电 reward 更高）；
终止条件；确定性 seed。无外部 gym 依赖。
"""
from __future__ import annotations

import numpy as np

from ev_charging.recsys.rl.charging_env import ChargingEnv

# 2 小时曲线：hour0 低碳低价，hour1 高碳高价
CI_CURVE = [200.0, 800.0]      # gCO2/kWh
TARIFF_CURVE = [0.3, 1.2]      # 元/kWh


def _make_env(**kw):
    defaults = dict(
        ci_curve=CI_CURVE,
        tariff_curve=TARIFF_CURVE,
        target_kwh=10.0,
        max_kwh_per_hour=10.0,
        start_hour=0,
        deadline_hour=2,
        seed=42,
    )
    defaults.update(kw)
    return ChargingEnv(**defaults)


class TestGymInterface:
    def test_reset_returns_obs_and_info(self):
        env = _make_env()
        obs, info = env.reset()
        assert isinstance(obs, np.ndarray)
        assert obs.shape == (6,)
        assert isinstance(info, dict)

    def test_step_returns_5_tuple(self):
        env = _make_env()
        env.reset()
        result = env.step(2)  # charge full
        assert len(result) == 5
        obs, reward, terminated, truncated, info = result
        assert isinstance(obs, np.ndarray)
        assert isinstance(reward, float)
        assert isinstance(terminated, bool)
        assert isinstance(truncated, bool)

    def test_action_space_size(self):
        env = _make_env()
        assert env.action_space_n == 3


class TestRewardDirection:
    def test_low_carbon_hour_higher_reward(self):
        # 在 hour0（低碳低价）充满 vs hour1（高碳高价）充满
        env_low = _make_env()
        env_low.reset()
        _, r_low, _, _, _ = env_low.step(2)  # charge full at hour 0

        env_high = _make_env()
        env_high.reset()
        env_high.step(0)                      # skip hour 0
        _, r_high, _, _, _ = env_high.step(2)  # charge full at hour 1

        assert r_low > r_high  # 低碳低价时段 reward 更高（更少负）


class TestTermination:
    def test_terminates_when_target_reached(self):
        env = _make_env(target_kwh=10.0, max_kwh_per_hour=10.0)
        env.reset()
        _, _, terminated, _, _ = env.step(2)  # delivers 10 kWh == target
        assert terminated is True

    def test_truncates_at_deadline(self):
        env = _make_env(target_kwh=100.0, deadline_hour=2, max_kwh_per_hour=10.0)
        env.reset()
        env.step(0)                       # hour 0, skip
        _, _, terminated, truncated, _ = env.step(0)  # hour 1 → reaches deadline
        assert terminated is False
        assert truncated is True


class TestDeterminism:
    def test_same_seed_same_trajectory(self):
        e1, e2 = _make_env(seed=7), _make_env(seed=7)
        o1, _ = e1.reset()
        o2, _ = e2.reset()
        assert np.allclose(o1, o2)
        r1 = e1.step(1)[1]
        r2 = e2.step(1)[1]
        assert r1 == r2
