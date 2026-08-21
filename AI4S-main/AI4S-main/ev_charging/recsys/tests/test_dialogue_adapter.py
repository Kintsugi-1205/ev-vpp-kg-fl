"""P3-4 ProfileBasedDialogueAdapter 分群话术适配 — TDD 测试。

验证六类分群（UserSegment）各自产生差异化话术，且所有分群值都能正确 dispatch。
"""

from __future__ import annotations

import pytest

from ev_charging.recsys.dialogue_adapter import ProfileBasedDialogueAdapter
from ev_charging.recsys.segmenter import UserSegment

# 共用输入文本：一段标准推荐话术，各分群在此基础上做风格调整
_BASE_TEXT = "推荐你凌晨2点去黄浦南京路充电站，就在你附近0.5公里。谷电时段费用约¥9.75，碳排4.5kg CO₂，碳信用A级。"


@pytest.fixture()
def adapter() -> ProfileBasedDialogueAdapter:
    return ProfileBasedDialogueAdapter()


# ---------------------------------------------------------------------------
# 分群差异化测试
# ---------------------------------------------------------------------------


class TestPassiveVsTechSavvy:
    """PASSIVE 分群话术应比 TECH_SAVVY 更简洁。"""

    def test_passive_shorter_than_tech(self, adapter: ProfileBasedDialogueAdapter) -> None:
        passive_text = adapter.adapt_style(_BASE_TEXT, UserSegment.PASSIVE.value)
        tech_text = adapter.adapt_style(_BASE_TEXT, UserSegment.TECH_SAVVY.value)
        assert len(passive_text) < len(tech_text), (
            f"PASSIVE ({len(passive_text)}) should be shorter than TECH_SAVVY ({len(tech_text)})"
        )


class TestTechSavvyDetail:
    """TECH_SAVVY 话术应包含技术参数关键词。"""

    def test_tech_savvy_has_tech_detail(self, adapter: ProfileBasedDialogueAdapter) -> None:
        text = adapter.adapt_style(_BASE_TEXT, UserSegment.TECH_SAVVY.value)
        tech_keywords = ["kW", "kWh", "效率", "功率", "充电曲线", "SOC"]
        found = [kw for kw in tech_keywords if kw in text]
        assert found, f"TECH_SAVVY text should contain at least one tech keyword, got: {text}"


class TestCarbonConscious:
    """carbon_conscious 话术应强调碳排和环保。"""

    def test_carbon_conscious_mentions_carbon(self, adapter: ProfileBasedDialogueAdapter) -> None:
        text = adapter.adapt_style(_BASE_TEXT, UserSegment.CARBON_CONSCIOUS.value)
        carbon_keywords = ["碳", "CO₂", "绿电", "环保", "低碳", "减排", "绿色"]
        found = [kw for kw in carbon_keywords if kw in text]
        assert found, f"carbon_conscious text should mention carbon/environment, got: {text}"


class TestCostSensitive:
    """cost_sensitive 话术应强调费用和节省。"""

    def test_cost_sensitive_mentions_cost(self, adapter: ProfileBasedDialogueAdapter) -> None:
        text = adapter.adapt_style(_BASE_TEXT, UserSegment.COST_SENSITIVE.value)
        cost_keywords = ["¥", "元", "省", "费用", "便宜", "划算", "节省", "花费"]
        found = [kw for kw in cost_keywords if kw in text]
        assert found, f"cost_sensitive text should mention cost/savings, got: {text}"


class TestBalanced:
    """BALANCED 分群不应修改话术内容。"""

    def test_balanced_no_change(self, adapter: ProfileBasedDialogueAdapter) -> None:
        result = adapter.adapt_style(_BASE_TEXT, UserSegment.BALANCED.value)
        assert result == _BASE_TEXT, (
            f"BALANCED should return text unchanged, got: {result}"
        )


class TestSegmentDispatch:
    """每个 UserSegment 值都能正确 dispatch，不抛异常。"""

    def test_segment_dispatch_all(self, adapter: ProfileBasedDialogueAdapter) -> None:
        for seg in UserSegment:
            result = adapter.adapt_style(_BASE_TEXT, seg.value)
            assert isinstance(result, str), f"Segment {seg.value} should return str"
            assert len(result) > 0, f"Segment {seg.value} should return non-empty text"
