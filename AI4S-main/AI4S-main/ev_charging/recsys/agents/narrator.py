"""Cross-domain reasoning narrator — LLM Value Point #2.

Turns structured recommendation data (cost, carbon, grade, distance) into
personalized natural language narratives. The key innovation is the
**grounding validator**: every number in the LLM's output must exist in
the tool results, preventing hallucinated figures.

Example:
  Input:  {station: "B站", cost: 9.75, carbon: 4.5, period: "valley", grade: "A"}
  Output: "推荐你凌晨2点去B站充电。谷电时段只要¥9.75，比晚高峰省¥24。
           碳排仅4.5kg CO₂，拿到A级碳信用——今晚风电充裕，绿电占比85%。"

Usage:
    from ev_charging.recsys.agents.narrator import Narrator

    narrator = Narrator(llm_client)
    text = narrator.narrate(recommendation_result, user_intent)
    assert narrator.validate_grounding(text, recommendation_result)
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from ev_charging.recsys.dialogue_adapter import ProfileBasedDialogueAdapter
from ev_charging.recsys.serving.llm_client import LLMClient

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Grounding Validator
# ---------------------------------------------------------------------------


@dataclass
class GroundingResult:
    """Result of grounding validation."""

    is_grounded: bool
    numbers_in_text: list[float] = field(default_factory=list)
    numbers_in_data: list[float] = field(default_factory=list)
    ungrounded: list[float] = field(default_factory=list)


def extract_numbers(text: str) -> list[float]:
    """Extract all numbers from text (integers and decimals)."""
    # Match patterns like: 9.75, ¥24, 4.5kg, 85%, 30度
    pattern = r'[\d]+\.?\d*'
    matches = re.findall(pattern, text)
    numbers = []
    for m in matches:
        try:
            numbers.append(float(m))
        except ValueError:
            continue
    return numbers


def extract_numbers_from_data(data: Any) -> list[float]:
    """Recursively extract all numeric values from a data structure."""
    numbers: list[float] = []

    if isinstance(data, dict):
        for v in data.values():
            numbers.extend(extract_numbers_from_data(v))
    elif isinstance(data, (list, tuple)):
        for item in data:
            numbers.extend(extract_numbers_from_data(item))
    elif isinstance(data, (int, float)):
        numbers.append(float(data))

    return numbers


class GroundingValidator:
    """Validate that all numbers in LLM output exist in source data.

    This is the critical safety mechanism: the LLM is never trusted to
    compute numbers. Every figure it states must be traceable to a tool
    result. This prevents hallucinated costs, carbon values, or savings.
    """

    def __init__(self, tolerance: float = 0.01):
        """Initialize validator.

        Args:
            tolerance: Relative tolerance for number matching (default 1%)
        """
        self._tolerance = tolerance

    def validate(self, text: str, source_data: Any) -> GroundingResult:
        """Check that all numbers in text exist in source data.

        Args:
            text: LLM-generated narrative text
            source_data: Source data (dict, list, or any structure with numbers)

        Returns:
            GroundingResult with validation details
        """
        text_numbers = extract_numbers(text)
        data_numbers = extract_numbers_from_data(source_data)

        # Round data numbers for comparison
        data_numbers_rounded = [round(n, 2) for n in data_numbers]

        ungrounded: list[float] = []
        for tn in text_numbers:
            # Skip trivial numbers (0, 1, 2, etc.)
            if tn in (0.0, 1.0, 2.0):
                continue
            # Check if this number exists in data (with tolerance)
            found = False
            for dn in data_numbers_rounded:
                if dn == 0:
                    if abs(tn) < self._tolerance:
                        found = True
                        break
                elif abs(tn - dn) / max(abs(dn), 1e-10) < self._tolerance:
                    found = True
                    break
                # Also check rounded versions
                if abs(round(tn, 2) - dn) < 0.01:
                    found = True
                    break
            if not found:
                ungrounded.append(tn)

        return GroundingResult(
            is_grounded=len(ungrounded) == 0,
            numbers_in_text=text_numbers,
            numbers_in_data=data_numbers,
            ungrounded=ungrounded,
        )


# ---------------------------------------------------------------------------
# Narrator
# ---------------------------------------------------------------------------

NARRATOR_SYSTEM_PROMPT = """你是一个电动汽车充电推荐解说员。你的任务是将结构化的充电推荐数据转化为用户友好的自然语言解说。

## 核心规则

1. **绝对禁止编造数字** — 你提到的每一个数字（费用、碳排、距离、百分比）必须来自输入的推荐数据
2. **使用用户的语言** — 如果用户说中文，你用中文回复
3. **简洁实用** — 3-5句话，突出关键信息：推荐哪个站、什么时间、省多少钱、减多少碳
4. **解释原因** — 为什么推荐这个站（谷电、绿电多、距离近等）

