"""AR navigation payload contract.

Defines the structured JSON contract for AR navigation data that
the recommendation engine emits. The actual AR rendering is a
client-side concern — this module only defines the data format.

Usage:
    from ev_charging.recsys.modal.ar_payload import build_ar_payload

    payload = build_ar_payload(
        recommendation=top_rec,
        user_location=(31.23, 121.47),
    )
    # Send payload to AR client for rendering
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional


@dataclass
class ARStationMarker:
    """AR marker for a charging station."""

    station_id: str
    name: str
    latitude: float
    longitude: float
    distance_km: float
    charger_type: str
    rated_power_kw: float
    cost_cny: float
    carbon_kg: float
    grade: str
    is_recommended: bool = False


@dataclass
class ARRoutePolyline:
    """Route polyline from user to recommended station."""

    points: list[dict] = field(default_factory=list)  # [{"lat": ..., "lng": ...}, ...]
    color: str = "#4CAF50"  # Green for recommended
    width: float = 4.0


@dataclass
class ARHudText:
    """Heads-up display text overlay."""

    primary: str = ""        # e.g., "推荐: 黄浦南京路充电站"
    secondary: str = ""      # e.g., "0.5km · ¥9.75 · A级碳信用"
    detail: str = ""         # e.g., "谷电时段 · 绿电85%"


@dataclass
class ARPayload:
    """Complete AR navigation payload.

    This is the structured data that the recommendation engine emits.
    An AR client (mobile app, HUD, etc.) renders this into visual overlays.
    """

    # User position
    user_latitude: float
    user_longitude: float

    # Recommended station (primary target)
    target_station: Optional[ARStationMarker] = None

    # Route to target
    route: Optional[ARRoutePolyline] = None

    # HUD overlay text
    hud: ARHudText = field(default_factory=ARHudText)

    # Alternative stations (shown as secondary markers)
    alternatives: list[ARStationMarker] = field(default_factory=list)

    # Savings summary
    save_cny: float = 0.0
    save_co2_kg: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize to JSON-compatible dict."""
        return asdict(self)


def _normalize_point(p) -> Optional[dict]:
    """把 ``[lat, lng]`` 或 ``{"lat","lng"}`` 统一为 ``{"lat","lng"}``；非法返回 None。"""
    if isinstance(p, dict) and "lat" in p and "lng" in p:
        try:
            return {"lat": float(p["lat"]), "lng": float(p["lng"])}
        except (TypeError, ValueError):
            return None
    if isinstance(p, (list, tuple)) and len(p) >= 2:
        try:
            return {"lat": float(p[0]), "lng": float(p[1])}
        except (TypeError, ValueError):
            return None
    return None


def build_ar_payload(
    recommendation: dict,
    user_location: tuple[float, float],
    alternatives: Optional[list[dict]] = None,
    route_polyline: Optional[list] = None,
) -> ARPayload:
    """Build AR payload from recommendation data.

    Args:
        recommendation: Top recommendation from optimizer
        user_location: (latitude, longitude) tuple
        alternatives: Optional list of alternative recommendations

    Returns:
        ARPayload ready for serialization
    """
    # Build target station marker
    target = ARStationMarker(
        station_id=recommendation.get("station_id", ""),
        name=recommendation.get("station_name", ""),
        latitude=recommendation.get("latitude", 0.0),
        longitude=recommendation.get("longitude", 0.0),
        distance_km=recommendation.get("distance_km", 0.0),
        charger_type=recommendation.get("charger_type", "fast"),
        rated_power_kw=recommendation.get("rated_power_kw", 60.0),
        cost_cny=recommendation.get("cost_cny", 0.0),
        carbon_kg=recommendation.get("carbon_kg", 0.0),
        grade=recommendation.get("grade", "B"),
        is_recommended=True,
    )

    # 优先用外部真实路网 polyline；缺失时回退用户↔站点两点直线
    pts = [
        pt for pt in (_normalize_point(p) for p in (route_polyline or []))
        if pt is not None
    ]
    if pts:
        route = ARRoutePolyline(points=pts)
    else:
        route = ARRoutePolyline(
            points=[
                {"lat": user_location[0], "lng": user_location[1]},
                {"lat": target.latitude, "lng": target.longitude},
            ]
        )

    # Build HUD text
    period_cn = {"peak": "峰电", "flat": "平电", "valley": "谷电"}.get(
        recommendation.get("period", "flat"), recommendation.get("period", "")
    )
    hud = ARHudText(
        primary=f"推荐: {target.name}",
        secondary=f"{target.distance_km:.1f}km · ¥{target.cost_cny:.1f} · {target.grade}级碳信用",
        detail=f"{period_cn}时段 · 绿电{recommendation.get('green_ratio', 0)*100:.0f}%",
    )

    # Build alternative markers
    alt_markers: list[ARStationMarker] = []
    if alternatives:
        for alt in alternatives[:5]:  # Max 5 alternatives
            alt_markers.append(ARStationMarker(
                station_id=alt.get("station_id", ""),
                name=alt.get("station_name", ""),
                latitude=alt.get("latitude", 0.0),
                longitude=alt.get("longitude", 0.0),
                distance_km=alt.get("distance_km", 0.0),
                charger_type=alt.get("charger_type", "fast"),
                rated_power_kw=alt.get("rated_power_kw", 60.0),
                cost_cny=alt.get("cost_cny", 0.0),
                carbon_kg=alt.get("carbon_kg", 0.0),
                grade=alt.get("grade", "B"),
                is_recommended=False,
            ))

    # Calculate savings vs worst alternative
    save_cny = 0.0
    save_co2 = 0.0
    if alt_markers:
        worst_cost = max(a.cost_cny for a in alt_markers) if alt_markers else 0
        worst_carbon = max(a.carbon_kg for a in alt_markers) if alt_markers else 0
        save_cny = max(0, worst_cost - target.cost_cny)
        save_co2 = max(0, worst_carbon - target.carbon_kg)

    return ARPayload(
        user_latitude=user_location[0],
        user_longitude=user_location[1],
        target_station=target,
        route=route,
        hud=hud,
        alternatives=alt_markers,
        save_cny=round(save_cny, 2),
        save_co2_kg=round(save_co2, 2),
    )
