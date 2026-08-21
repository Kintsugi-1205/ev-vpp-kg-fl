"""Tool registry for LLM function calling.

Defines JSON-schema tool definitions for each Layer-1 capability and
provides a dispatch mechanism for the LLM to invoke them.

Tools exposed:
  - estimate_cost: Calculate charging cost from tariff model
  - find_nearby_stations: Find charging stations near a location
  - rank_stations: Multi-objective optimization of station+hour candidates
  - get_ci_forecast: Get carbon intensity forecast (placeholder for forecast agent)
  - grade_episode: Grade a charging episode's carbon credit
  - verify_receipt: Verify a calculation receipt's integrity

Usage:
    from ev_charging.recsys.tools.registry import ToolRegistry

    registry = ToolRegistry()

    # Get tool definitions for LLM
    tools = registry.get_tool_definitions()

    # Dispatch a tool call
    result = registry.dispatch("estimate_cost", {"kwh": 30, "hour": 2})
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from ev_charging.recsys.optimizer import CandidatePlan, ChargingOptimizer
from ev_charging.recsys.station import (
    SHANGHAI_DEMO_STATIONS,
    Station,
    UserLocation,
    find_nearby,
)
from ev_charging.recsys.tariff import TariffModel
from ev_charging.recsys.ci_forecast import get_provider
from ev_charging.recsys.weather import get_weather_provider

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Tool Definition Schema
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolDefinition:
    """A single tool definition with JSON schema."""

    name: str
    description: str
    parameters: dict  # JSON schema for parameters
    handler: Callable[..., Any]

    def to_openai_schema(self) -> dict:
        """Convert to OpenAI function-calling format."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


# ---------------------------------------------------------------------------
# Tool Handlers
# ---------------------------------------------------------------------------


def _handle_estimate_cost(args: dict) -> dict:
    """Calculate charging cost."""
    kwh = args.get("kwh", 30.0)
    hour = args.get("hour", 12)
    region = args.get("region", "shanghai_public")

    tariff = TariffModel()
    result = tariff.estimate_cost(kwh=kwh, hour=hour, region=region)

    return {
        "cost_cny": result.cost_cny,
        "price_cny_kwh": result.price_cny_kwh,
        "period": result.period,
        "region": result.region,
        "kwh": result.kwh,
    }


def _handle_find_nearby_stations(args: dict) -> dict:
    """Find nearby charging stations."""
    lat = args.get("latitude", 31.2304)
    lon = args.get("longitude", 121.4737)
    max_radius = args.get("max_radius_km", 10.0)
    available_only = args.get("available_only", True)

    user = UserLocation(latitude=lat, longitude=lon)
    nearby = find_nearby(
        SHANGHAI_DEMO_STATIONS,
        user,
        max_radius_km=max_radius,
        available_only=available_only,
    )

    stations = []
    for sw in nearby:
        s = sw.station
        stations.append({
            "station_id": s.station_id,
            "name": s.name,
            "distance_km": sw.distance_km,
            "latitude": s.latitude,
            "longitude": s.longitude,
            "charger_type": s.charger_type,
            "rated_power_kw": s.rated_power_kw,
            "region": s.region,
            "amenities": list(s.amenities),
        })

    return {
        "stations": stations,
        "total": len(stations),
        "query_location": {"latitude": lat, "longitude": lon},
    }


