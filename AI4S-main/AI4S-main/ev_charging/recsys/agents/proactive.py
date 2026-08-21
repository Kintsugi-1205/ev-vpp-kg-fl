"""Proactive insight engine — LLM Value Point #3.

Monitors CI forecast anomalies and user behavior patterns to generate
proactive push notifications. This is the third irreplaceable LLM value:
creating information the user didn't ask for but would want to know.

Example triggers:
  - "你常去的A站明天碳强度预计飙升3倍（无风+高温→煤电高峰），建议今晚在B站充满"
  - "明天有强冷空气，风电将大幅增加。下午充电绿电占比可达90%+"
  - "你这周充电碳排比上周增加40%，主要是峰电时段充电导致的"

Usage:
    from ev_charging.recsys.agents.proactive import ProactiveEngine

    engine = ProactiveEngine(llm_client, user_history)
    suggestions = engine.check_anomalies(ci_forecast, user_profile)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from ev_charging.recsys.serving.llm_client import LLMClient

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------


@dataclass
class ProactiveSuggestion:
    """A proactive suggestion for the user."""

    title: str                          # Short title
    message: str                        # Full message text
    trigger: str                        # What triggered this suggestion
    severity: str = "info"              # "info" | "warning" | "opportunity"
    recommended_action: str = ""        # What the user should do
    data: dict = field(default_factory=dict)  # Supporting data
    created_at: str = ""

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()


@dataclass
class UserProfile:
    """ProactiveEngine 所需的画像投影视图（非权威画像）。

    P1-2 收敛后：权威画像是 recsys/profile.py 的 BaseProfile。本结构由
    ``BaseProfile.to_proactive_profile`` 投影产出，仅含主动洞察所需字段，
    不再独立维护画像状态。
    """

    user_id: str
    preferred_stations: list[str] = field(default_factory=list)  # station_ids
    typical_charge_hours: list[int] = field(default_factory=list)  # 0-23
    avg_weekly_kwh: float = 0.0
    avg_weekly_carbon_kg: float = 0.0
    last_charge_at: Optional[str] = None  # ISO timestamp


# ---------------------------------------------------------------------------
# Anomaly Detection
# ---------------------------------------------------------------------------


class AnomalyDetector:
    """Detect anomalies in CI forecast data.

    Simple statistical anomaly detection: if the forecast CI deviates
    significantly from the historical pattern for that time of day,
    flag it as an anomaly.
    """

    def __init__(self, threshold_sigma: float = 2.0):
        """Initialize detector.

        Args:
            threshold_sigma: Number of standard deviations for anomaly threshold
        """
        self._threshold = threshold_sigma

    def detect(
        self,
        forecast_ci: list[float],
        historical_mean: float = 350.0,
        historical_std: float = 100.0,
    ) -> list[dict]:
        """Detect anomalies in CI forecast.

        Args:
            forecast_ci: List of forecast CI values (g/kWh) for upcoming hours
            historical_mean: Historical mean CI for this time period
            historical_std: Historical std CI

        Returns:
            List of anomaly dicts: {hour_offset, ci, deviation, direction}
        """
        anomalies: list[dict] = []
        for i, ci in enumerate(forecast_ci):
            if historical_std > 0:
                z_score = (ci - historical_mean) / historical_std
            else:
                z_score = 0.0

            if abs(z_score) >= self._threshold:
                direction = "high" if z_score > 0 else "low"
                anomalies.append({
                    "hour_offset": i,
                    "ci_g_kwh": ci,
                    "deviation_sigma": round(z_score, 2),
                    "direction": direction,
                })

        return anomalies


# ---------------------------------------------------------------------------
# Proactive Engine
# ---------------------------------------------------------------------------


PROACTIVE_SYSTEM_PROMPT = """你是一个电动汽车充电智能提醒助手。根据碳强度异常检测和用户充电习惯，生成主动推送提醒。

## 输出规则

1. 简洁明了，1-2句话
2. 说明发生了什么（异常/机会）
3. 建议用户怎么做
4. 使用用户的语言（中文）
5. 不要编造数字，只使用输入数据中的数字

## 示例

输入: CI异常 — 明天14:00碳强度预计520g/kWh，是平时的2.5倍。用户通常在18:00充电。
输出: ⚠️ 明天下午碳强度预计飙升到520g/kWh（平时2.5倍），煤电高峰。建议改到凌晨充电，碳排可减少70%。