## 输出格式

直接输出解说文本，不要 JSON，不要标题。

## 示例

输入数据:
  推荐站: 黄浦南京路充电站
  距离: 0.5km
  时间: 凌晨2:00
  费用: ¥9.75 (谷电)
  碳排: 4.5kg CO₂
  碳信用: A级
  绿电占比: 85%

输出:
推荐你凌晨2点去黄浦南京路充电站，就在你附近0.5公里。谷电时段充满只要¥9.75，比晚高峰省了¥24。风电充足的凌晨绿电占比高达85%，碳排仅4.5kg CO₂，拿到A级碳信用。
"""


class Narrator:
    """Generate personalized charging recommendation narratives.

    Uses LLM to weave structured data into natural language, with a
    grounding validator to catch hallucinated numbers.
    """

    def __init__(
        self,
        llm_client: Optional[LLMClient] = None,
        max_retries: int = 2,
        dialogue_adapter: Optional[ProfileBasedDialogueAdapter] = None,
    ):
        """Initialize narrator.

        Args:
            llm_client: LLMClient instance
            max_retries: Max retries when grounding validation fails
            dialogue_adapter: P3-4 分群话术适配器；None 时自动创建默认实例
        """
        self._client = llm_client or LLMClient()
        self._validator = GroundingValidator()
        self._max_retries = max_retries
        self._adapter = dialogue_adapter or ProfileBasedDialogueAdapter()

    def narrate(
        self,
        recommendation: dict,
        user_intent: Optional[str] = None,
        segment: Optional[str] = None,
    ) -> str:
        """Generate narrative for a recommendation.

        Args:
            recommendation: Structured recommendation data (from optimizer)
            user_intent: Original user request (for context)
            segment: P3-4 用户分群（UserSegment.value）；None 时不做话术适配（向后兼容）

        Returns:
            Natural language narrative text
        """
        # Build prompt
        import json
        rec_json = json.dumps(recommendation, ensure_ascii=False, indent=2)
        user_msg = f"推荐数据:\n{rec_json}"
        if user_intent:
            user_msg = f"用户请求: {user_intent}\n\n{user_msg}"

        text: Optional[str] = None

        # Try with grounding validation
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.chat(
                    user_message=user_msg,
                    system_prompt=NARRATOR_SYSTEM_PROMPT,
                    temperature=0.3,
                    max_tokens=256,
                )
                text = response.content.strip()
            except RuntimeError:
                # LLM unavailable — use template fallback
                text = self._template_narrate(recommendation)
                break

            # Validate grounding
            result = self._validator.validate(text, recommendation)
            if result.is_grounded:
                break

            logger.warning(
                "Grounding failed (attempt %d): ungrounded numbers %s",
                attempt + 1, result.ungrounded,
            )

            if attempt < self._max_retries:
                # Add grounding correction to prompt
                user_msg += (
                    f"\n\n⚠️ 上次输出包含未验证数字: {result.ungrounded}。"
                    f"请只使用输入数据中的数字。"
                )
            else:
                # Final fallback: template
                logger.warning("All grounding attempts failed, using template")
                text = self._template_narrate(recommendation)

        # P3-4: segment 话术适配（segment=None 时不做调整）
        if segment is not None and text is not None:
            text = self._adapter.adapt_style(text, segment)

        return text or self._template_narrate(recommendation)

    def _template_narrate(self, rec: dict, segment: Optional[str] = None) -> str:
        """Template-based fallback when LLM is unavailable or grounding fails."""
        recs = rec.get("recommendations", [])
        if not recs:
            return "附近没有找到合适的充电站。"

        top = recs[0]
        name = top.get("station_name", "充电站")
        hour = top.get("hour", 12)
        cost = top.get("cost_cny", 0)
        carbon = top.get("carbon_kg", 0)
        grade = top.get("grade", "B")
        period = top.get("period", "flat")

        period_cn = {"peak": "峰电", "flat": "平电", "valley": "谷电"}.get(period, period)

        parts = [f"推荐你{hour:02d}:00去{name}充电。"]
        parts.append(f"{period_cn}时段费用约¥{cost:.1f}，")
        parts.append(f"碳排{carbon:.1f}kg CO₂，碳信用{grade}级。")

        if len(recs) > 1:
            pareto_count = sum(1 for r in recs if r.get("is_pareto"))
            parts.append(f"共{len(recs)}个方案，其中{pareto_count}个为最优推荐。")

        text = "".join(parts)

        # P3-4: segment 话术适配
        if segment is not None:
            text = self._adapter.adapt_style(text, segment)

        return text

    def validate(self, text: str, source_data: Any) -> GroundingResult:
        """Public API for grounding validation."""
        return self._validator.validate(text, source_data)