def _handle_rank_stations(args: dict) -> dict:
    """Rank station+hour candidates by 6-dim unified scoring."""
    lat = args.get("latitude", 31.2304)
    lon = args.get("longitude", 121.4737)
    kwh = args.get("kwh", 30.0)
    max_radius = args.get("max_radius_km", 10.0)

    # BUG FIX #1: Accept ALL weight params, not just cost_weight
    cost_weight = args.get("cost_weight")
    carbon_weight = args.get("carbon_weight")
    time_weight = args.get("time_weight")
    distance_weight = args.get("distance_weight")
    availability_weight = args.get("availability_weight")
    satisfaction_weight = args.get("satisfaction_weight")

    # BUG FIX #1: Accept preferred_hours (plural list), not just preferred_hour
    preferred_hours = args.get("preferred_hours")
    preferred_hour = args.get("preferred_hour")
    if preferred_hours is None and preferred_hour is not None:
        preferred_hours = [preferred_hour]

    # Find nearby stations
    user = UserLocation(latitude=lat, longitude=lon)
    nearby = find_nearby(
        SHANGHAI_DEMO_STATIONS, user,
        max_radius_km=max_radius, available_only=True,
    )

    if not nearby:
        return {"error": "No stations found within radius", "recommendations": []}

    # Build candidate plans via CI provider
    ci_provider = get_provider()
    tariff = TariffModel()

    plans = []
    hours = preferred_hours if preferred_hours else [2, 8, 12, 14, 19, 22]
    for sw in nearby:
        s = sw.station
        for hour in hours:
            reading = ci_provider.get_ci(hour, s.region)
            weather = get_weather_provider().get_weather(hour, s.region)
            plans.append(CandidatePlan(
                station=s, hour=hour, kwh=kwh,
                ci_g_kwh=reading.ci_g_kwh, green_ratio=reading.green_ratio,
                distance_km=sw.distance_km,
                preferred_hours=tuple(preferred_hours or ()),
                wait_min=round(weather.travel_penalty * 20),
            ))

    # Build weight dict for UnifiedScorer (only set explicitly provided dims)
    weights = {}
    if cost_weight is not None:
        weights["cost"] = cost_weight
    if carbon_weight is not None:
        weights["carbon"] = carbon_weight
    if time_weight is not None:
        weights["time"] = time_weight
    if distance_weight is not None:
        weights["distance"] = distance_weight
    if availability_weight is not None:
        weights["availability"] = availability_weight
    if satisfaction_weight is not None:
        weights["satisfaction"] = satisfaction_weight

    # Use unified scorer when any weights are provided
    from ev_charging.recsys.scoring import UnifiedScorer
    scorer = UnifiedScorer(
        tariff=tariff,
        ci_provider=ci_provider,
        weights=weights if weights else None,
        max_radius_km=max_radius,
        preferred_hours=preferred_hours,
    )

    optimizer = ChargingOptimizer(
        tariff=tariff,
        scorer=scorer,
        preferred_hours=preferred_hours,
    )
    result = optimizer.rank(plans)

    recommendations = []
    for i, r in enumerate(result.ranked[:10]):  # Top 10
        rec = {
            "rank": i + 1,
            "station_id": r.station.station_id,
            "station_name": r.station.name,
            "hour": r.hour,
            "period": r.period,
            "cost_cny": r.cost_cny,
            "carbon_kg": r.carbon_kg,
            "green_ratio": r.green_ratio,
            "grade": r.grade,
            "score": r.score,
            "is_pareto": r.is_pareto,
            "distance_km": r.distance_km,
        }
        if r.score_breakdown:
            rec["score_breakdown"] = r.score_breakdown
        recommendations.append(rec)

    return {
        "recommendations": recommendations,
        "total_candidates": result.total_candidates,
        "pareto_count": len(result.pareto_front),
        "config": result.config,
    }


def _handle_get_ci_forecast(args: dict) -> dict:
    """Get carbon intensity forecast for a given hour and region."""
    hour = args.get("hour", 12)
    region = args.get("region", "shanghai_public")

    reading = get_provider().get_ci(hour, region)
    return {
        "hour": reading.hour,
        "region": reading.region,
        "period": reading.period,
        "ci_g_kwh": reading.ci_g_kwh,
        "green_ratio": reading.green_ratio,
    }


def _handle_grade_episode(args: dict) -> dict:
    """Grade a charging episode's carbon credit."""
    ci_g_kwh = args.get("ci_g_kwh", 350.0)
    baseline_ci = args.get("baseline_ci", 400.0)

    ratio = ci_g_kwh / baseline_ci if baseline_ci > 0 else 1.0
    if ratio < 0.6:
        grade = "A"
        factor = 1.0
    elif ratio < 0.9:
        grade = "B"
        factor = 0.7
    else:
        grade = "C"
        factor = 0.3

    return {
        "ci_g_kwh": ci_g_kwh,
        "baseline_ci": baseline_ci,
        "ratio": round(ratio, 3),
        "grade": grade,
        "factor": factor,
    }


