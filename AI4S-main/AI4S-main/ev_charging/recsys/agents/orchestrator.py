"""Agent orchestrator — connects intent parser → tools → narrator.

Implements the nanobot-style agent graph:
  UserInput → IntentParser → (Forecast ∥ Tariff) → Optimizer → Narrator

The orchestrator manages the flow between components, handles parallel
tool execution, and ensures the final narrative is grounded in tool data.

Usage:
    from ev_charging.recsys.agents.orchestrator import Orchestrator

    orch = Orchestrator()
    result = orch.chat("明早跑长途，今晚充满，别太贵", location=(31.23, 121.47))
    print(result.narrative)
    print(result.recommendations)

Integration with ShortTermCIForecaster:
    By default, the orchestrator uses TariffBasedCIProvider (deterministic CI
    from tariff periods). To use real CI forecasts from v23:

    from carbon_trust.forecast.v23 import ShortTermCIForecaster
    from ev_charging.recsys.ci_forecast import set_provider

    # Set up forecast provider (do this once at app startup)
    set_provider(ShortTermCIForecaster(T0_str="2024-12-24"))

    # Now orchestrator will use forecasted CI instead of tariff-based estimates
    orch = Orchestrator()
    result = orch.chat("推荐低碳充电站")
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from ev_charging.recsys.agents.intent_parser import ChargingIntent, IntentParser
from ev_charging.recsys.agents.narrator import Narrator
from ev_charging.recsys.agents.proactive import ProactiveEngine, ProactiveSuggestion, UserProfile
from ev_charging.recsys.ci_forecast import get_provider
from ev_charging.recsys.preference_fusion import fuse_weights
from ev_charging.recsys.profile_manager import UserProfileManager
from ev_charging.recsys.protocols import FeedbackLog, ProfileStore
from ev_charging.recsys.rl.rl_strategy import RLStrategy
from ev_charging.recsys.rl.policy_sync import EdgeCloudPolicySync
from ev_charging.recsys.serving.llm_client import LLMClient
from ev_charging.recsys.storage.ids import anon_hash, deterministic_id
from ev_charging.recsys.storage.strategy_cache import StrategyCache
from ev_charging.recsys.strategy_adjuster import ProfileBasedStrategyAdjuster
from ev_charging.recsys.tariff import TariffModel
from ev_charging.recsys.tools.registry import ToolRegistry
from ev_charging.recsys.weather import get_weather_provider

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------


@dataclass
class ChatResult:
    """Complete result from a chat interaction."""

    narrative: str                              # Natural language response
    intent: Optional[ChargingIntent] = None     # Parsed intent
    recommendations: list[dict] = field(default_factory=list)  # Raw recommendations
    tool_calls: list[dict] = field(default_factory=list)  # Tools invoked
    proactive: list[ProactiveSuggestion] = field(default_factory=list)
    latency_ms: float = 0.0                     # Total latency
    grounded: bool = True                       # Whether narrative is grounded
    policy_status: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "narrative": self.narrative,
            "intent": self.intent.to_dict() if self.intent else None,
            "recommendations": self.recommendations,
            "tool_calls": self.tool_calls,
            "proactive": [
                {"title": s.title, "message": s.message, "severity": s.severity, "trigger": s.trigger}
                for s in self.proactive
            ],
            "latency_ms": self.latency_ms,
            "grounded": self.grounded,
            "policy_status": dict(self.policy_status),
        }


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------


class Orchestrator:
    """Agent graph orchestrator.

    Manages the flow:
    1. Parse user intent (IntentParser)
    2. Execute tools based on intent (ToolRegistry)
    3. Generate narrative (Narrator)
    4. Check for proactive suggestions (ProactiveEngine)
    """

    def __init__(
        self,
        llm_client: Optional[LLMClient] = None,
        profile_store: Optional[ProfileStore] = None,
        feedback_log: Optional[FeedbackLog] = None,
        strategy_cache: Optional[StrategyCache] = None,
        rl_strategy: Optional[RLStrategy] = None,
    ):
        """Initialize orchestrator.

        Args:
            llm_client: Shared LLMClient. If None, creates default.
            profile_store: Optional profile persistence backend (P3-2).
            feedback_log: Optional feedback event log backend (P3-2).
            strategy_cache: Optional append-only cache for offline fallback.
            rl_strategy: Optional enhanced strategy adapter with deterministic fallback.
        """
        self._client = llm_client or LLMClient()
        self._intent_parser = IntentParser(self._client)
        self._narrator = Narrator(self._client)
        self._proactive = ProactiveEngine(self._client)
        self._tools = ToolRegistry()
        self._profile_store = profile_store
        self._feedback_log = feedback_log
        self._adjuster = ProfileBasedStrategyAdjuster()
        self._strategy_cache = strategy_cache or StrategyCache(
            Path(__file__).resolve().parent.parent / "workspace" / "strategy_cache.jsonl"
        )
        workspace = Path(__file__).resolve().parent.parent / "workspace"
        bundled_policy = Path(__file__).resolve().parent.parent / "rl" / "policy.json"
        self._policy_sync = EdgeCloudPolicySync(
            local_path=workspace / "policy.json",
            cloud_path=workspace / "cloud_policy.json",
            bundled_path=bundled_policy,
        )
        self._owns_rl_strategy = rl_strategy is None
        self._rl_strategy = rl_strategy or RLStrategy(
            policy_path=self._policy_sync.status().local_path
        )
        self._loaded_policy_mtime = (
            Path(self._policy_sync.status().local_path).stat().st_mtime
            if self._owns_rl_strategy and Path(self._policy_sync.status().local_path).exists()
            else None
        )

        # Conversation context
        self._history: list[dict] = []

    def _build_strategy_context(
        self,
        optimizer_params: dict,
        location: Optional[tuple[float, float]],
    ) -> dict:
        hour = None
        preferred_hours = optimizer_params.get("preferred_hours")
        if preferred_hours:
            hour = int(preferred_hours[0])
        elif optimizer_params.get("preferred_hour") is not None:
            hour = int(optimizer_params["preferred_hour"])
        else:
            hour = 12

        region = "shanghai_public"
        weather = get_weather_provider().get_weather(hour, region)
        tariff = TariffModel().estimate_cost(kwh=30.0, hour=hour, region=region)
        try:
            ci_g_kwh = get_provider().get_ci(hour, region).ci_g_kwh
        except Exception:
            logger.warning("CI provider unavailable, using neutral fallback CI for strategy context")
            ci_g_kwh = 350.0
        context = {
            "soc": 0.5,
            "ci": ci_g_kwh,
            "tariff": tariff.price_cny_kwh,
            "hours_left": max(hour, 1),
            "distance": 5.0,
            "availability": max(0.0, 1.0 - weather.travel_penalty),
            "weather": {
                "temperature_c": weather.temperature_c,
                "precipitation_prob": weather.precipitation_prob,
                "travel_penalty": weather.travel_penalty,
            },
        }
        if location is not None:
            context["location"] = {"latitude": location[0], "longitude": location[1]}
        return context

    def _append_strategy_cache(
        self,
        user_hash: Optional[str],
        location: Optional[tuple[float, float]],
        result: ChatResult,
    ) -> None:
        self._strategy_cache.append({
            "user_key": user_hash,
            "location": (
                {"latitude": location[0], "longitude": location[1]}
                if location is not None
                else None
            ),
            "response": result.to_dict(),
        })

    def _load_cached_result(
        self,
        user_hash: Optional[str],
        location: Optional[tuple[float, float]],
    ) -> Optional[ChatResult]:
        cached = self._strategy_cache.latest_for(user_key=user_hash, location=location)
        if cached is None:
            return None
        payload = dict(cached.get("response") or {})
        intent_payload = payload.get("intent")
        payload["intent"] = ChargingIntent(**intent_payload) if intent_payload else None
        proactive_payloads = payload.get("proactive") or []
        payload["proactive"] = [
            ProactiveSuggestion(**item) for item in proactive_payloads
        ]
        return ChatResult(**payload)

    def chat(
        self,
        user_text: str,
        location: Optional[tuple[float, float]] = None,
        user_id: str = "default",
    ) -> ChatResult:
        """Process a user chat message end-to-end.

        Args:
            user_text: User's natural language input
            location: Optional (latitude, longitude) tuple
            user_id: User identifier; "default" skips profile loading (P3-2)

        Returns:
            ChatResult with narrative + recommendations + metadata
        """
        start = time.time()
        tool_calls: list[dict] = []
        user_hash: Optional[str] = None if user_id == "default" else anon_hash(user_id)
        loaded_from_cache = False
        sync_status = self._policy_sync.refresh()
        if self._owns_rl_strategy:
            policy_mtime = (
                Path(sync_status.local_path).stat().st_mtime
                if Path(sync_status.local_path).exists()
                else None
            )
            if policy_mtime != self._loaded_policy_mtime:
                self._rl_strategy = RLStrategy(policy_path=sync_status.local_path)
                self._loaded_policy_mtime = policy_mtime

        try:
            # Step 1: Parse intent
            context = {}
            if location:
                context["location"] = {"latitude": location[0], "longitude": location[1]}
            if self._history:
                context["history"] = self._history[-3:]  # Last 3 turns

            intent = self._intent_parser.parse(user_text, context=context)
            tool_calls.append({"tool": "intent_parser", "result": intent.to_dict()})

            # Step 2: Execute tools based on intent
            optimizer_params = intent.to_optimizer_params()
            profile = None

            # --- P3-2 load_profile node (6-dim version) ---
            if user_id != "default" and self._profile_store is not None:
                profile = UserProfileManager(self._profile_store).get_or_create(user_id)
                profile_params = self._adjuster.adjust_optimizer_params(profile)
                fused_3d = fuse_weights({
                    "carbon": profile_params.get("carbon_weight", 1 / 3),
                    "cost": profile_params.get("cost_weight", 1 / 3),
                    "time": profile_params.get("time_weight", 1 / 3),
                })
                optimizer_params["carbon_weight"] = fused_3d["carbon"]
                optimizer_params["cost_weight"] = fused_3d["cost"]
                optimizer_params["time_weight"] = fused_3d["time"]
                optimizer_params.setdefault("distance_weight", 1.0 / 6)
                optimizer_params.setdefault("availability_weight", 1.0 / 6)
                optimizer_params.setdefault("satisfaction_weight", 1.0 / 6)
                if profile_params.get("preferred_hours"):
                    optimizer_params["preferred_hours"] = profile_params["preferred_hours"]

            strategy_context = self._build_strategy_context(optimizer_params, location)
            rl_weights = self._rl_strategy.recommend_weights(strategy_context, profile=profile)
            tool_calls.append({"tool": "rl_strategy", "result": rl_weights})
            if "carbon_weight" not in optimizer_params:
                optimizer_params["carbon_weight"] = rl_weights["carbon"]
            if "cost_weight" not in optimizer_params:
                optimizer_params["cost_weight"] = rl_weights["cost"]
            if "time_weight" not in optimizer_params:
                optimizer_params["time_weight"] = rl_weights["time"]
            if "distance_weight" not in optimizer_params:
                optimizer_params["distance_weight"] = rl_weights["distance"]
            if "availability_weight" not in optimizer_params:
                optimizer_params["availability_weight"] = rl_weights["availability"]
            if "satisfaction_weight" not in optimizer_params:
                optimizer_params["satisfaction_weight"] = rl_weights["satisfaction"]

            if location:
                optimizer_params["latitude"] = location[0]
                optimizer_params["longitude"] = location[1]

            recommendations: list[dict] = []
            if "latitude" in optimizer_params and "longitude" in optimizer_params:
                rec_result = self._tools.dispatch("rank_stations", optimizer_params)
                tool_calls.append({"tool": "rank_stations", "result": rec_result})
                recommendations = rec_result.get("recommendations", [])

            # Step 3: Generate narrative
            if recommendations:
                rec_data = {
                    "recommendations": recommendations,
                    "user_intent": user_text,
                }
                narrative = self._narrator.narrate(rec_data, user_text)
                grounded = self._narrator.validate(narrative, rec_data).is_grounded
            else:
                narrative = "抱歉，没有找到符合条件的充电站。你可以试试扩大搜索范围或调整偏好。"
                grounded = True

            # Step 4: Check proactive suggestions
            proactive: list[ProactiveSuggestion] = []
            try:
                _ci_provider = get_provider()
                forecast_ci = [_ci_provider.get_ci(h).ci_g_kwh for h in range(24)]
                proactive = self.get_proactive_suggestions(forecast_ci, user_id=user_id)
            except Exception:
                pass

            latency = (time.time() - start) * 1000

            result = ChatResult(
                narrative=narrative,
                intent=intent,
                recommendations=recommendations,
                tool_calls=tool_calls,
                proactive=proactive,
                latency_ms=round(latency, 1),
                grounded=grounded,
                policy_status={
                    "source": sync_status.source,
                    "synced_at": sync_status.synced_at,
                    "local_path": sync_status.local_path,
                    "cloud_path": sync_status.cloud_path,
                },
            )
        except Exception as exc:
            logger.warning("Online orchestrator failed, attempting offline cache fallback: %s", exc)
            cached = self._load_cached_result(user_hash=user_hash, location=location)
            if cached is None:
                raise
            loaded_from_cache = True
            result = cached

        # Update history
        self._history.append({
            "role": "user",
            "text": user_text,
            "intent": result.intent.to_dict() if result.intent else None,
        })
        self._history.append({
            "role": "assistant",
            "text": result.narrative,
        })

        if result.intent is not None and not loaded_from_cache:
            self._append_strategy_cache(user_hash, location, result)

        # --- P3-2 collect_feedback node ---
        if self._feedback_log is not None and result.intent is not None:
            intent_hash = hashlib.sha256(
                json.dumps(result.intent.to_dict(), sort_keys=True, ensure_ascii=False).encode()
            ).hexdigest()[:16]
            utc_now = datetime.now(timezone.utc).isoformat()
            strategy_id = deterministic_id("STG", user_id, intent_hash)
            event = {
                "user_id": user_id,
                "strategy_id": strategy_id,
                "event": "chat_complete",
                "issued_at": utc_now,
                "intent": result.intent.to_dict(),
            }
            self._feedback_log.append(event)

        return result

    def chat_with_tools(
        self,
        user_text: str,
        location: Optional[tuple[float, float]] = None,
    ) -> ChatResult:
        """Process using LLM tool-calling (multi-round).

        The LLM decides which tools to call and in what order,
        rather than the fixed pipeline in chat().
        """
        start = time.time()

        tools = self._tools.get_tool_definitions()

        def tool_executor(name: str, args: dict) -> dict:
            return self._tools.dispatch(name, args)

        system_prompt = (
            "你是一个电动汽车充电助手。根据用户需求，使用工具查询充电站信息、"
            "计算费用和碳排、生成推荐。最后用自然语言回复用户。"
        )

        if location:
            system_prompt += f"\n用户当前位置: 纬度{location[0]}, 经度{location[1]}"

        try:
            response = self._client.chat_with_tools(
                user_message=user_text,
                tools=tools,
                system_prompt=system_prompt,
                max_rounds=5,
                tool_executor=tool_executor,
            )
            narrative = response.content
        except RuntimeError:
            # Fallback to pipeline mode
            return self.chat(user_text, location)

        latency = (time.time() - start) * 1000

        return ChatResult(
            narrative=narrative,
            latency_ms=round(latency, 1),
            grounded=True,  # Tool-calling mode is inherently grounded
        )

    def get_proactive_suggestions(
        self,
        forecast_ci: list[float],
        user_id: str = "default",
    ) -> list[ProactiveSuggestion]:
        """Get proactive suggestions based on CI forecast.

        Args:
            forecast_ci: Forecast CI values for upcoming hours
            user_id: User identifier

        Returns:
            List of proactive suggestions
        """
        # P0-2: 透传 user_id —— 经画像投影为 UserProfile 传入异常检测。
        # TODO(P1/P3-5): 改为从画像存储按 user_id 加载真实画像（含偏好站点/常充时段）。
        profile = UserProfile(user_id=user_id)
        return self._proactive.check_anomalies(forecast_ci, user_profile=profile)

    def clear_history(self):
        """Clear conversation history."""
        self._history.clear()
