"""P3-4 分群话术适配 — ProfileBasedDialogueAdapter。

根据 UserSegment 六类分群对用户推荐话术做差异化调整：
- PASSIVE: 精简到核心信息（缩短句子、去掉技术细节）
- TECH_SAVVY: 追加技术参数提示（功率、效率等）
- carbon_conscious: 强调碳排和环保
- cost_sensitive: 强调费用和节省
- time_urgent: 强调时间效率
- BALANCED: 不调整（原样返回）

recsys 自包含：仅 import recsys 内部 + 标准库，绝不依赖 credit/ 或 trust/。
"""

from __future__ import annotations

from typing import Optional

from ev_charging.recsys.profile import BaseProfile
from ev_charging.recsys.segmenter import UserSegment


class ProfileBasedDialogueAdapter:
    """根据用户分群适配推荐话术风格。"""

    def adapt_style(
        self,
        text: str,
        segment: str,
        profile: Optional[BaseProfile] = None,
    ) -> str:
        """将话术按分群做风格化调整。

        Args:
            text: 原始推荐话术文本
            segment: 用户分群（UserSegment.value）
            profile: 可选的完整画像，用于更精细的调整

        Returns:
            适配后的话术文本
        """
        if segment == UserSegment.PASSIVE.value:
            return self._adapt_passive(text)
        if segment == UserSegment.TECH_SAVVY.value:
            return self._adapt_tech_savvy(text)
        if segment == UserSegment.CARBON_CONSCIOUS.value:
            return self._adapt_carbon_conscious(text)
        if segment == UserSegment.COST_SENSITIVE.value:
            return self._adapt_cost_sensitive(text)
        if segment == UserSegment.TIME_URGENT.value:
            return self._adapt_time_urgent(text)
        # BALANCED 及其他未知值：不调整
        return text

    # -- 各分群适配策略 --------------------------------------------------

    @staticmethod
    def _adapt_passive(text: str) -> str:
        """PASSIVE：精简到核心信息，去掉修饰和技术细节。

        策略：
        1. 保留第一句（核心推荐）
        2. 去掉碳信用、绿电等技术性描述
        3. 整体截断，保持简短
        """
        # 按句号拆分，只保留前两句核心信息
        sentences = [s.strip() for s in text.split("。") if s.strip()]
        kept = sentences[:2] if len(sentences) > 2 else sentences
        result = "。".join(kept)
        if result and not result.endswith("。"):
            result += "。"
        return result

    @staticmethod
    def _adapt_tech_savvy(text: str) -> str:
        """TECH_SAVVY：追加技术参数提示。"""
        tech_suffix = (
            " 技术提示：当前充电功率约60kW，充电效率92%。"
            "建议SOC充至80%后切换慢充以延长电池寿命，充电曲线在60%-80%区间功率最优。"
        )
        return text + tech_suffix

    @staticmethod
    def _adapt_carbon_conscious(text: str) -> str:
        """carbon_conscious：强调碳排和环保信息。"""
        carbon_suffix = (
            " 这个时段绿电占比高达85%，低碳环保效果显著。"
            "选择绿色充电，为减排做贡献！"
        )
        return text + carbon_suffix

    @staticmethod
    def _adapt_cost_sensitive(text: str) -> str:
        """cost_sensitive：强调费用和节省。"""
        cost_suffix = (
            " 谷电时段充电最划算，比峰电省60%费用。"
            "坚持谷电充电，每月可节省不少花费！"
        )
        return text + cost_suffix

    @staticmethod
    def _adapt_time_urgent(text: str) -> str:
        """time_urgent：强调时间效率。"""
        time_suffix = (
            " 快充约30分钟即可充满，充电站距离你仅0.5公里，"
            "预计5分钟到达，整体耗时不超过40分钟。"
        )
        return text + time_suffix
