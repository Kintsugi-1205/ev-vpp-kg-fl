"""P3-1 测试：optimizer time 维度 + ProfileBasedStrategyAdjuster（里程碑 D2）。

DoD:
- optimizer 三权重归一（和≈1）
- time 约束（preferred_hour 偏离惩罚）使 time_weight 生效可断言
- time_weight=0 时退化与旧两维一致（preferred_hours 无影响 → 向后兼容护栏）
- carbon_sensitivity 高 → adjuster 产出 carbon_weight > cost_weight；preferred_hours 注入
"""

from __future__ import annotations

import pytest

from ev_charging.recsys.optimizer import CandidatePlan, ChargingOptimizer
from ev_charging.recsys.profile import BaseProfile
from ev_charging.recsys.station import Station
from ev_charging.recsys.strategy_adjuster import ProfileBasedStrategyAdjuster

_ST = Station(
    station_id="S1", name="s1", latitude=31.2, longitude=121.5,
    rated_power_kw=60.0, region="shanghai_public",
)


def _plan(hour: int) -> CandidatePlan:
    return CandidatePlan(station=_ST, hour=hour, kwh=30.0, ci_g_kwh=300.0, green_ratio=0.5)


@pytest.mark.unit
def test_three_weights_normalized():
    opt = ChargingOptimizer(cost_weight=2, carbon_weight=1, time_weight=1)
    cfg = opt.rank([_plan(2)]).config
    assert pytest.approx(cfg["cost_weight"] + cfg["carbon_weight"] + cfg["time_weight"], abs=1e-9) == 1.0
    assert cfg["cost_weight"] == pytest.approx(0.5)
    assert cfg["carbon_weight"] == pytest.approx(0.25)
    assert cfg["time_weight"] == pytest.approx(0.25)


@pytest.mark.unit
def test_time_penalty_prefers_preferred_hour():
    # 纯 time 目标（cost/carbon 权重 0）隔离 time 维度
    opt = ChargingOptimizer(cost_weight=0.0, carbon_weight=0.0, time_weight=1.0, preferred_hours=[2])
    near = opt.evaluate(_plan(2))   # 命中 preferred → 偏离 0
    far = opt.evaluate(_plan(14))   # 距 preferred 12h（24h 环上最大）
    assert near.score < far.score
    assert near.score == pytest.approx(0.0)
    assert far.score == pytest.approx(1.0)  # 12/12 归一


@pytest.mark.unit
def test_time_weight_zero_is_backward_compatible():
    # time_weight=0 时，提供 preferred_hours 不得影响评分（退化为旧两维行为）
    opt_plain = ChargingOptimizer(cost_weight=0.5, carbon_weight=0.5)  # time 默认 0
    opt_with_pref = ChargingOptimizer(cost_weight=0.5, carbon_weight=0.5, time_weight=0.0, preferred_hours=[2])
    for h in (2, 14, 22):
        assert opt_plain.evaluate(_plan(h)).score == opt_with_pref.evaluate(_plan(h)).score


@pytest.mark.unit
def test_no_preferred_hours_means_zero_time_cost():
    # time_weight>0 但无 preferred_hours → time 成本 0，不同 hour 的 time 分量都为 0
    opt = ChargingOptimizer(cost_weight=0.0, carbon_weight=0.0, time_weight=1.0)
    assert opt.evaluate(_plan(2)).score == pytest.approx(0.0)
    assert opt.evaluate(_plan(14)).score == pytest.approx(0.0)


@pytest.mark.unit
def test_adjuster_maps_high_carbon_sensitivity_to_carbon_weight():
    prof = BaseProfile(
        user_id="u",
        dynamic_features={"carbon_sensitivity": 0.9, "cost_sensitivity": 0.2,
                          "time_sensitivity": 0.3, "convenience_sensitivity": 0.5},
        behavioral_patterns={"typical_charge_hours": [22, 23]},
    )
    params = ProfileBasedStrategyAdjuster().adjust_optimizer_params(prof)
    assert params["carbon_weight"] > params["cost_weight"]
    assert params["preferred_hours"] == [22, 23]
    # 用 params 能直接构造 optimizer（权重归一）
    opt = ChargingOptimizer(
        cost_weight=params["cost_weight"], carbon_weight=params["carbon_weight"],
        time_weight=params["time_weight"], preferred_hours=params["preferred_hours"],
    )
    cfg = opt.rank([_plan(22)]).config
    assert cfg["carbon_weight"] > cfg["cost_weight"]
