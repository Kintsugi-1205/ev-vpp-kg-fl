"""P1-5 UserSegmenter 测试：六类用户分群（表驱动、确定性）。

DoD:
- 六类各 1 个明确命中用例（TECH_SAVVY / PASSIVE / CARBON_CONSCIOUS /
  COST_SENSITIVE / TIME_URGENT / BALANCED）
- 边界：敏感度恰好 = dominant_threshold(0.7) 应判为对应主导型（>= 含等号）
- BALANCED 兜底（各维中等、无主导）
- 阈值确实从 config 读取（传入不同阈值的临时 yaml，断言行为随阈值变化）
- 纯函数 / 表驱动 / 确定性
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ev_charging.recsys.profile import BaseProfile
from ev_charging.recsys.segmenter import UserSegment, UserSegmenter


def _make_profile(
    *,
    carbon: float = 0.5,
    cost: float = 0.5,
    time: float = 0.5,
    tech: float = 0.5,
    weights: dict | None = None,
    interaction_count: int = 50,
) -> BaseProfile:
    """构造一个可控的 BaseProfile（敏感度 + 偏好权重 + 交互次数）。"""
    dynamic = {
        "carbon_sensitivity": carbon,
        "cost_sensitivity": cost,
        "time_sensitivity": time,
        "tech_familiarity": tech,
    }
    # 默认权重让指定维度成为最大值（与敏感度对齐，便于命中主导型）
    if weights is None:
        weights = {"carbon": carbon, "cost": cost, "time": time}
    return BaseProfile(
        user_id="u",
        dynamic_features=dynamic,
        preference_weights=weights,
        metadata={"interaction_count": interaction_count},
    )


# --- 六类各 1 个明确命中用例 -------------------------------------------------


@pytest.mark.unit
def test_tech_savvy_hit():
    """tech_familiarity > 阈值(0.7) → TECH_SAVVY，优先级最高。"""
    seg = UserSegmenter()
    # 即便碳敏感度很高，技术熟练优先
    p = _make_profile(carbon=0.95, tech=0.85, weights={"carbon": 0.9, "cost": 0.05, "time": 0.05})
    assert seg.segment(p) == UserSegment.TECH_SAVVY.value


@pytest.mark.unit
def test_passive_hit():
    """交互次数 < 5 且各敏感度 < 0.4 → PASSIVE。"""
    seg = UserSegmenter()
    p = _make_profile(carbon=0.2, cost=0.3, time=0.25, tech=0.3, interaction_count=2)
    assert seg.segment(p) == UserSegment.PASSIVE.value


@pytest.mark.unit
def test_carbon_conscious_hit():
    """carbon 权重最大且 carbon_sensitivity >= 0.7 → CARBON_CONSCIOUS。"""
    seg = UserSegmenter()
    p = _make_profile(carbon=0.8, cost=0.2, time=0.1, tech=0.3)
    assert seg.segment(p) == UserSegment.CARBON_CONSCIOUS.value


@pytest.mark.unit
def test_cost_sensitive_hit():
    """cost 权重最大且 cost_sensitivity >= 0.7 → COST_SENSITIVE。"""
    seg = UserSegmenter()
    p = _make_profile(carbon=0.2, cost=0.85, time=0.1, tech=0.3)
    assert seg.segment(p) == UserSegment.COST_SENSITIVE.value


@pytest.mark.unit
def test_time_urgent_hit():
    """time 权重最大且 time_sensitivity >= 0.7 → TIME_URGENT。"""
    seg = UserSegmenter()
    p = _make_profile(carbon=0.1, cost=0.2, time=0.9, tech=0.3)
    assert seg.segment(p) == UserSegment.TIME_URGENT.value


@pytest.mark.unit
def test_balanced_hit():
    """各维中等、无主导（最大维敏感度 < 0.7）→ BALANCED 兜底。"""
    seg = UserSegmenter()
    p = _make_profile(carbon=0.5, cost=0.55, time=0.45, tech=0.3)
    assert seg.segment(p) == UserSegment.BALANCED.value


# --- 边界：恰好等于阈值 ------------------------------------------------------


@pytest.mark.unit
def test_dominant_threshold_inclusive_boundary():
    """敏感度恰好 = 0.7（dominant_threshold）应判为对应主导型（>= 含等号）。"""
    seg = UserSegmenter()
    p = _make_profile(carbon=0.7, cost=0.2, time=0.1, tech=0.3)
    assert seg.segment(p) == UserSegment.CARBON_CONSCIOUS.value


@pytest.mark.unit
def test_just_below_dominant_threshold_is_balanced():
    """最大维敏感度略低于 0.7 → 落入 BALANCED 兜底。"""
    seg = UserSegmenter()
    p = _make_profile(carbon=0.69, cost=0.2, time=0.1, tech=0.3)
    assert seg.segment(p) == UserSegment.BALANCED.value


# --- 优先级 / 兜底逻辑 -------------------------------------------------------


@pytest.mark.unit
def test_passive_not_triggered_when_interaction_high():
    """交互次数 >= 5 时即便敏感度低也不判 PASSIVE，落兜底。"""
    seg = UserSegmenter()
    p = _make_profile(carbon=0.2, cost=0.3, time=0.25, tech=0.3, interaction_count=10)
    assert seg.segment(p) == UserSegment.BALANCED.value


@pytest.mark.unit
def test_passive_not_triggered_when_a_sensitivity_high():
    """交互次数低但有一项敏感度 >= 0.4 时不判 PASSIVE。"""
    seg = UserSegmenter()
    p = _make_profile(carbon=0.45, cost=0.3, time=0.2, tech=0.3, interaction_count=2)
    # carbon 权重最大但 0.45 < 0.7，不构成主导 → BALANCED
    assert seg.segment(p) == UserSegment.BALANCED.value


# --- 阈值确实从 config 读取 -------------------------------------------------


def _write_seg_config(tmp_path: Path, **seg) -> Path:
    """写一个仅含 segmentation 段的临时 yaml，返回路径。"""
    import yaml

    cfg_path = tmp_path / "recsys.yaml"
    cfg_path.write_text(yaml.safe_dump({"segmentation": seg}), encoding="utf-8")
    return cfg_path


@pytest.mark.unit
def test_threshold_read_from_config_changes_behavior(tmp_path):
    """同一画像，dominant_threshold 不同 → 结果不同，证明阈值来自 config。"""
    p = _make_profile(carbon=0.6, cost=0.2, time=0.1, tech=0.3)

    # 阈值 0.5：carbon_sensitivity 0.6 >= 0.5 → CARBON_CONSCIOUS
    low_cfg = _write_seg_config(
        tmp_path,
        dominant_threshold=0.5,
        passive_interaction_max=5,
        passive_sensitivity_max=0.4,
        tech_familiarity_threshold=0.7,
    )
    seg_low = UserSegmenter(config_path=low_cfg)
    assert seg_low.segment(p) == UserSegment.CARBON_CONSCIOUS.value

    # 阈值 0.9：carbon_sensitivity 0.6 < 0.9 → BALANCED
    high_cfg = tmp_path / "high.yaml"
    import yaml

    high_cfg.write_text(
        yaml.safe_dump(
            {
                "segmentation": {
                    "dominant_threshold": 0.9,
                    "passive_interaction_max": 5,
                    "passive_sensitivity_max": 0.4,
                    "tech_familiarity_threshold": 0.7,
                }
            }
        ),
        encoding="utf-8",
    )
    seg_high = UserSegmenter(config_path=high_cfg)
    assert seg_high.segment(p) == UserSegment.BALANCED.value


@pytest.mark.unit
def test_tech_threshold_read_from_config(tmp_path):
    """tech_familiarity_threshold 来自 config：抬高阈值后不再判 TECH_SAVVY。"""
    import yaml

    p = _make_profile(carbon=0.8, cost=0.1, time=0.1, tech=0.75)

    cfg = tmp_path / "tech.yaml"
    cfg.write_text(
        yaml.safe_dump(
            {
                "segmentation": {
                    "dominant_threshold": 0.7,
                    "passive_interaction_max": 5,
                    "passive_sensitivity_max": 0.4,
                    "tech_familiarity_threshold": 0.9,  # 抬高
                }
            }
        ),
        encoding="utf-8",
    )
    seg = UserSegmenter(config_path=cfg)
    # tech 0.75 < 0.9 → 不是 TECH_SAVVY；carbon 0.8 主导 → CARBON_CONSCIOUS
    assert seg.segment(p) == UserSegment.CARBON_CONSCIOUS.value


@pytest.mark.unit
def test_missing_config_uses_defaults(tmp_path):
    """config 不存在 / 无 segmentation 段 → 使用与规格一致的默认阈值。"""
    missing = tmp_path / "nope.yaml"  # 不存在
    seg = UserSegmenter(config_path=missing)
    p = _make_profile(carbon=0.8, cost=0.1, time=0.1, tech=0.3)
    assert seg.segment(p) == UserSegment.CARBON_CONSCIOUS.value


# --- 确定性 ------------------------------------------------------------------


@pytest.mark.unit
def test_deterministic_repeated_calls():
    """同输入多次调用结果一致（纯函数）。"""
    seg = UserSegmenter()
    p = _make_profile(carbon=0.8, cost=0.2, time=0.1, tech=0.3)
    results = {seg.segment(p) for _ in range(5)}
    assert results == {UserSegment.CARBON_CONSCIOUS.value}


@pytest.mark.unit
def test_segment_enum_values():
    """六类枚举值与规格一致。"""
    assert UserSegment.CARBON_CONSCIOUS.value == "carbon_conscious"
    assert UserSegment.COST_SENSITIVE.value == "cost_sensitive"
    assert UserSegment.TIME_URGENT.value == "time_urgent"
    assert UserSegment.BALANCED.value == "balanced"
    assert UserSegment.TECH_SAVVY.value == "tech_savvy"
    assert UserSegment.PASSIVE.value == "passive"
