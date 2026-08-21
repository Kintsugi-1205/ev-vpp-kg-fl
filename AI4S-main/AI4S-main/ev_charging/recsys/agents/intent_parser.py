"""Multi-constraint intent parser — LLM Value Point #1.

Parses natural language charging requests into structured ChargingIntent
objects that the optimizer can consume. This is where the LLM provides
its first irreplaceable value: understanding complex, ambiguous, multi-
constraint user requests that no slot-filling NLU could handle.

Example inputs the parser handles:
  "明早跑长途，今晚充满，别太贵，绿电多点，家桩坏了"
  "下班顺路充个电，便宜点的，最好快充"
  "I need to charge before my meeting at 3pm, prefer green energy"
  "SOC只剩20%了急需充电，距离最近的站"

Usage:
    from ev_charging.recsys.agents.intent_parser import IntentParser

    parser = IntentParser(llm_client)
    intent = parser.parse("明早跑长途，今晚充满，别太贵")
    print(intent.charge_to, intent.deadline, intent.budget)
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field, asdict
from typing import Optional

from ev_charging.recsys.serving.llm_client import LLMClient, LLMResponse

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Intent Data Structure
# ---------------------------------------------------------------------------


@dataclass
class ChargingIntent:
    """Structured representation of a user's charging request.

    All fields are optional — the parser fills in what it can extract
    from the natural language input. Missing fields mean "no preference"
    or "use default".
    """

    # Core constraints
    charge_to: Optional[float] = None       # Target SOC % (0-100) or kWh
    charge_to_unit: str = "percent"          # "percent" or "kwh"
    deadline: Optional[str] = None           # e.g., "明早6点", "3pm", "2小时内"
    deadline_hour: Optional[int] = None      # Parsed hour (0-23) if extractable

    # Preferences
    budget: Optional[str] = None             # "便宜", "别太贵", "省钱的", "<=50元"
    budget_max_cny: Optional[float] = None   # Parsed max budget in CNY
    green_pref: Optional[str] = None         # "绿电多点", "低碳", "环保优先"
    green_pref_weight: float = 0.5           # 0.0 (cost-only) → 1.0 (carbon-only)

    # Speed / charger type
    speed_pref: Optional[str] = None         # "快充", "不急", "超充"
    charger_type: Optional[str] = None       # "slow", "fast", "ultra_fast"

    # Exclusions
    exclude: list[str] = field(default_factory=list)  # "家桩", "A站"

    # Location context
    location: Optional[dict] = None          # {"latitude": ..., "longitude": ...}
    route: Optional[str] = None              # "从家到公司", "去南京"

    # Temporal context
    time_context: Optional[str] = None       # "今晚", "下班后", "周末"
    preferred_hour: Optional[int] = None     # Parsed preferred hour (0-23)

    # Raw / meta
    raw_text: str = ""                       # Original user input
    confidence: float = 0.0                  # Parser confidence (0-1)
    context: dict = field(default_factory=dict)  # Extra context from conversation

    def to_optimizer_params(self) -> dict:
        """Convert intent to optimizer-compatible parameters (6-dim).

        Returns a dict that can be passed to rank_stations tool.
        """
        params = {}
        if self.preferred_hour is not None:
            params["preferred_hour"] = self.preferred_hour
            params["preferred_hours"] = [self.preferred_hour]
        if self.budget_max_cny is not None:
            params["budget_max_cny"] = self.budget_max_cny
        if self.charger_type:
            params["charger_type"] = self.charger_type
        # Emit cost_weight + carbon_weight when green or budget preference stated (D2)
        if self.green_pref is not None or self.budget is not None or self.green_pref_weight != 0.5:
            params["cost_weight"] = round(1.0 - self.green_pref_weight, 2)
            params["carbon_weight"] = round(self.green_pref_weight, 2)
        # Speed preference → availability weight
        if self.speed_pref is not None:
            if self.speed_pref in ("快充", "超充"):
                params["availability_weight"] = 0.3
            elif self.speed_pref == "不急":
                params["availability_weight"] = 0.1
        # Route context → distance weight
        if self.route is not None:
            params["distance_weight"] = 0.25
        if self.location:
            params["latitude"] = self.location.get("latitude")
            params["longitude"] = self.location.get("longitude")
        return params

    def to_dict(self) -> dict:
        """Full serialization."""
        return asdict(self)


# ---------------------------------------------------------------------------
# System Prompt
# ---------------------------------------------------------------------------

INTENT_PARSER_SYSTEM_PROMPT = """你是一个电动汽车充电意图解析助手。你的任务是将用户的自然语言充电请求解析为结构化的约束条件。

## 输出格式

你必须严格输出一个 JSON 对象，包含以下字段（不确定的字段设为 null）：

