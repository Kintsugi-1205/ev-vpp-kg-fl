"""充电 RL 环境 — gym 风格接口，零外部依赖（Phase 23D, T4-1）。

基于 SustainGym ACN-Data 的充电会话抽象（曲线由调用方注入，便于离线训练与测试）：
- state:  [soc, ci_norm, tariff_norm, hours_left, distance_norm, avail_norm]  (6-dim)
- action: Discrete(3) — 0=本时段不充, 1=半功率, 2=满功率
- reward: -(carbon_kg·碳价 + 电费 + 距离惩罚 + 可用性惩罚 + 满意度惩罚)
- 终止:  达成 target_kwh → terminated；到 deadline 仍未达成 → truncated（含惩罚）

复刻 gymnasium 的 reset()->(obs,info) 与 step()->(obs,reward,terminated,truncated,info)，
但不 import gymnasium（环境未安装；保持零运维与可测）。
"""
from __future__ import annotations

import numpy as np

# 碳价（元/kgCO2），把碳排折算进 reward，与电费同量纲
CARBON_PRICE_CNY_PER_KG = 0.1
_ACTION_RATE = {0: 0.0, 1: 0.5, 2: 1.0}


class ChargingEnv:
    """单次充电会话的强化学习环境（6-dim state）。"""

    action_space_n = 3

    def __init__(
        self,
        ci_curve: list,
        tariff_curve: list,
        target_kwh: float,
        max_kwh_per_hour: float,
        start_hour: int = 0,
        deadline_hour: int = 24,
        seed: int = 0,
        # --- 6-dim extensions ---
        station_distance_km: float = 5.0,
        station_availability: float = 0.5,
        satisfaction_rating: float = 3.0,
    ):
        self._ci = list(ci_curve)
        self._tariff = list(tariff_curve)
        self._target = float(target_kwh)
        self._max_rate = float(max_kwh_per_hour)
        self._start = int(start_hour)
        self._deadline = int(deadline_hour)
        self._rng = np.random.default_rng(seed)
        self._hour = self._start
        self._delivered = 0.0
        # 6-dim static features
        self._distance_norm = min(station_distance_km / 20.0, 1.0)
        self._avail_norm = 1.0 - station_availability
        self._satisfaction_norm = 1.0 - satisfaction_rating / 5.0

    # -- gym API ---------------------------------------------------------

    def reset(self):
        self._hour = self._start
        self._delivered = 0.0
        return self._obs(), {"delivered_kwh": 0.0}

    def step(self, action: int):
        rate = _ACTION_RATE.get(int(action), 0.0)
        hour_idx = self._hour - self._start
        ci = self._ci[hour_idx % len(self._ci)]
        tariff = self._tariff[hour_idx % len(self._tariff)]

        energy = rate * self._max_rate
        remaining = max(0.0, self._target - self._delivered)
        energy = min(energy, remaining)
        self._delivered += energy

        carbon_kg = ci * energy / 1000.0
        cost_cny = tariff * energy
        # 6-dim reward: penalize carbon + cost + distance + availability + satisfaction
        reward = -(
            carbon_kg * CARBON_PRICE_CNY_PER_KG
            + cost_cny
            + self._distance_norm * 0.5
            + self._avail_norm * 0.3
            + self._satisfaction_norm * 0.2
        )

        self._hour += 1
        terminated = self._delivered >= self._target - 1e-9
        truncated = (not terminated) and self._hour >= self._deadline
        if truncated:
            # 未达成目标的缺口惩罚
            reward -= (self._target - self._delivered)

        info = {"delivered_kwh": round(self._delivered, 4), "hour": self._hour}
        return self._obs(), float(reward), bool(terminated), bool(truncated), info

    # -- internal --------------------------------------------------------

    def _obs(self) -> np.ndarray:
        hour_idx = (self._hour - self._start) % max(len(self._ci), 1)
        soc = self._delivered / self._target if self._target > 0 else 1.0
        ci_norm = self._ci[hour_idx] / 1000.0
        tariff_norm = min(self._tariff[hour_idx] / 2.0, 1.0)
        span = max(self._deadline - self._start, 1)
        hours_left = max(self._deadline - self._hour, 0) / span
        return np.array([
            soc, ci_norm, tariff_norm, hours_left,
            self._distance_norm, self._avail_norm,
        ], dtype=np.float64)