def _handle_verify_receipt(args: dict) -> dict:
    """Verify a calculation receipt (placeholder).

    In production, this calls trust/verify.py.
    """
    receipt_id = args.get("receipt_id", "")

    if not receipt_id:
        return {"error": "receipt_id is required", "verified": False}

    # Placeholder: accept any receipt starting with "REC-"
    if receipt_id.startswith("REC-"):
        return {
            "receipt_id": receipt_id,
            "verified": True,
            "message": "Receipt format valid (placeholder — production uses trust/verify.py)",
        }
    else:
        return {
            "receipt_id": receipt_id,
            "verified": False,
            "message": "Invalid receipt format",
        }


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


class ToolRegistry:
    """Registry of all available tools for LLM function calling.

    Provides:
    - get_tool_definitions(): JSON-schema tool list for LLM
    - dispatch(name, args): Execute a tool by name
    - list_tools(): List available tool names
    """

    def __init__(self):
        """Initialize registry with all available tools."""
        self._tools: dict[str, ToolDefinition] = {}
        self._register_all()

    def _register_all(self):
        """Register all tool definitions."""
        self._register(ToolDefinition(
            name="estimate_cost",
            description="计算指定充电量、时间和区域的充电费用。返回费用(元)、单价、时段类型(峰/平/谷)。",
            parameters={
                "type": "object",
                "properties": {
                    "kwh": {
                        "type": "number",
                        "description": "充电量(kWh)",
                        "minimum": 0,
                    },
                    "hour": {
                        "type": "integer",
                        "description": "充电开始时间(0-23小时)",
                        "minimum": 0,
                        "maximum": 23,
                    },
                    "region": {
                        "type": "string",
                        "description": "电价区域(默认 shanghai_public)",
                        "default": "shanghai_public",
                    },
                },
                "required": ["kwh", "hour"],
            },
            handler=_handle_estimate_cost,
        ))

        self._register(ToolDefinition(
            name="find_nearby_stations",
            description="查找指定位置附近的充电站。返回站点列表(含距离、功率、类型)。",
            parameters={
                "type": "object",
                "properties": {
                    "latitude": {
                        "type": "number",
                        "description": "用户纬度(WGS84)",
                    },
                    "longitude": {
                        "type": "number",
                        "description": "用户经度(WGS84)",
                    },
                    "max_radius_km": {
                        "type": "number",
                        "description": "最大搜索半径(km, 默认10)",
                        "default": 10.0,
                    },
                    "available_only": {
                        "type": "boolean",
                        "description": "是否只返回可用站点(默认true)",
                        "default": True,
                    },
                },
                "required": ["latitude", "longitude"],
            },
            handler=_handle_find_nearby_stations,
        ))

        self._register(ToolDefinition(
            name="rank_stations",
            description="对附近充电站进行6维多目标排名(碳排+费用+距离+可用性+时间+满意度)。返回按综合得分排序的推荐列表,标注Pareto最优。",
            parameters={
                "type": "object",
                "properties": {
                    "latitude": {
                        "type": "number",
                        "description": "用户纬度",
                    },
                    "longitude": {
                        "type": "number",
                        "description": "用户经度",
                    },
                    "kwh": {
                        "type": "number",
                        "description": "充电量(kWh, 默认30)",
                        "default": 30.0,
                    },
                    "cost_weight": {
                        "type": ["number", "null"],
                        "description": "费用权重(0-1)",
                    },
                    "carbon_weight": {
                        "type": ["number", "null"],
                        "description": "碳排权重(0-1)",
                    },
                    "time_weight": {
                        "type": ["number", "null"],
                        "description": "时间偏好权重(0-1)",
                    },
                    "distance_weight": {
                        "type": ["number", "null"],
                        "description": "距离权重(0-1)",
                    },
                    "availability_weight": {
                        "type": ["number", "null"],
                        "description": "可用性权重(0-1)",
                    },
                    "satisfaction_weight": {
                        "type": ["number", "null"],
                        "description": "满意度权重(0-1)",
                    },
                    "preferred_hours": {
                        "type": ["array", "null"],
                        "items": {"type": "integer", "minimum": 0, "maximum": 23},
                        "description": "偏好充电时间列表(0-23)",
                    },
                    "preferred_hour": {
                        "type": ["integer", "null"],
                        "description": "指定充电时间(向后兼容,优先使用preferred_hours)",
                    },
                    "max_radius_km": {
                        "type": "number",
                        "description": "最大搜索半径(km, 默认10)",
                        "default": 10.0,
                    },
                },
                "required": ["latitude", "longitude"],
            },
            handler=_handle_rank_stations,
        ))

        self._register(ToolDefinition(
            name="get_ci_forecast",
            description="获取指定时间和区域的碳强度预报(gCO2/kWh)和绿电占比。",
            parameters={
                "type": "object",
                "properties": {
                    "hour": {
                        "type": "integer",
                        "description": "查询时间(0-23小时)",
                        "minimum": 0,
                        "maximum": 23,
                    },
                    "region": {
                        "type": "string",
                        "description": "区域(默认 shanghai_public)",
                        "default": "shanghai_public",
                    },
                },
                "required": ["hour"],
            },
            handler=_handle_get_ci_forecast,
        ))

        self._register(ToolDefinition(
            name="grade_episode",
            description="对充电 episode 进行碳信用分级(A/B/C)。A=显著减排, B=一般减排, C=无明显减排。",
            parameters={
                "type": "object",
                "properties": {
                    "ci_g_kwh": {
                        "type": "number",
                        "description": "充电碳强度(gCO2/kWh, 消费侧)",
                    },
                    "baseline_ci": {
                        "type": "number",
                        "description": "基线碳强度(gCO2/kWh, 默认400)",
                        "default": 400.0,
                    },
                },
                "required": ["ci_g_kwh"],
            },
            handler=_handle_grade_episode,
        ))

        self._register(ToolDefinition(
            name="verify_receipt",
            description="验证计算回执的完整性和真实性。输入 receipt_id, 返回验证结果。",
            parameters={
                "type": "object",
                "properties": {
                    "receipt_id": {
                        "type": "string",
                        "description": "回执ID(格式: REC-YYYYMMDDHHMMSS-hash)",
                    },
                },
                "required": ["receipt_id"],
            },
            handler=_handle_verify_receipt,
        ))

    def _register(self, tool: ToolDefinition):
        """Register a single tool."""
        self._tools[tool.name] = tool

    def get_tool_definitions(self) -> list[dict]:
        """Get all tool definitions in OpenAI function-calling format.

        Returns:
            List of tool definition dicts for LLM tools parameter
        """
        return [t.to_openai_schema() for t in self._tools.values()]

    def list_tools(self) -> list[str]:
        """List all available tool names."""
        return list(self._tools.keys())

    def dispatch(self, name: str, arguments: dict) -> dict:
        """Dispatch a tool call by name.

        Args:
            name: Tool name
            arguments: Tool arguments dict

        Returns:
            Tool execution result as dict

        Raises:
            ValueError: If tool name is not found
        """
        if name not in self._tools:
            raise ValueError(
                f"Unknown tool: '{name}'. Available: {self.list_tools()}"
            )

        tool = self._tools[name]
        try:
            result = tool.handler(arguments)
            logger.info("Tool '%s' executed successfully", name)
            return result
        except Exception as e:
            logger.error("Tool '%s' failed: %s", name, e)
            return {"error": str(e), "tool": name}

    def dispatch_json(self, name: str, arguments_json: str) -> str:
        """Dispatch a tool call with JSON string arguments.

        Convenience method for LLM tool calling (args come as JSON string).

        Args:
            name: Tool name
            arguments_json: JSON string of arguments

        Returns:
            JSON string of result
        """
        try:
            args = json.loads(arguments_json)
        except json.JSONDecodeError as e:
            return json.dumps({"error": f"Invalid JSON: {e}"})

        result = self.dispatch(name, args)
        return json.dumps(result, ensure_ascii=False)