```json
{
  "charge_to": 数值或null,        // 目标充电量(SOC% 或 kWh)
  "charge_to_unit": "percent"或"kwh",
  "deadline": "截止时间原文"或null,
  "deadline_hour": 0-23整数或null, // 如果能从deadline中提取具体小时
  "budget": "费用偏好原文"或null,   // "便宜"、"别太贵"、"<=50元"
  "budget_max_cny": 数值或null,     // 如果能提取具体金额上限
  "green_pref": "绿色偏好原文"或null, // "绿电多点"、"低碳"、"环保"
  "green_pref_weight": 0.0-1.0,    // 0=纯省钱, 0.5=均衡, 1=纯低碳
  "speed_pref": "速度偏好原文"或null, // "快充"、"不急"、"超充"
  "charger_type": "slow"/"fast"/"ultra_fast"或null,
  "exclude": ["排除项1", ...],      // "家桩"、某个站名
  "route": "路线描述"或null,         // "从家到公司"、"去南京"
  "time_context": "时间上下文"或null, // "今晚"、"下班后"、"周末"
  "preferred_hour": 0-23整数或null,  // 如果能推断出具体充电时间
  "confidence": 0.0-1.0             // 你对解析结果的置信度
}
```

## 解析规则

1. **"充满"** → charge_to: 100, charge_to_unit: "percent"
2. **"充到80%"** → charge_to: 80, charge_to_unit: "percent"
3. **"充30度"** → charge_to: 30, charge_to_unit: "kwh"
4. **"明早6点出发"** → deadline: "明早6点", deadline_hour: 6
5. **"别太贵"、"便宜点"** → budget: "别太贵", green_pref_weight: 0.3 (偏省钱)
6. **"<=50元"** → budget: "<=50元", budget_max_cny: 50
7. **"绿电多点"、"低碳"** → green_pref: "绿电多点", green_pref_weight: 0.7 (偏低碳)
8. **"快充"** → speed_pref: "快充", charger_type: "fast"
9. **"超充"** → speed_pref: "超充", charger_type: "ultra_fast"
10. **"不急"** → speed_pref: "不急" (对charger_type无偏好)
11. **"家桩坏了"** → exclude: ["home_charger"]
12. **"今晚充电"** → time_context: "今晚", preferred_hour: 22
13. **"下班后"** → time_context: "下班后", preferred_hour: 18
14. **"凌晨"** → time_context: "凌晨", preferred_hour: 2
15. **"谷电时段"** → preferred_hour: 2, budget隐含

## 重要

