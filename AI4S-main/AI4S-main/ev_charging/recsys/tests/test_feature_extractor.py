"""P1-4 轻量特征提取器测试：显式关键词 + 反馈事件 → [0,1] 敏感度。

DoD 覆盖:
1. "便宜" → cost > 0.5（且 ≈0.8）；"绿电" → carbon ≈0.8；"快充" → time ≈0.8。
2. 无任何输入 → carbon=cost=time=0.5。
3. feedback_signals 正向推高、负向推低对应维度，且裁剪到 [0,1] 不越界。
4. 多关键词组合（["便宜","绿电"]）→ cost 与 carbon 同时高，time 中性。
5. 返回值恒在 [0,1]。
"""

from __future__ import annotations

import pytest

from ev_charging.recsys.feature_extractor import SensitivityExtractor, extract_sensitivities


def _in_unit_range(d: dict[str, float]) -> bool:
    """断言辅助：所有值落在 [0,1]。"""
    return all(0.0 <= v <= 1.0 for v in d.values())


# ---------------------------------------------------------------------------
# DoD 1: 单维度关键词命中
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_cost_keyword_raises_cost():
    # Arrange
    ext = SensitivityExtractor()
    # Act
    out = ext.extract(keywords=["便宜"])
    # Assert
    assert out["cost"] > 0.5
    assert out["cost"] == pytest.approx(0.8)
    assert out["carbon"] == pytest.approx(0.5)
    assert out["time"] == pytest.approx(0.5)


@pytest.mark.unit
def test_carbon_keyword_raises_carbon():
    out = SensitivityExtractor().extract(keywords=["绿电"])
    assert out["carbon"] == pytest.approx(0.8)
    assert out["cost"] == pytest.approx(0.5)
    assert out["time"] == pytest.approx(0.5)


@pytest.mark.unit
def test_time_keyword_raises_time():
    out = SensitivityExtractor().extract(keywords=["快充"])
    assert out["time"] == pytest.approx(0.8)
    assert out["cost"] == pytest.approx(0.5)
    assert out["carbon"] == pytest.approx(0.5)


@pytest.mark.unit
@pytest.mark.parametrize("kw", ["省钱", "价格", "划算", "低价"])
def test_more_cost_synonyms(kw: str):
    assert SensitivityExtractor().extract(keywords=[kw])["cost"] == pytest.approx(0.8)


@pytest.mark.unit
@pytest.mark.parametrize("kw", ["低碳", "环保", "碳", "清洁"])
def test_more_carbon_synonyms(kw: str):
    assert SensitivityExtractor().extract(keywords=[kw])["carbon"] == pytest.approx(0.8)


@pytest.mark.unit
@pytest.mark.parametrize("kw", ["快", "急", "赶时间", "尽快"])
def test_more_time_synonyms(kw: str):
    assert SensitivityExtractor().extract(keywords=[kw])["time"] == pytest.approx(0.8)


@pytest.mark.unit
def test_keyword_substring_match():
    # 关键词可能嵌在更长短语里，应能命中
    out = SensitivityExtractor().extract(keywords=["想找个便宜的充电桩"])
    assert out["cost"] == pytest.approx(0.8)


# ---------------------------------------------------------------------------
# DoD 2: 无输入 → 全部中性 0.5
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_no_input_all_neutral():
    out = SensitivityExtractor().extract()
    assert out == {"carbon": 0.5, "cost": 0.5, "time": 0.5}


@pytest.mark.unit
def test_empty_keywords_all_neutral():
    out = SensitivityExtractor().extract(keywords=[])
    assert out == {"carbon": 0.5, "cost": 0.5, "time": 0.5}


# ---------------------------------------------------------------------------
# DoD 3: feedback_signals 叠加 + 裁剪
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_positive_feedback_pushes_up():
    # 中性基线 0.5 + 0.2*0.5 = 0.6
    out = SensitivityExtractor().extract(feedback_signals={"cost": 0.5})
    assert out["cost"] == pytest.approx(0.6)
    assert out["carbon"] == pytest.approx(0.5)


@pytest.mark.unit
def test_negative_feedback_pushes_down():
    # 0.5 + 0.2*(-0.5) = 0.4
    out = SensitivityExtractor().extract(feedback_signals={"time": -0.5})
    assert out["time"] == pytest.approx(0.4)


@pytest.mark.unit
def test_feedback_clipped_high():
    # 关键词基线 0.8 + 0.2*1.0 = 1.0（裁剪上界，不越界）
    out = SensitivityExtractor().extract(
        keywords=["便宜"], feedback_signals={"cost": 1.0}
    )
    assert out["cost"] == pytest.approx(1.0)
    assert _in_unit_range(out)


@pytest.mark.unit
def test_feedback_clipped_low():
    # 0.5 + 0.2*(-1.0) = 0.3，仍在界内；再用极端值验证不越下界
    out = SensitivityExtractor().extract(feedback_signals={"carbon": -1.0})
    assert out["carbon"] == pytest.approx(0.3)
    assert _in_unit_range(out)


@pytest.mark.unit
def test_feedback_on_raised_baseline_combines():
    # 碳关键词 0.8 + 0.2*(-1.0) = 0.6
    out = SensitivityExtractor().extract(
        keywords=["绿电"], feedback_signals={"carbon": -1.0}
    )
    assert out["carbon"] == pytest.approx(0.6)


# ---------------------------------------------------------------------------
# DoD 4: 多关键词组合
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_multi_keyword_combo():
    out = SensitivityExtractor().extract(keywords=["便宜", "绿电"])
    assert out["cost"] == pytest.approx(0.8)
    assert out["carbon"] == pytest.approx(0.8)
    assert out["time"] == pytest.approx(0.5)  # 未命中 → 中性


# ---------------------------------------------------------------------------
# DoD 5: 返回值恒在 [0,1]
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_keys_and_range_always_valid():
    cases = [
        ({}, {}),
        ({"keywords": ["便宜", "快充", "绿电"]}, None),
        ({"feedback_signals": {"cost": 2.0, "time": -2.0, "carbon": 0.3}}, None),
    ]
    ext = SensitivityExtractor()
    for kwargs, _ in cases:
        out = ext.extract(**kwargs)
        assert set(out.keys()) == {"carbon", "cost", "time"}
        assert _in_unit_range(out)


# ---------------------------------------------------------------------------
# 模块级便捷函数
# ---------------------------------------------------------------------------
@pytest.mark.unit
def test_module_level_function_matches_class():
    via_fn = extract_sensitivities(keywords=["便宜"], feedback_signals={"carbon": 0.5})
    via_cls = SensitivityExtractor().extract(
        keywords=["便宜"], feedback_signals={"carbon": 0.5}
    )
    assert via_fn == via_cls


@pytest.mark.unit
def test_module_level_function_no_input():
    assert extract_sensitivities() == {"carbon": 0.5, "cost": 0.5, "time": 0.5}