输入: CI低谷 — 明天凌晨2:00碳强度仅120g/kWh，风电充裕。用户上次充电是3天前。
输出: 🌿 明天凌晨风电充足，碳强度仅120g/kWh（A级绿电）。如果车需要充电，这是本周最佳时机。
"""


class ProactiveEngine:
    """Generate proactive charging suggestions.

    Monitors CI forecast anomalies and user patterns to create
    push-worthy insights the user didn't ask for.
    """

    def __init__(
        self,
        llm_client: Optional[LLMClient] = None,
        anomaly_threshold: float = 2.0,
    ):
        """Initialize proactive engine.

        Args:
            llm_client: LLMClient instance
            anomaly_threshold: Sigma threshold for anomaly detection
        """
        self._client = llm_client or LLMClient()
        self._detector = AnomalyDetector(threshold_sigma=anomaly_threshold)

    def check_anomalies(
        self,
        forecast_ci: list[float],
        user_profile: Optional[UserProfile] = None,
        historical_mean: float = 350.0,
        historical_std: float = 100.0,
    ) -> list[ProactiveSuggestion]:
        """Check for CI anomalies and generate suggestions.

        Args:
            forecast_ci: Forecast CI values for upcoming hours
            user_profile: User's charging profile
            historical_mean: Historical mean CI
            historical_std: Historical std CI

        Returns:
            List of proactive suggestions
        """
        anomalies = self._detector.detect(
            forecast_ci, historical_mean, historical_std
        )

        if not anomalies:
            return []

        suggestions: list[ProactiveSuggestion] = []

        for anomaly in anomalies:
            suggestion = self._generate_suggestion(anomaly, user_profile)
            if suggestion:
                suggestions.append(suggestion)

        return suggestions

    def _generate_suggestion(
        self,
        anomaly: dict,
        user_profile: Optional[UserProfile],
    ) -> Optional[ProactiveSuggestion]:
        """Generate a single suggestion for an anomaly."""
        hour_offset = anomaly["hour_offset"]
        ci = anomaly["ci_g_kwh"]
        direction = anomaly["direction"]
        deviation = anomaly["deviation_sigma"]

        # Build context for LLM
        import json
        context = {
            "anomaly": anomaly,
            "user_profile": {
                "preferred_stations": user_profile.preferred_stations if user_profile else [],
                "typical_charge_hours": user_profile.typical_charge_hours if user_profile else [],
                "last_charge_at": user_profile.last_charge_at if user_profile else None,
            },
        }
        context_json = json.dumps(context, ensure_ascii=False)

        # Try LLM
        try:
            response = self._client.chat(
                user_message=f"CI异常数据: {context_json}\n请生成一条主动推送提醒。",
                system_prompt=PROACTIVE_SYSTEM_PROMPT,
                temperature=0.3,
                max_tokens=128,
            )
            message = response.content.strip()
        except RuntimeError:
            # Fallback to template
            message = self._template_message(anomaly)

        severity = "warning" if direction == "high" else "opportunity"
        trigger = f"ci_anomaly_{direction}_h{hour_offset}"

        if direction == "high":
            title = "⚠️ 碳强度异常预警"
            action = "建议调整充电时间到低碳时段"
        else:
            title = "🌿 低碳充电好时机"
            action = "建议在此时段充电以获得最佳碳信用"

        return ProactiveSuggestion(
            title=title,
            message=message,
            trigger=trigger,
            severity=severity,
            recommended_action=action,
            data=anomaly,
        )

    def _template_message(self, anomaly: dict) -> str:
        """Template fallback for when LLM is unavailable."""
        ci = anomaly["ci_g_kwh"]
        direction = anomaly["direction"]
        hour = anomaly["hour_offset"]
        deviation = anomaly["deviation_sigma"]

        if direction == "high":
            return (
                f"⚠️ 预计{hour}小时后碳强度将达到{ci:.0f}g/kWh"
                f"（偏高{deviation:.1f}倍标准差），建议避开此时段充电。"
            )
        else:
            return (
                f"🌿 预计{hour}小时后碳强度仅{ci:.0f}g/kWh"
                f"（偏低{deviation:.1f}倍标准差），是充电的好时机。"
            )

    def check_user_patterns(
        self,
        user_profile: UserProfile,
        current_ci: float = 350.0,
    ) -> list[ProactiveSuggestion]:
        """Check user patterns for proactive suggestions.

        E.g., user hasn't charged in a while, or their typical charge
        time coincides with high CI.
        """
        suggestions: list[ProactiveSuggestion] = []

        # Pattern: user typically charges during peak hours
        peak_hours = {18, 19, 20, 21}
        if user_profile.typical_charge_hours:
            peak_overlap = set(user_profile.typical_charge_hours) & peak_hours
            if peak_overlap and current_ci > 400:
                suggestions.append(ProactiveSuggestion(
                    title="💡 充电时间优化建议",
                    message=(
                        f"你通常在{list(peak_overlap)[0]}:00充电，"
                        f"但当前碳强度较高({current_ci:.0f}g/kWh)。"
                        f"考虑改到凌晨谷电时段，碳排可减少约60%。"
                    ),
                    trigger="pattern_peak_hour_high_ci",
                    severity="info",
                    recommended_action="尝试凌晨2:00-5:00充电",
                ))

        return suggestions
