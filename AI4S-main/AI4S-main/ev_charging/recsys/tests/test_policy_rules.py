"""PolicyRuleEngine（VirtualPowerGrid 政策规则库接入层）测试。

验证点：
  1. 投影包加载：79 条规则、HARD/SOFT 计数、bundle_id
  2. 硬约束过滤：站点不可用排除（0091）、低 SOC 排除慢充（0077）
  3. 软规则调分：谷段负 delta（0081）、绿电加权（0083）
  4. adjust_ranked 确定性且按调整后 score 升序
  5. advisories：快充/超充站给出占位费提示（0065/0067）
"""
from __future__ import annotations

import pytest

from ev_charging.recsys.ci_forecast import get_provider
from ev_charging.recsys.optimizer import CandidatePlan, ChargingOptimizer
from ev_charging.recsys.policy_rules import PolicyRuleEngine
from ev_charging.recsys.scoring import UnifiedScorer
from ev_charging.recsys.station import Station
from ev_charging.recsys.tariff import TariffModel


@pytest.fixture(scope="module")
def engine() -> PolicyRuleEngine:
    return PolicyRuleEngine(tariff=TariffModel())


def _station(**kw) -> Station:
    base = dict(
        station_id="T-001",
        name="测试充电站",
        latitude=31.23,
        longitude=121.47,
        charger_type="fast",
        rated_power_kw=60.0,
    )
    base.update(kw)
    return Station(**base)


def _plan(station: Station, hour: int = 12) -> CandidatePlan:
    ci = get_provider().get_ci(hour, station.region)
    return CandidatePlan(
        station=station,
        hour=hour,
        kwh=30.0,
        ci_g_kwh=ci.ci_g_kwh,
        green_ratio=ci.green_ratio,
        distance_km=1.0,
    )


def test_bundle_loaded(engine):
    """投影包应加载 79 条规则（HARD 48 / SOFT 31），口径含 310 条规则卡。"""
    stats = engine.stats
    assert stats["bundle_id"] == "W07M02_SUPPLEMENT_PROJECTION_BUNDLE_001"
    assert stats["projection_rules"] == 79
    assert stats["hard_rules"] == 48
    assert stats["soft_rules"] == 31
    assert stats["rule_cards"] == 310


def test_filter_excludes_unavailable_station(engine):
    """W07M02_RULE_0091：不可用站点（并发功率上限）应被硬排除。"""
    ok = _station(station_id="T-OK")
    down = _station(station_id="T-DOWN", name="停服站", available=False)
    kept, hits = engine.filter_plans([_plan(ok), _plan(down)])
    assert [p.station.station_id for p in kept] == ["T-OK"]
    assert [h.policy_id for h in hits] == ["W07M02_RULE_0091"]
    assert hits[0].effect == "exclude"


def test_filter_excludes_slow_charger_on_low_soc(engine):
    """W07M02_RULE_0077：电量 ≤20% 时慢充计划应被排除；高电量不排除。"""
    slow = _station(station_id="T-SLOW", charger_type="slow", rated_power_kw=7.0)
    fast = _station(station_id="T-FAST")
    plans = [_plan(slow), _plan(fast)]

    kept, hits = engine.filter_plans(plans, soc=15)
    assert [p.station.station_id for p in kept] == ["T-FAST"]
    assert hits[0].policy_id == "W07M02_RULE_0077"

    kept_hi, hits_hi = engine.filter_plans(plans, soc=60)
    assert len(kept_hi) == 2 and hits_hi == []


def test_valley_hour_gets_negative_delta(engine):
    """W07M02_RULE_0081/0083：谷段计划应获得负调分（更优先）。"""
    st = _station()
    delta, hits = engine.score_adjustment(_plan(st, hour=2))  # 谷段
    ids = {h.policy_id for h in hits}
    assert "W07M02_RULE_0081" in ids
    assert "W07M02_RULE_0083" in ids  # 谷段绿电占比 0.85 > 0
    assert delta < 0

    # 峰段无谷电加分，仅剩绿电项（占比 0.20）
    delta_peak, hits_peak = engine.score_adjustment(_plan(st, hour=19))
    assert "W07M02_RULE_0081" not in {h.policy_id for h in hits_peak}
    assert delta < delta_peak  # 谷段调分更负


def test_adjust_ranked_deterministic_and_sorted(engine):
    """adjust_ranked 结果应确定且按调整后 score 升序。"""
    st = _station()
    tariff = TariffModel()
    scorer = UnifiedScorer(tariff=tariff, ci_provider=get_provider())
    optimizer = ChargingOptimizer(tariff=tariff, scorer=scorer)
    plans = [_plan(st, hour=h) for h in (2, 8, 12, 14, 19, 22)]
    ranked = optimizer.rank(plans).ranked

    a = engine.adjust_ranked(ranked)
    b = engine.adjust_ranked(ranked)
    assert [x[1] for x in a] == [x[1] for x in b]  # 确定性
    scores = [adj for _, adj, _ in a]
    assert scores == sorted(scores)  # 升序


def test_advisories_for_fast_and_ultra(engine):
    """W07M02_RULE_0065/0067：快充/超充站透出占位费提示，慢充不提示。"""
    adv = engine.advisories(_station(charger_type="ultra_fast", rated_power_kw=150.0))
    ids = [h.policy_id for h in adv]
    assert ids == ["W07M02_RULE_0065", "W07M02_RULE_0067"]
    assert all(h.effect == "advisory" for h in adv)

    slow = _station(charger_type="slow", rated_power_kw=7.0)
    assert engine.advisories(slow) == []