- 只输出 JSON，不要其他文字
- 不确定的字段设为 null
- green_pref_weight 默认 0.5（均衡）
- 如果用户说"省钱优先"，green_pref_weight 设为 0.2-0.3
- 如果用户说"低碳优先"，green_pref_weight 设为 0.7-0.8
"""


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


class IntentParser:
    """Parse natural language charging requests into structured intents.

    Uses LLM to handle ambiguous, multi-constraint inputs that traditional
    NLU cannot process. The LLM extracts structured constraints; this class
    validates and normalizes the output.
    """

    def __init__(self, llm_client: Optional[LLMClient] = None):
        """Initialize intent parser.

        Args:
            llm_client: LLMClient instance. If None, creates default.
        """
        self._client = llm_client or LLMClient()

    def parse(self, user_text: str, context: Optional[dict] = None) -> ChargingIntent:
        """Parse a natural language charging request.

        Args:
            user_text: User's natural language input (Chinese or English)
            context: Optional conversation context (previous intents, location, etc.)

        Returns:
            ChargingIntent with extracted constraints
        """
        # Build user message with optional context
        user_msg = user_text
        if context:
            ctx_str = json.dumps(context, ensure_ascii=False)
            user_msg = f"[上下文: {ctx_str}]\n\n用户请求: {user_text}"

        # Call LLM
        try:
            response = self._client.chat(
                user_message=user_msg,
                system_prompt=INTENT_PARSER_SYSTEM_PROMPT,
                temperature=0.05,  # Low temperature for structured extraction
                max_tokens=512,
            )
        except RuntimeError as e:
            logger.error("LLM call failed: %s", e)
            return self._fallback_parse(user_text)

        # Parse LLM response
        return self._parse_llm_response(response.content, user_text, context)

    def _parse_llm_response(
        self, response_text: str, raw_text: str, context: Optional[dict]
    ) -> ChargingIntent:
        """Parse LLM's JSON response into ChargingIntent."""
        # Extract JSON from response (handle markdown code blocks)
        json_str = self._extract_json(response_text)

        try:
            data = json.loads(json_str)
        except json.JSONDecodeError:
            logger.warning("LLM returned invalid JSON, using fallback")
            return self._fallback_parse(raw_text)

        # Validate and normalize
        data = self._normalize(data)

        # Build intent
        intent = ChargingIntent(
            charge_to=data.get("charge_to"),
            charge_to_unit=data.get("charge_to_unit", "percent"),
            deadline=data.get("deadline"),
            deadline_hour=data.get("deadline_hour"),
            budget=data.get("budget"),
            budget_max_cny=data.get("budget_max_cny"),
            green_pref=data.get("green_pref"),
            green_pref_weight=float(data.get("green_pref_weight", 0.5)),
            speed_pref=data.get("speed_pref"),
            charger_type=data.get("charger_type"),
            exclude=data.get("exclude", []),
            location=context.get("location") if context else None,
            route=data.get("route"),
            time_context=data.get("time_context"),
            preferred_hour=data.get("preferred_hour"),
            raw_text=raw_text,
            confidence=float(data.get("confidence", 0.5)),
            context=context or {},
        )

        return intent

    def _extract_json(self, text: str) -> str:
        """Extract JSON string from LLM response (handles code blocks)."""
        # Try to find JSON in code blocks
        code_match = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', text, re.DOTALL)
        if code_match:
            return code_match.group(1).strip()

        # Try to find raw JSON object
        json_match = re.search(r'\{.*\}', text, re.DOTALL)
        if json_match:
            return json_match.group(0).strip()

        # Return as-is (will fail json.loads → fallback)
        return text.strip()

    def _normalize(self, data: dict) -> dict:
        """Validate and normalize extracted data."""
        # Clamp green_pref_weight to [0, 1]
        if "green_pref_weight" in data and data["green_pref_weight"] is not None:
            data["green_pref_weight"] = max(0.0, min(1.0, float(data["green_pref_weight"])))

        # Clamp preferred_hour to [0, 23]
        if "preferred_hour" in data and data["preferred_hour"] is not None:
            data["preferred_hour"] = max(0, min(23, int(data["preferred_hour"])))

        # Clamp deadline_hour to [0, 23]
        if "deadline_hour" in data and data["deadline_hour"] is not None:
            data["deadline_hour"] = max(0, min(23, int(data["deadline_hour"])))

        # Ensure exclude is a list
        if "exclude" in data and not isinstance(data["exclude"], list):
            data["exclude"] = [data["exclude"]] if data["exclude"] else []

        # Normalize charger_type
        valid_types = {"slow", "fast", "ultra_fast"}
        if data.get("charger_type") and data["charger_type"] not in valid_types:
            data["charger_type"] = None

        # Clamp confidence to [0, 1]
        if "confidence" in data and data["confidence"] is not None:
            data["confidence"] = max(0.0, min(1.0, float(data["confidence"])))

        return data

    def _fallback_parse(self, text: str) -> ChargingIntent:
        """Rule-based fallback when LLM is unavailable.

        Handles common patterns with keyword matching.
        """
        intent = ChargingIntent(raw_text=text)

        text_lower = text.lower()

        # Charge to
        if "充满" in text:
            intent.charge_to = 100.0
        elif "充到" in text or "充至" in text:
            match = re.search(r'充[到至]\s*(\d+)', text)
            if match:
                intent.charge_to = float(match.group(1))

        # Budget
        if any(k in text for k in ["便宜", "省钱", "别太贵", "实惠"]):
            intent.budget = "省钱优先"
            intent.green_pref_weight = 0.3
        elif any(k in text for k in ["<=", "不超过", "以内"]):
            match = re.search(r'(\d+)\s*[元块]', text)
            if match:
                intent.budget_max_cny = float(match.group(1))

        # Green preference
        if any(k in text for k in ["绿电", "低碳", "环保", "清洁"]):
            intent.green_pref = "低碳优先"
            intent.green_pref_weight = 0.7

        # Speed
        if "快充" in text:
            intent.speed_pref = "快充"
            intent.charger_type = "fast"
        elif "超充" in text:
            intent.speed_pref = "超充"
            intent.charger_type = "ultra_fast"
        elif "不急" in text:
            intent.speed_pref = "不急"

        # Time context
        if any(k in text for k in ["今晚", "晚上"]):
            intent.time_context = "今晚"
            intent.preferred_hour = 22
        elif "凌晨" in text:
            intent.time_context = "凌晨"
            intent.preferred_hour = 2
        elif any(k in text for k in ["下班", "傍晚"]):
            intent.time_context = "下班后"
            intent.preferred_hour = 18

        # Exclusions
        if any(k in text for k in ["家桩", "家里充"]):
            intent.exclude = ["home_charger"]

        # Deadline
        match = re.search(r'(\d+)\s*[点时]\s*(?:出发|走|前)', text)
        if match:
            intent.deadline_hour = int(match.group(1)) % 24

        intent.confidence = 0.5  # Lower confidence for rule-based
        return intent

    def parse_batch(self, texts: list[str]) -> list[ChargingIntent]:
        """Parse multiple user texts (for testing/benchmarking)."""
        return [self.parse(t) for t in texts]
