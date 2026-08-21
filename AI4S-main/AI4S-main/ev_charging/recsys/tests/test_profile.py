"""P1-2 BaseProfile 测试：数值化权威画像 + 收敛 memory/proactive 旧结构。

DoD:
- 字段齐全 + to_dict/from_dict 往返一致
- preference_weights 三键归一化(和≈1)
- 字符串档位 low/medium/high → 数值 迁移确定可断言
- 敏感度越界裁剪到 [0,1]
- from_user_preferences(memory) 投影 + to_proactive_profile(proactive) 投影（收敛验证）
"""

from __future__ import annotations

import pytest

from ev_charging.recsys.profile import BaseProfile, migrate_tier


@pytest.mark.unit
def test_migrate_tier_deterministic():
    assert migrate_tier("low") == 0.2
    assert migrate_tier("medium") == 0.5
    assert migrate_tier("high") == 0.8
    assert migrate_tier("HIGH") == 0.8  # 大小写不敏感
    assert migrate_tier("unknown") == 0.5  # 未知回退中性
    assert migrate_tier("") == 0.5


@pytest.mark.unit
def test_base_profile_default_fields_complete():
    p = BaseProfile(user_id="alice")
    for key in ("carbon", "cost", "time", "convenience"):
        assert 0.0 <= p.dynamic_features[f"{key}_sensitivity"] <= 1.0
    assert set(p.preference_weights) == {"carbon", "cost", "time"}
    assert "segment" in p.metadata and "data_confidence" in p.metadata


@pytest.mark.unit
def test_to_dict_from_dict_round_trip():
    p = BaseProfile(
        user_id="bob",
        dynamic_features={"carbon_sensitivity": 0.8, "cost_sensitivity": 0.3,
                          "time_sensitivity": 0.5, "convenience_sensitivity": 0.5},
        metadata={"segment": "carbon_conscious", "interaction_count": 7},
    )
    restored = BaseProfile.from_dict(p.to_dict())
    assert restored.to_dict() == p.to_dict()
    assert restored.user_id == "bob"
    assert restored.dynamic_features["carbon_sensitivity"] == 0.8


@pytest.mark.unit
def test_preference_weights_normalized_to_sum_one():
    p = BaseProfile(user_id="c", preference_weights={"carbon": 2, "cost": 1, "time": 1})
    assert pytest.approx(sum(p.preference_weights.values()), abs=1e-9) == 1.0
    assert p.preference_weights["carbon"] == pytest.approx(0.5)


@pytest.mark.unit
def test_sensitivities_clamped_to_unit_interval():
    p = BaseProfile(
        user_id="d",
        dynamic_features={"carbon_sensitivity": 1.7, "cost_sensitivity": -0.4,
                          "time_sensitivity": 0.5, "convenience_sensitivity": 0.5},
    )
    assert p.dynamic_features["carbon_sensitivity"] == 1.0
    assert p.dynamic_features["cost_sensitivity"] == 0.0


@pytest.mark.unit
def test_derive_weights_from_sensitivities():
    """画像 carbon/cost/time 敏感度 → 归一化权重（P3-1 注入 optimizer 的来源）。"""
    p = BaseProfile(
        user_id="e",
        dynamic_features={"carbon_sensitivity": 0.8, "cost_sensitivity": 0.2,
                          "time_sensitivity": 0.0, "convenience_sensitivity": 0.5},
    )
    w = p.derive_weights_from_sensitivities()
    assert pytest.approx(sum(w.values()), abs=1e-9) == 1.0
    assert w["carbon"] > w["cost"] > w["time"]


@pytest.mark.unit
def test_from_user_preferences_migrates_string_tiers():
    """收敛 memory：UserPreferences(字符串档位) → BaseProfile(数值)。"""
    from ev_charging.recsys.agents.memory import UserPreferences

    prefs = UserPreferences(
        cost_sensitivity="high",
        green_preference="low",
        preferred_stations=["nanjing_rd"],
        preferred_hours=[23, 0],
    )
    p = BaseProfile.from_user_preferences("alice", prefs)
    assert p.user_id == "alice"
    assert p.dynamic_features["cost_sensitivity"] == 0.8  # high
    assert p.dynamic_features["carbon_sensitivity"] == 0.2  # green low
    assert p.behavioral_patterns["preferred_stations"] == ["nanjing_rd"]


@pytest.mark.unit
def test_to_proactive_profile_projection():
    """收敛 proactive：BaseProfile → proactive.UserProfile 投影（单一权威源）。"""
    from ev_charging.recsys.agents.proactive import UserProfile

    p = BaseProfile(
        user_id="alice",
        behavioral_patterns={"preferred_stations": ["s1"], "typical_charge_hours": [22, 23]},
    )
    proj = p.to_proactive_profile()
    assert isinstance(proj, UserProfile)
    assert proj.user_id == "alice"
    assert proj.preferred_stations == ["s1"]
    assert proj.typical_charge_hours == [22, 23]
