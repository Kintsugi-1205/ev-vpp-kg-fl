"""OpenAI 兼容 mock sglang 服务器（macOS 开发降级方案）。

macOS 无 CUDA，无法运行 `sglang.launch_server`。本模块提供一个协议兼容的
轻量替身，覆盖 AI4S 全链路联调所需的三个端点：

  - GET  /health              — 健康检查（与 sglang 一致返回 200）
  - GET  /v1/models           — 模型列表
  - POST /v1/chat/completions — 聊天补全（规则化中文回复 + 工具调用直通）

工具调用直通规则（确定性，无随机）：
  1. 请求带 tools 且对话中尚无 tool 角色消息 → 依据用户消息与工具
     name/description 的关键词重合度选出最佳工具，返回 tool_calls；
  2. 对话中已有 tool 结果 → 将工具 JSON 输出总结为中文回复；
  3. 无 tools → 充电/导航类提问先走 TripPlanner 出行决策（续航评估 →
     目的地充电/应急补电路径规划），再调用 ev_charging.recsys 个性化
     推荐引擎（UnifiedScorer 六维评分 + ChargingOptimizer 多目标排序）
     生成充电站卡片；其余先按关键词表匹配规则化中文回复，未命中时
     透传给外部 OpenAI 兼容大模型（需配置环境变量，见下），未配置
     或调用失败则退回固定兜底文案。

闲聊透传与文案润色环境变量（可选，不配置则保持纯离线 mock 行为：
充电类回复直接使用引擎模板文案，闲聊退回固定兜底）：
    MOCK_LLM_BASE_URL  OpenAI 兼容端点，如 https://dashscope.aliyuncs.com/compatible-mode/v1
    MOCK_LLM_API_KEY   API 密钥
    MOCK_LLM_MODEL     模型名（默认 qwen-plus）
    MOCK_LLM_TIMEOUT_S 超时秒数（默认 30）

用法：
    python scripts/mock_sglang_server.py [--port 30000]

    # 或程序化（测试用）
    from scripts.mock_sglang_server import create_app
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI
from pydantic import BaseModel, Field

# 直接以 `python scripts/mock_sglang_server.py` 启动时 sys.path[0] 是 scripts/，
# 需补仓库根目录才能导入 ev_charging / carbon_trust 离线积木
_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from carbon_trust.credit.grading import grade_credit_ci_based  # noqa: E402
from carbon_trust.credit.points.conversion import carbon_to_points  # noqa: E402
from carbon_trust.engine.realtime_engine import account_from_telemetry  # noqa: E402
from ev_charging.recsys.ci_forecast import get_provider  # noqa: E402
from ev_charging.recsys.optimizer import CandidatePlan, ChargingOptimizer  # noqa: E402
from ev_charging.recsys.policy_rules import PolicyRuleEngine, RuleHit  # noqa: E402
from ev_charging.recsys.scoring import UnifiedScorer  # noqa: E402
from ev_charging.recsys.station import (  # noqa: E402
    SHANGHAI_DEMO_STATIONS,
    Station,
    UserLocation,
    find_nearby,
    haversine_km,
)
from ev_charging.recsys.tariff import TariffModel  # noqa: E402
from ev_charging.recsys.trip_planner import (  # noqa: E402
    AVG_SPEED_KMH,
    REACH_SOC_TOLERANCE,
    ROAD_DETOUR_FACTOR,
    TripPlanner,
)

MOCK_MODEL_ID = "mock/Qwen3.5-9B"

logger = logging.getLogger("mock_sglang")

# 闲聊透传：未命中任何规则时转发给外部 OpenAI 兼容 LLM（不配置则禁用）
_LLM_BASE_URL = os.environ.get("MOCK_LLM_BASE_URL", "").rstrip("/")
_LLM_API_KEY = os.environ.get("MOCK_LLM_API_KEY", "")
_LLM_MODEL = os.environ.get("MOCK_LLM_MODEL", "qwen-plus")
_LLM_TIMEOUT_S = float(os.environ.get("MOCK_LLM_TIMEOUT_S", "30"))

_LLM_SYSTEM_PROMPT = (
    "你是 AI4S 充电助手，可以自然地回答用户的任何日常问题（天气、闲聊、常识等），"
    "回答简洁友好。若用户提到充电站推荐、碳排放核算或碳积分查询，"
    "可提醒对方直接描述出行/充电需求，系统会调用个性化推荐引擎处理。"
)

_LLM_POLISH_PROMPT = (
    "你是电动车充电助手。下面是本地推荐引擎计算好的回复底稿，其中数字、站名、"
    "价格、时段等事实全部准确。请把它改写成重点清晰、简洁自然的中文回复："
    "结论先行，可调整语序措辞、删减冗余，但不得修改或编造任何数字、站名、"
    "价格与时段事实，不得新增底稿中没有的比较或结论（如哪个方案更贵/更省），"
    "不要添加寒暄和免责声明，不要使用代码块。直接输出正文。"
)

# ---------------------------------------------------------------------------
# 充电站卡片动态生成（确定性：同输入 → 同输出，无时间/随机因素）
# ---------------------------------------------------------------------------

# 与 api/trip_api.py 对齐的核算基线，保证卡片积分预估 ≈ 导航结束后实际结算：
# 积分核算用场景均值（额外性原则），煤电基线仅供文案展示
_SCENARIO_BASELINE_G_PER_KWH = 570.0
_COAL_BASELINE_G_PER_KWH = 793.4
_DEFAULT_ENERGY_KWH = 30.0  # 对齐 TripCompleteRequest.energy_kwh 默认值

# 地图周边站展示范围：锚点附近未入选卡片的站以小绿点弱化展示，
# 限定半径与数量避免地图标记过载
_NEARBY_MAP_RADIUS_KM = 5.0
_NEARBY_MAP_LIMIT = 30

# 上海地标 → 坐标（离线解析用户输入中的出发地/目的地，长词优先匹配）
_LANDMARKS: dict[str, tuple[float, float]] = {
    "浦东机场": (31.1443, 121.8083),
    "虹桥机场": (31.1979, 121.3363),
    "虹桥枢纽": (31.1979, 121.3363),
    "人民广场": (31.2304, 121.4737),
    "世纪公园": (31.2150, 121.5440),
    "陆家嘴": (31.2363, 121.5015),
    "南京路": (31.2350, 121.4730),
    "静安寺": (31.2230, 121.4470),
    "徐家汇": (31.1886, 121.4365),
    "漕河泾": (31.1700, 121.4000),
    "迪士尼": (31.1440, 121.6570),
    "外滩": (31.2336, 121.4906),
    "虹桥": (31.1979, 121.3363),
    "浦东": (31.2211, 121.5300),
    "徐汇": (31.1886, 121.4365),
    "静安": (31.2288, 121.4480),
    "黄浦": (31.2317, 121.4846),
    "闵行": (31.1129, 121.3812),
}
_CITY_CENTER = (31.2304, 121.4737)  # 无地名时默认人民广场

_CHARGER_TAG = {"slow": "慢充", "fast": "快充", "ultra_fast": "超充"}
_PERIOD_CN = {"valley": "谷电", "flat": "平电", "peak": "峰电"}


def _now_hour() -> int:
    """当前整点小时（独立函数便于测试 monkeypatch 固定，同一小时内确定性）。"""
    return time.localtime().tm_hour

# 个性化推荐引擎依赖（全离线确定性：分时电价表 + 分时 CI 查表）
_TARIFF = TariffModel()
_CI_PROVIDER = get_provider()
# VirtualPowerGrid 政策规则库（vendor 自 policy_rule_handoff 投影包）
_POLICY_ENGINE = PolicyRuleEngine(tariff=_TARIFF)
# 卡片政策标签（policy_id → 短标签），只透出排序调分类命中
_POLICY_TAG = {
    "W07M02_RULE_0081": "政策·谷电优先",
    "W07M02_RULE_0083": "政策·低碳加权",
    "W07M02_RULE_0094": "政策·绿电消纳",
}
# 站点数据源：默认演示站集（离线确定性）；EV_STATION_SOURCE=live 时接高德真实站点
_STATION_SOURCE = os.environ.get("EV_STATION_SOURCE", "demo").lower()
# 高德周边搜索半径上限 50km，单锚点盖不住上海全域 → 多锚点合并去重
_LIVE_FETCH_ANCHORS = (
    ("shanghai_center", 31.2304, 121.4737),
    ("shanghai_pvg", 31.1443, 121.8083),
    ("shanghai_disney", 31.1440, 121.6570),
)


def _load_stations() -> tuple[Station, ...]:
    """加载推荐/规划共用的站点集。

    live 模式走 fetch_stations（高德 POI → OCM → 24h 本地缓存），多锚点
    合并去重后转为冻结 Station；取数失败或为空时回退演示站集保证可用。
    """
    if _STATION_SOURCE != "live":
        return tuple(SHANGHAI_DEMO_STATIONS)
    try:
        from ev_charging.recsys.station_bridge import live_dict_to_station
        from ev_charging.stations.charging_stations import fetch_stations

        merged: dict[str, Station] = {}
        for region, lat, lon in _LIVE_FETCH_ANCHORS:
            for d in fetch_stations(
                region=region, lat=lat, lon=lon, radius_km=50.0, max_results=100
            ):
                sid = str(d.get("id", ""))
                # 换电站等按站名推断为 0 kW，Station 构造会拒绝，转换前先过滤
                if not sid or sid in merged or d.get("max_power_kw", 60.0) <= 0:
                    continue
                merged[sid] = live_dict_to_station(d)
        if merged:
            stations = tuple(sorted(merged.values(), key=lambda s: s.station_id))
            logger.info("已加载 %d 个真实站点（amap/ocm/缓存）", len(stations))
            return stations
        logger.warning("live 站点源为空 — 回退演示站集")
    except Exception as e:  # noqa: BLE001
        logger.warning("live 站点加载失败：%s — 回退演示站集", e)
    return tuple(SHANGHAI_DEMO_STATIONS)


_STATIONS = _load_stations()


def _fetch_local_stations(lat: float, lon: float, radius_km: float = 5.0) -> list[Station]:
    """按用户位置动态取周边真实站点（高德 POI，24h 缓存），弥补固定锚点覆盖不足。

    固定锚点（市中心/浦东/迪士尼）只盖上海局部；用户在五角场、徐汇南等未覆盖
    区域时，按其坐标补取一轮周边 POI（region 用坐标派生键，命中 24h 本地缓存）。
    无 AMAP_API_KEY 或取数失败时返回空列表（降级为仅用固定锚点集）。
    """
    if not os.environ.get("AMAP_API_KEY"):
        return []
    try:
        from ev_charging.recsys.station_bridge import live_dict_to_station
        from ev_charging.stations.charging_stations import fetch_stations

        out: list[Station] = []
        for d in fetch_stations(
            region=f"usr_{lat:.4f}_{lon:.4f}",
            lat=lat,
            lon=lon,
            radius_km=min(radius_km, 50.0),
            max_results=50,
        ):
            sid = str(d.get("id", ""))
            if not sid or d.get("max_power_kw", 60.0) <= 0:
                continue
            try:
                out.append(live_dict_to_station(d))
            except Exception:  # noqa: BLE001
                continue
        return out
    except Exception:  # noqa: BLE001
        return []
# EV 出行决策器：续航评估 + 充电时机决策树 + 应急补电路径规划（Dijkstra）
_TRIP_PLANNER = TripPlanner(
    stations=_STATIONS,
    tariff=_TARIFF,
    ci_provider=_CI_PROVIDER,
    policy=_POLICY_ENGINE,
)
_ROUTE_OBJ_CN = {
    "fewest_stops": "最少充电次数",
    "fastest": "最短总时间",
    "cheapest": "最低总成本",
}
# 候选充电时段，对齐 api/recommend.py 的离线候选小时集合
_CANDIDATE_HOURS = (2, 8, 12, 14, 19, 22)
# 六维默认权重，对齐 config/recsys.yaml 的 scoring.weights
_BASE_WEIGHTS = {
    "carbon": 0.20,
    "cost": 0.20,
    "distance": 0.15,
    "availability": 0.15,
    "time": 0.15,
    "satisfaction": 0.15,
}


def _simulate_session(station_name: str, energy_kwh: float, hour: int) -> dict:
    """与 api/trip_api._simulate_session 同源的确定性会话模拟。

    实现策略：先生成"模拟 telemetry"（ci_mean / ci_low / ci_high / green_ratio），
    再调 ``carbon_trust.engine.realtime_engine.account_from_telemetry`` 走单一
    真实源核算。这样 mock 与 trip_api 共用同一套数学（saved_kg / ci_low /
    ci_high 字段口径），避免双份副本漂移。

    时段基准取分时 CI 查表（谷电低碳、峰电高碳），站级偏移用站名 hash
    播种；同站同时段 → 同结果。卡片上的碳积分预估必须与导航结束后
    /api/trip/complete 的结算走同一套参数。
    """
    base = _CI_PROVIDER.get_ci(hour, "shanghai_public")
    seed = int(hashlib.sha256(station_name.encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    ci_mean = base.ci_g_kwh + rng.random() * 230.0  # 时段基准 + 站级偏移 0-230
    ci_half = 25.0 + rng.random() * 40.0
    green_ratio = round(
        min(0.95, max(0.05, base.green_ratio + (rng.random() - 0.5) * 0.2)), 2
    )

    # 构造模拟 telemetry（与 _account_session 分发器走真实 LCA 路径需要的字段同形）
    telemetry = {
        "ci_mean": ci_mean,
        "ci_low": ci_mean - ci_half,
        "ci_high": ci_mean + ci_half,
        "green_ratio": green_ratio,
    }
    return account_from_telemetry(
        station=station_name,
        energy_kwh=energy_kwh,
        telemetry=telemetry,
        scenario_baseline_g_per_kwh=_SCENARIO_BASELINE_G_PER_KWH,
        coal_baseline_g_per_kwh=_COAL_BASELINE_G_PER_KWH,
    )


def _estimate_grade_points(
    station_name: str,
    kwh: float = _DEFAULT_ENERGY_KWH,
    hour: Optional[int] = None,
) -> tuple[str, int]:
    """复用 grading + conversion 正式管线预估本次充电的碳等级与碳积分。

    等级由站级会话 CI 对照场景基准评出（与 /api/trip/complete 结算同源），
    随站点与充电时段双维分化：谷电时段整体降碳升级、峰电反之；
    积分随实际补电量线性变化。hour 缺省取当前整点。
    """
    session = _simulate_session(
        station_name, kwh, hour if hour is not None else _now_hour()
    )
    graded = grade_credit_ci_based(
        saved_kg=session["saved_kg"],
        mc_ci_low=session["ci_low"],
        mc_ci_high=session["ci_high"],
        # 评级与积分同用场景均值基线（对齐 trip_api 结算口径）
        coal_baseline_intensity=_SCENARIO_BASELINE_G_PER_KWH,
        grading_baseline=_SCENARIO_BASELINE_G_PER_KWH,
    )
    return graded.grade, carbon_to_points(graded.credited_kg, graded.grade)


def _estimate_points(
    station_name: str,
    kwh: float = _DEFAULT_ENERGY_KWH,
    hour: Optional[int] = None,
) -> int:
    """预估本次充电可得碳积分（与碳等级同源，见 _estimate_grade_points）。"""
    return _estimate_grade_points(station_name, kwh, hour)[1]


def _best_future_points(
    station_name: str, kwh: float, from_hour: int
) -> tuple[int, int]:
    """未来 24h 内碳积分最高的开充时段（绿电引导），返回 (整点, 积分)。

    分时 CI 查表下谷电时段 CI 最低 → 同电量减排最多 → 积分最高；逐小时
    扫描复用积分正式管线保证口径同源，并列取最早时段（先到先充）。
    """
    best_hour, best_points = from_hour, -1
    for offset in range(1, 25):
        hour = (from_hour + offset) % 24
        pts = _estimate_points(station_name, kwh, hour)
        if pts > best_points:
            best_hour, best_points = hour, pts
    return best_hour, best_points


def _personalized_weights(user_text: str) -> tuple[dict[str, float], str]:
    """从用户话术推导个性化六维权重（UnifiedScorer 会自动归一化）。"""
    weights = dict(_BASE_WEIGHTS)
    focus: list[str] = []
    if any(k in user_text for k in ("便宜", "省钱", "实惠", "经济")):
        weights["cost"] = 0.45
        focus.append("省钱")
    if any(k in user_text for k in ("低碳", "绿电", "环保", "减排")):
        weights["carbon"] = 0.45
        focus.append("低碳")
    if any(k in user_text for k in ("赶时间", "着急", "就近", "最近")):
        weights["distance"] = 0.40
        focus.append("就近")
    return weights, "、".join(focus)


def _build_plans(
    station_distances: list[tuple[Station, float]], kwh: float
) -> list[CandidatePlan]:
    """每站 × 候选时段展开为 CandidatePlan，CI/绿电占比取自正式 CI provider。"""
    plans: list[CandidatePlan] = []
    for st, dist_km in station_distances:
        for hour in _CANDIDATE_HOURS:
            ci = _CI_PROVIDER.get_ci(hour, st.region)
            plans.append(
                CandidatePlan(
                    station=st,
                    hour=hour,
                    kwh=kwh,
                    ci_g_kwh=ci.ci_g_kwh,
                    green_ratio=ci.green_ratio,
                    distance_km=max(0.1, round(dist_km, 1)),
                )
            )
    return plans


def _rank_plans(
    plans: list[CandidatePlan],
    weights: dict[str, float],
    soc: Optional[int] = None,
) -> tuple[list[tuple[Any, list[RuleHit]]], list[RuleHit]]:
    """正式推荐引擎 + VirtualPowerGrid 政策规则库三段管线：

    ① HARD 规则候选过滤（eligibility_checks / hard_constraints）
    ② UnifiedScorer 六维评分 + ChargingOptimizer 多目标排序
    ③ SOFT 规则调分重排（reward_terms，谷电优先/低碳加权/绿电消纳）

    Returns:
        ([(RankedPlan, 该计划软规则命中)], 硬规则排除命中)
    """
    kept, hard_hits = _POLICY_ENGINE.filter_plans(plans, soc=soc)
    if not kept:  # 极端场景全被排除时回退原候选，保证有卡片可出
        kept, hard_hits = list(plans), []
    scorer = UnifiedScorer(tariff=_TARIFF, ci_provider=_CI_PROVIDER, weights=weights)
    optimizer = ChargingOptimizer(tariff=_TARIFF, scorer=scorer)
    ranked = optimizer.rank(kept).ranked
    adjusted = _POLICY_ENGINE.adjust_ranked(ranked)
    return [(r, hits) for r, _adj, hits in adjusted], hard_hits


# 高德地理编码：硬编码 _LANDMARKS 之外的任意地名 → 精确坐标（复用 skill 的 30 天缓存）
try:
    from ev_charging.skills.nanobot_ev_recommend import _resolve_location as _geocode_place
except Exception:  # noqa: BLE001  无 AMAP key / 导入失败时降级为市中心
    _geocode_place = None


def _extract_place_name(text: str) -> Optional[str]:
    """从「在/到/去/往 X 附近/周边」或「X 附近」提取地名 X，供高德地理编码。"""
    for pat in (
        r"[在从到去往]\s*([一-龥A-Za-z0-9·]{2,15}?)\s*(?:附近|周边|充电|推荐|站|的)",
        r"([一-龥A-Za-z0-9·]{2,15}?)\s*(?:附近|周边)",
    ):
        m = re.search(pat, text)
        if m:
            place = m.group(1).strip()
            if place and place not in ("推荐", "附近", "充电"):
                return place
    return None


def _parse_trip_context(user_text: str):
    """解析（出发地, 目的地, 锚点地名, 纬度, 经度, 电量%, 快慢充偏好）。

    出发地/目的地供 TripPlanner 续航评估与应急路径规划；
    锚点优先级：目的地（到/去X）> 出发地（从/在X）> 文中任意地名 > 市中心。
    """
    keys = sorted(_LANDMARKS, key=len, reverse=True)
    dest = origin = anywhere = None
    for k in keys:
        kp = re.escape(k)
        # 介词与地名间允许夹少量修饰词（如「到上海迪士尼」的「上海」）
        if dest is None and re.search(rf"[到去往].{{0,4}}?{kp}", user_text):
            dest = k
        if origin is None and re.search(rf"[从在].{{0,4}}?{kp}", user_text):
            origin = k
        # 无介词的「X到Y」句式（如「浦东机场到迪士尼」）：地名后紧跟到/去/往
        if origin is None and re.search(rf"{kp}\s*[到去往]", user_text):
            origin = k
        if anywhere is None and k in user_text:
            anywhere = k
    # 优先用「提取的完整地名 + 高德 POI」（通用、精确；避免 _LANDMARKS 短词如"徐汇"
    # 子串劫持"华东理工大学徐汇校区"）；提取不到再用 _LANDMARKS origin/dest 兜底
    place = _extract_place_name(user_text)
    coord = _geocode_place(place) if (place and _geocode_place) else None
    anchor = dest or origin or anywhere
    if place and coord:
        anchor, lat, lon = place, coord[0], coord[1]
    elif anchor:
        lat, lon = _LANDMARKS.get(anchor, _CITY_CENTER)
    else:
        lat, lon = _CITY_CENTER

    soc = None
    m = re.search(r"电量[^0-9]{0,4}(\d{1,3})", user_text) or re.search(
        r"(\d{1,3})\s*%", user_text
    )
    if m and 0 < int(m.group(1)) <= 100:
        soc = int(m.group(1))

    pref = None
    if "超充" in user_text:
        pref = "ultra_fast"
    elif "快充" in user_text or "赶时间" in user_text or "着急" in user_text:
        pref = "fast"
    elif "慢充" in user_text:
        # 「便宜」不再强制慢充：省钱诉求交给推荐引擎的 cost 权重表达
        pref = "slow"
    return origin, dest, anchor, lat, lon, soc, pref


def _trip_decision(
    origin: str, dest: str, soc: int
) -> tuple[
    str, str, str, dict[str, int], dict[str, dict],
    Optional[int], Optional[float], Optional[str],
]:
    """TripPlanner 决策树 → (模式, 续航评估文案, 路径方案文案, 补电站顺序,
    补电站明细, 预计到达整点, 目的地充满所需电量, 目的地充电站 id)。

    目的地本身设有充电站且当前电量足以直达该站 → destination_charging 直达方案：
    即便电量不足以抵达目的地锚点，只要够开到该站即完成行程、到站充至满电、
    无需应急中途补电（如迪士尼申迪P4、静安寺充电站），dest_station_id 非空
    电量充足但目的地无充电站 → destination_charging（直达目的地后就近充电，
    附预计到达时间与到站充满所需电量，供按到达时段给电价/碳效建议）
    电量不足且目的地无可直达充电站 → enroute_charging（Dijkstra 应急补电路径，
    多目标备选方案，到达整点返回 None，立即充电按当前时段计价）
    """
    o_lat, o_lon = _LANDMARKS[origin]
    d_lat, d_lon = _LANDMARKS[dest]
    trip = _TRIP_PLANNER.assess(o_lat, o_lon, d_lat, d_lon, soc)
    v = _TRIP_PLANNER.vehicle
    # 目的地本身设有充电站且够电直达该站 → 直达目的地充电站充至满电（用户诉求：
    # 目的地设站时可直接开到目的地充满、可能无需中途补电）。此判定先于续航可行性：
    # 电量不足以抵达目的地锚点、但够开到目的地充电站时，仍属「直达目的地」而非应急
    dest_route = (
        _TRIP_PLANNER.plan_destination_charge(
            o_lat, o_lon, d_lat, d_lon, soc, target_soc=100.0,
        )
        if trip.dest_station_id
        else None
    )
    if dest_route is not None:
        st0 = dest_route.stops[0]
        drive_min = st0.leg_km / AVG_SPEED_KMH * 60.0
        arrive_abs = _now_hour() * 60 + int(round(drive_min))
        arrive_hour, arrive_minute = (arrive_abs // 60) % 24, arrive_abs % 60
        dest_fill_kwh = st0.charge_kwh
        # 电量充足与「不足以直达锚点但够到站」两种情形文案区分，均归入目的地充电
        soc_txt = (
            "电量充足"
            if trip.feasible
            else "电量虽不足以直达目的地、但够开到该站"
        )
        trip_txt = (
            f"续航评估：{origin}→{dest} 约 {trip.trip_km:.0f} 公里，电量 {soc}% 续航约"
            f" {trip.range_km:.0f} 公里，{soc_txt} → 目的地充电模式："
            f"{dest}设有充电站「{st0.station.name}」，直达到站即充至满电"
            f"（车程约 {drive_min:.0f} 分钟，"
            f"预计 {arrive_hour:02d}:{arrive_minute:02d} 前后到达，"
            f"到站电量约 {st0.arrival_soc:.0f}%，充满需补约 {dest_fill_kwh:.0f}kWh，"
            f"无需中途补电）。\n\n"
        )
        return (
            "destination_charging", trip_txt, "", {}, {}, arrive_hour, dest_fill_kwh,
            st0.station.station_id,
        )
    if trip.feasible:
        drive_min = trip.trip_km / AVG_SPEED_KMH * 60.0
        arrive_abs = _now_hour() * 60 + int(round(drive_min))
        arrive_hour, arrive_minute = (arrive_abs // 60) % 24, arrive_abs % 60
        # 目的地无充电站但电量可直达 → 到目的地附近就近充电，按「到站充满」估算补电量
        arrival_soc = max(0.0, soc - v.soc_delta(trip.trip_km))
        dest_fill_kwh = round((100.0 - arrival_soc) / 100.0 * v.battery_kwh, 1)
        trip_txt = (
            f"续航评估：{origin}→{dest} 约 {trip.trip_km:.0f} 公里，电量 {soc}% 续航约"
            f" {trip.range_km:.0f} 公里，电量充足 → 目的地充电模式："
            f"直达{dest}后就近充电（车程约 {drive_min:.0f} 分钟，"
            f"预计 {arrive_hour:02d}:{arrive_minute:02d} 前后到达，"
            f"到达时电量约 {arrival_soc:.0f}%，充满需补约 {dest_fill_kwh:.0f}kWh）。\n\n"
        )
        return (
            "destination_charging", trip_txt, "", {}, {}, arrive_hour, dest_fill_kwh, None,
        )

    trip_txt = (
        f"续航评估：{origin}→{dest} 约 {trip.trip_km:.0f} 公里，电量 {soc}% 仅够约"
        f" {trip.range_km:.0f} 公里（缺口约 {max(0.0, -trip.margin_km):.0f} 公里），"
        f"电量不足 → 已启动应急充电规划。\n\n"
    )
    # 应急补电立即执行 → 按当前时段计价，与卡片电价口径一致（避免路径费用用平段、卡片用峰电）
    routes = _TRIP_PLANNER.plan_routes(
        o_lat, o_lon, d_lat, d_lon, soc, charge_hour=_now_hour()
    )
    stop_order: dict[str, int] = {}
    # 每站补电明细：真实补电量/费用 + 所属方案的目标/全程时间/总补电费/驻车标记，
    # 供卡片整合展示便于跨方案比较成本效益；首个包含该站的方案胜出
    stop_meta: dict[str, dict] = {}
    lines: list[str] = []
    park_note = ""
    for i, opt in enumerate(routes):
        labels = "/".join(_ROUTE_OBJ_CN[o] for o in opt.objectives)
        chain = " → ".join(
            [origin]
            + [
                f"{s.station.name}（补{s.charge_kwh:.0f}kWh/约{s.wait_min + s.charge_min:.0f}分钟）"
                for s in opt.stops
            ]
            + [dest]
        )
        park_txt = (
            f"（末站即{dest}停车场，到站充电即完成行程）" if opt.dest_park else ""
        )
        lines.append(
            f"· 方案{i + 1}（{labels}）：{chain}，"
            f"全程约 {opt.total_min:.0f} 分钟，补电费约 {opt.total_cost_cny:.0f} 元{park_txt}"
        )
        if opt.dest_park and not park_note:
            park_note = (
                f"\n💡 方案{i + 1}末站「{opt.stops[-1].station.name}」即{dest}停车场"
                f"（私家车仅可停至此），到站充电即完成行程，无需额外绕行补电，推荐优先选择。"
            )
        for s in opt.stops:
            stop_order.setdefault(s.station.station_id, len(stop_order))
            stop_meta.setdefault(
                s.station.station_id,
                {
                    "kwh": s.charge_kwh,
                    "cost": s.cost_cny,
                    "plan_no": i + 1,
                    "labels": labels,
                    "total_min": opt.total_min,
                    "total_cost": opt.total_cost_cny,
                    "dest_park": opt.dest_park
                    and s.station.station_id == opt.stops[-1].station.station_id,
                },
            )
    warn_txt = (
        "\n⚠️ 已动用安全电量余量，请立即出发前往首个补电站。"
        if any(opt.used_reserve for opt in routes)
        else ""
    )
    route_txt = (
        "应急补电路径方案：\n" + "\n".join(lines) + park_note + warn_txt + "\n\n"
        if lines
        else ""
    )
    return trip.mode, trip_txt, route_txt, stop_order, stop_meta, None, None, None


def _station_cards_reply(user_text: str) -> str:
    """EV 出行智能决策 + 个性化推荐引擎生成充电站卡片（```ev-stations```）。

    决策树（TripPlanner）：
      有出发地+目的地+电量 → 续航评估：
        电量充足 → 目的地充电模式（候选圈定在目的地附近）
        电量不足 → 应急充电规划（Dijkstra 路径，沿途补电站置顶）
      无完整行程上下文 → 按锚点地名就近推荐（原行为）
    排序仍走 UnifiedScorer + ChargingOptimizer + 政策调分三段管线。
    """
    origin, dest, anchor, lat, lon, soc, pref = _parse_trip_context(user_text)
    trip_mode, trip_txt, route_txt = "", "", ""
    stop_order: dict[str, int] = {}
    stop_meta: dict[str, dict] = {}
    arrive_hour: Optional[int] = None
    dest_fill_kwh: Optional[float] = None
    dest_station_id: Optional[str] = None
    if origin and dest and origin != dest and soc is not None:
        (
            trip_mode, trip_txt, route_txt, stop_order, stop_meta,
            arrive_hour, dest_fill_kwh, dest_station_id,
        ) = _trip_decision(origin, dest, soc)
        if trip_mode == "destination_charging":
            anchor, (lat, lon) = dest, _LANDMARKS[dest]
        else:
            anchor, (lat, lon) = origin, _LANDMARKS[origin]

    # 固定锚点预加载集 + 按用户位置动态补取周边站，保证任意地点都有就近候选；
    # 按坐标(约11m)去重，合并同 POI 的 1区/2区 等重复
    _pool: dict[tuple[float, float], Station] = {}
    for _st in list(_STATIONS) + _fetch_local_stations(lat, lon):
        _pool.setdefault((round(_st.latitude, 4), round(_st.longitude, 4)), _st)
    nearby = find_nearby(
        tuple(_pool.values()), UserLocation(lat, lon), max_radius_km=1000.0
    )
    weights, focus = _personalized_weights(user_text)
    ranked, _hard_hits = _rank_plans(
        _build_plans([(x.station, x.distance_km) for x in nearby], _DEFAULT_ENERGY_KWH),
        weights,
        soc=soc,
    )

    def _match_pref(st: Station) -> bool:
        if pref == "slow":
            return st.charger_type == "slow"
        if pref in ("fast", "ultra_fast"):
            return st.charger_type in ("fast", "ultra_fast")
        return True

    # 按站去重取最优时段；应急模式先收路径补电站，目的地设站时先收该目的地充电站，
    # 再收偏好桩型，不足 4 张补其余
    priority_ids = set(stop_order)
    if dest_station_id:
        priority_ids.add(dest_station_id)

    # 目的地模式：判断当前电量能否从起点直达该站（到站 SOC ≥ 安全余量−临界容差）。
    # 用于补位卡优先展示「真能开到」的站，避免把续航够不到的目的地站也当正常卡片推。
    dest_reach_mode = (
        trip_mode == "destination_charging"
        and origin in _LANDMARKS
        and soc is not None
    )
    _veh = _TRIP_PLANNER.vehicle
    _olat, _olon = _LANDMARKS[origin] if dest_reach_mode else (0.0, 0.0)

    def _reachable(st: Station) -> bool:
        if not dest_reach_mode:
            return True
        km = haversine_km(_olat, _olon, st.latitude, st.longitude) * ROAD_DETOUR_FACTOR
        arrival = round(soc - _veh.soc_delta(km), 1)
        return arrival >= _veh.reserve_soc - REACH_SOC_TOLERANCE

    rounds: list = []
    if priority_ids:
        rounds.append(lambda st: st.station_id in priority_ids)
    if dest_reach_mode:
        # 优先「可达且合偏好」→「任意可达」，再退回原规则保证补满 4 张
        rounds.extend([lambda st: _reachable(st) and _match_pref(st), _reachable])
    rounds.extend([_match_pref, lambda st: True])
    picks, seen = [], set()
    for accept in rounds:
        for r, rule_hits in ranked:
            st = r.station
            if st.station_id in seen or not accept(st):
                continue
            picks.append((r, rule_hits))
            seen.add(st.station_id)
            if len(picks) >= 4:
                break
        if len(picks) >= 4:
            break
    if stop_order:  # 应急补电站按路径顺序置顶
        picks.sort(key=lambda pr: stop_order.get(pr[0].station.station_id, 999))
    elif dest_station_id:  # 目的地充电站置顶（到站即充）
        picks.sort(
            key=lambda pr: 0 if pr[0].station.station_id == dest_station_id else 1
        )

    # 时间感知：应急按当前时段计价（立即充）；目的地模式按预计到达时段计价；
    # 无行程上下文才用引擎推荐时段 + 谷电等待建议
    cur_hour = _now_hour()
    cur_est = _TARIFF.estimate_cost(_DEFAULT_ENERGY_KWH, cur_hour)
    cur_period_cn = _PERIOD_CN.get(cur_est.period, cur_est.period)
    emergency = trip_mode == "enroute_charging"
    dest_mode = trip_mode == "destination_charging" and arrive_hour is not None
    arrive_est = (
        _TARIFF.estimate_cost(_DEFAULT_ENERGY_KWH, arrive_hour) if dest_mode else None
    )

    cards = []
    # 绿电引导文案素材：首张携带积分对比的卡片 (站名, 现积分, 最佳整点, 最佳积分)
    points_hint: Optional[tuple[str, int, int, int]] = None
    for r, rule_hits in picks:
        st = r.station
        # 应急按当前时段电价；目的地模式按到达时段电价；否则用引擎推荐时段（通常谷电）
        if emergency:
            price = cur_est.price_cny_kwh
            price_period = cur_est.period
        elif dest_mode:
            price = arrive_est.price_cny_kwh
            price_period = arrive_est.period
        else:
            price = r.cost_cny / _DEFAULT_ENERGY_KWH
            price_period = r.period
        # 展示电量/总花费：应急路径站用该方案真实补电明细；目的地模式按到站充满；
        # 其余用默认 30kWh 估算
        meta = stop_meta.get(st.station_id) if emergency else None
        if meta:
            kwh_disp, cost_disp = meta["kwh"], meta["cost"]
        elif dest_mode and dest_fill_kwh:
            kwh_disp, cost_disp = dest_fill_kwh, price * dest_fill_kwh
        else:
            kwh_disp, cost_disp = _DEFAULT_ENERGY_KWH, price * _DEFAULT_ENERGY_KWH
        # 碳等级/碳积分与 /api/trip/complete 结算管线同源：开充时段基准 CI +
        # 站级偏移 + 实际补电量，时段与计价口径一致（应急立充用当前、
        # 目的地模式用到达时段、否则用引擎推荐时段）
        if emergency:
            charge_hour = cur_hour
        elif dest_mode:
            charge_hour = arrive_hour
        else:
            charge_hour = r.hour
        grade, points = _estimate_grade_points(st.name, kwh_disp, charge_hour)
        # 绿电引导：非应急场景计算未来 24h 内积分最高的开充时段（谷电 CI 低
        # → 同电量减排更多 → 积分更高）；应急补电不引导等待，避免耽误行程
        best_hour: Optional[int] = None
        best_points = 0
        if not emergency:
            cand_hour, cand_points = _best_future_points(
                st.name, kwh_disp, charge_hour
            )
            if cand_points > points:
                best_hour, best_points = cand_hour, cand_points
                if points_hint is None:
                    points_hint = (st.name, points, cand_hour, cand_points)
        tags = [_CHARGER_TAG[st.charger_type]]
        if st.station_id in stop_order:
            tags.insert(0, f"应急补电第{stop_order[st.station_id] + 1}站")
            if meta and meta["dest_park"]:
                tags.insert(1, "目的地停车场·到站即达")
        elif trip_mode == "destination_charging":
            if dest_station_id and st.station_id == dest_station_id:
                tags.insert(0, "目的地充电站·到站即充")
            else:
                tags.insert(0, "目的地充电")
        if emergency:
            tags.append(f"立即充电·{cur_period_cn}")
        elif dest_mode:
            tags.append(
                f"到达{arrive_hour:02d}点·{_PERIOD_CN.get(arrive_est.period, arrive_est.period)}"
            )
        else:
            tags.append(f"建议{r.hour:02d}点·{_PERIOD_CN.get(r.period, r.period)}")
        tags.append(f"碳等级{grade}")
        # 路径补电站整合所属方案的成本效益概览，便于跨方案直观比较
        if meta:
            tags.append(f"方案{meta['plan_no']}·{meta['labels']}")
            tags.append(
                f"全程约{meta['total_min']:.0f}分钟·补电费约{meta['total_cost']:.0f}元"
            )
        # 政策命中最多透出 1 个标签，避免卡片信息过载；
        # 应急立即充时「谷电优先」与场景矛盾，不透出
        for h in rule_hits:
            if emergency and h.policy_id == "W07M02_RULE_0081":
                continue
            tag = _POLICY_TAG.get(h.policy_id)
            if tag:
                tags.append(tag)
                break
        card = {
            "name": st.name,
            "distance_km": r.distance_km,
            "carbon_points": points,
            "price": f"{price:.2f}元/kWh·{_PERIOD_CN.get(price_period, price_period)}",
            "est_cost": f"充{kwh_disp:.0f}kWh约{cost_disp:.0f}元",
            # 前端结算时回传真实补电量，避免后端按默认 30kWh 记账
            "est_kwh": round(kwh_disp, 1),
            # 地图可视化：站点坐标（高德 POI/演示数据均为 GCJ-02，
            # 前端配高德瓦片直接渲染、无需坐标系转换）
            "latitude": st.latitude,
            "longitude": st.longitude,
            "tags": tags,
            # 推荐策略头条用：该卡片的开充时段（小时 + 谷/平/峰）
            "charge_hour": charge_hour,
            "charge_period": _PERIOD_CN.get(price_period, price_period),
        }
        if best_hour is not None:
            # 绿电引导 chip：前端渲染「等 HH 点谷电充 +N」积分对比
            bp = _TARIFF.get_period(best_hour, "shanghai_public").name
            card["best_hour"] = best_hour
            card["best_points"] = best_points
            card["best_period"] = _PERIOD_CN.get(bp, bp)
        cards.append(card)

    if trip_mode == "destination_charging":
        where = f"目的地{dest}附近"
    elif trip_mode == "enroute_charging":
        where = f"{origin}→{dest} 沿途"
    else:
        where = f"{anchor}附近" if anchor else "您附近"
    soc_txt = ""
    if soc is not None and not trip_mode:  # 行程模式下续航评估已说明电量，不重复
        soc_txt = f"（电量 {soc}%{'，建议尽快补能' if soc <= 30 else ''}）"
    focus_txt = f"，已按您的「{focus}」偏好加权" if focus else ""
    valley = _TARIFF.get_tariff("shanghai_public").valley
    if emergency:
        wait_note = (
            "，恰逢谷电低价"
            if cur_est.period == "valley"
            else "，勿为等谷电耽误行程"
        )
        timing_txt = (
            f"应急补电请立即前往，按当前{cur_period_cn}电价"
            f"（{cur_est.price_cny_kwh:.2f}元/kWh）计{wait_note}。"
        )
    elif dest_mode:
        # 目的地充电：按预计到达时段给电价 + 碳效建议，而非当前时段
        arrive_period_cn = _PERIOD_CN.get(arrive_est.period, arrive_est.period)
        arrive_ci = _CI_PROVIDER.get_ci(arrive_hour, "shanghai_public")
        if arrive_est.period == "valley":
            note = "到达正值谷电低价，建议到站即充"
        else:
            cheaper = (
                "到达后再充不比现在贵；"
                if arrive_est.price_cny_kwh <= cur_est.price_cny_kwh
                else ""
            )
            note = (
                f"{cheaper}如不赶时间可等 23:00 后谷电"
                f"（{valley.price_cny_kwh:.2f}元/kWh）更省"
            )
            if points_hint:
                hint_name, hint_now, hint_hour, hint_best = points_hint
                # 绿电引导：等谷电不仅省钱，同电量碳积分也更高
                note += (
                    f"；且谷电绿电占比高、碳积分更多——如「{hint_name}」"
                    f"{hint_hour:02d}:00 开充预计 +{hint_best} 分"
                    f"（到达即充约 +{hint_now} 分）"
                )
        # 目的地充电费用按「到站充满」电量估算，与卡片 est_cost 口径一致
        fill_kwh = dest_fill_kwh or _DEFAULT_ENERGY_KWH
        fill_est = _TARIFF.estimate_cost(fill_kwh, arrive_hour)
        timing_txt = (
            f"按预计到达时间 {arrive_hour:02d} 点计：{arrive_period_cn}电价 "
            f"{arrive_est.price_cny_kwh:.2f}元/kWh，到站充满需补约{fill_kwh:.0f}kWh约"
            f"{fill_est.cost_cny:.0f}元，该时段电网绿电占比约"
            f"{arrive_ci.green_ratio * 100:.0f}%、碳强度约{arrive_ci.ci_g_kwh:.0f}g/kWh，"
            f"{note}。"
        )
    elif cur_est.period == "valley":
        timing_txt = (
            f"现在正值谷电时段（{cur_est.price_cny_kwh:.2f}元/kWh），绿电占比高、"
            f"同电量碳积分更多，即充即省。"
        )
    else:
        # 绿电引导：等谷电除了更省，碳积分也更高（用首张卡片给出具体对比）
        pts_note = ""
        if points_hint:
            hint_name, hint_now, hint_hour, hint_best = points_hint
            pts_note = (
                f"，且谷电充碳积分更高（如「{hint_name}」"
                f"{hint_hour:02d}:00 开充 +{hint_best} 分 vs 卡片时段 +{hint_now} 分）"
            )
        timing_txt = (
            f"当前 {cur_hour:02d} 点为{cur_period_cn}（{cur_est.price_cny_kwh:.2f}元/kWh），"
            f"不着急可等 23:00 后谷电（{valley.price_cny_kwh:.2f}元/kWh）更省{pts_note}。"
        )
    # 推荐充电策略头条：把「时段+站点+费用+碳效」四维合成一行（取综合排序第一的站）
    strategy_txt = ""
    if cards:
        _c0 = cards[0]
        if _c0.get("best_hour") is not None:
            _slot = f"{_c0['best_hour']:02d}:00·{_c0.get('best_period', '谷电')}"
        else:
            _ch = _c0.get("charge_hour")
            _cp = _c0.get("charge_period") or cur_period_cn
            _slot = (
                f"{_ch:02d}:00·{_cp}" if _ch is not None
                else (f"立即·{_cp}" if emergency else _cp)
            )
        _grade = next(
            (t.replace("碳等级", "") for t in _c0.get("tags", []) if t.startswith("碳等级")),
            "",
        )
        _pts = _c0.get("best_points") or _c0.get("carbon_points")
        _save = ""
        if not emergency and cur_est.period != "valley":
            try:
                _rec_p = float(str(_c0.get("price", "")).split("元")[0])
                _kwh = _c0.get("est_kwh") or _DEFAULT_ENERGY_KWH
                _diff = (cur_est.price_cny_kwh - _rec_p) * _kwh
                if _diff > 0.5:
                    _save = f"；比现在({cur_period_cn})充省约¥{_diff:.0f}"
            except ValueError:
                pass
        strategy_txt = (
            f"📋 推荐充电策略：{_slot}开充 →「{_c0['name']}」"
            f"({_c0.get('distance_km', '?')}km) → {_c0.get('est_cost', '')}"
            + (f" → {_grade}级碳信用" if _grade else "")
            + (f"·+{_pts}分" if _pts else "")
            + f"{_save}。\n"
        )
    # ev-stations 协议升级为对象：stations 卡片数组 + 出发地/目的地/锚点坐标，
    # 供前端地图可视化标注；前端同时兼容旧版纯数组格式
    payload: dict = {"stations": cards}
    # 地图周边站：锚点附近、未入选卡片的其余充电站（前端绘为小绿点弱化展示）
    picked_ids = {pr[0].station.station_id for pr in picks}
    others = [
        {
            "name": x.station.name,
            "latitude": x.station.latitude,
            "longitude": x.station.longitude,
        }
        for x in nearby
        if x.station.station_id not in picked_ids
        and x.distance_km <= _NEARBY_MAP_RADIUS_KM
    ][:_NEARBY_MAP_LIMIT]
    if others:
        payload["nearby"] = others
    # 起点用本次解析的锚点坐标（_LANDMARKS 或高德 POI），让前端按"查询地点"画路线，
    # 不依赖浏览器定位（桌面端常不准）；trip 模式额外标 destination
    if origin and origin in _LANDMARKS:
        o_lat, o_lon = _LANDMARKS[origin]
        payload["origin"] = {"name": origin, "latitude": o_lat, "longitude": o_lon}
    if dest and dest in _LANDMARKS:
        d_lat, d_lon = _LANDMARKS[dest]
        payload["destination"] = {"name": dest, "latitude": d_lat, "longitude": d_lon}
    if "origin" not in payload:
        payload["origin"] = {"name": anchor or "起点", "latitude": lat, "longitude": lon}
    block = json.dumps(payload, ensure_ascii=False, indent=2)
    return (
        f"{trip_txt}{route_txt}"
        f"{where}充电站推荐{soc_txt}（个性化推荐引擎综合排序{focus_txt}）。"
        f"{timing_txt}{strategy_txt}点击卡片选择：\n\n"
        f"```ev-stations\n{block}\n```"
    )


def _trip_context_from_history(
    messages: Optional[list[dict]],
) -> Optional[tuple[str, str, int]]:
    """从对话历史倒序找最近一条含完整行程要素（出发地/目的地/电量）的用户消息。

    选站确认消息（含「我选择」）本身不含行程信息，跳过。
    """
    for msg in reversed(messages or []):
        if msg.get("role") != "user":
            continue
        content = msg.get("content") or ""
        if not isinstance(content, str) or "我选择" in content:
            continue
        origin, dest, _anchor, _lat, _lon, soc, _pref = _parse_trip_context(content)
        if origin and dest and origin != dest and soc is not None:
            return origin, dest, soc
    return None


def _chosen_station_reply(
    user_text: str, messages: Optional[list[dict]] = None
) -> str:
    """「我选择：<站名>」→ 按所选站生成到达/充电时长/费用/积分预估。

    数值口径与推荐卡片同源：能从对话历史取到行程上下文时，补电量/费用取
    TripPlanner 路径方案中该站的真实明细，ETA 按出发地到该站的路网折算
    距离实算；取不到上下文则按默认电量估算，且不编造到达时间。
    """
    name = (
        user_text.replace("我选择:", "我选择：").split("我选择：", 1)[-1].strip().strip("。！!")
    )
    station = next(
        (
            s
            for s in _STATIONS
            if s.name == name or (name and (name in s.name or s.name in name))
        ),
        None,
    )
    # 行程上下文 → 该站真实补电量/费用（应急路径明细或到站充满）+ 实算 ETA
    kwh = _DEFAULT_ENERGY_KWH
    meta_cost: Optional[float] = None
    points_hour: Optional[int] = None  # None → 当前整点（应急立即充）
    eta_txt = "到达时间以导航实时路况为准"
    ctx = _trip_context_from_history(messages)
    if ctx and station is not None:
        origin, dest, soc = ctx
        _, _, _, _, stop_meta, arrive_hour, dest_fill_kwh, _dest_sid = (
            _trip_decision(origin, dest, soc)
        )
        meta = stop_meta.get(station.station_id)
        if meta:
            kwh, meta_cost = meta["kwh"], meta["cost"]
        elif dest_fill_kwh:
            # 目的地充电：到站才开充，积分按到达时段口径（与卡片一致）
            kwh = dest_fill_kwh
            points_hour = arrive_hour
        o_lat, o_lon = _LANDMARKS[origin]
        road_km = (
            haversine_km(o_lat, o_lon, station.latitude, station.longitude)
            * ROAD_DETOUR_FACTOR
        )
        eta_txt = (
            f"全程约 {road_km:.0f} 公里，预计 "
            f"{max(1, round(road_km / AVG_SPEED_KMH * 60))} 分钟到达"
        )
    if station is not None:
        charge_min = max(10, int(kwh / station.rated_power_kw * 60))
        cur_est = _TARIFF.estimate_cost(kwh, _now_hour())
        cur_period_cn = _PERIOD_CN.get(cur_est.period, cur_est.period)
        if meta_cost is not None:
            # 应急补电立即执行，费用取路径方案该站真实明细（当前时段计价）
            cost_txt = (
                f"费用约 {int(round(meta_cost))} 元"
                f"（应急补电按当前{cur_period_cn}电价计，到站即充）"
            )
        else:
            # 推荐引擎为所选站挑出最优充电时段（分时电价 + 分时 CI + 政策调分）
            weights, _ = _personalized_weights(user_text)
            ranked, _hard = _rank_plans(_build_plans([(station, 1.0)], kwh), weights)
            best, _best_hits = ranked[0]
            cost = int(round(best.cost_cny))
            best_period_cn = _PERIOD_CN.get(best.period, best.period)
            # 结合当前时段给出费用：当下即充 vs 等到推荐时段更省
            if cur_est.period == best.period:
                cost_txt = (
                    f"费用约 {cost} 元（现在正值{best_period_cn}时段，到站即充即可）"
                )
            else:
                # 绿电引导：等待时段除省钱外积分也更高（谷电 CI 低 → 减排多）
                pts_now = _estimate_points(station.name, kwh, _now_hour())
                pts_best = _estimate_points(station.name, kwh, best.hour)
                pts_txt = (
                    f"、碳积分由约 +{pts_now} 提至约 +{pts_best}"
                    if pts_best > pts_now
                    else ""
                )
                cost_txt = (
                    f"现在充约 {int(round(cur_est.cost_cny))} 元"
                    f"（{cur_period_cn}）；如可等待，"
                    f"{best.hour:02d}:00 {best_period_cn}时段开充约 {cost} 元更省{pts_txt}"
                )
        # cost_terms 规则透出：占位费提示（Tesla 20 分钟驶离/15 分钟归枪）
        adv = _POLICY_ENGINE.advisories(station)
        adv_txt = (
            "\n政策提示：" + "；".join(h.detail for h in adv) + "。" if adv else ""
        )
    else:
        charge_min = 40
        cost_txt = "费用约 38 元"
        adv_txt = ""
    points = _estimate_points(name or "未知充电站", kwh, points_hour)
    return (
        f"已为您锁定「{name or '所选充电站'}」并规划导航路线：{eta_txt}，"
        f"充电 {kwh:.0f}kWh 约需 {charge_min} 分钟，{cost_txt}，"
        f"本次充电预计可获约 {points} 碳积分（以到站实际核算为准）。{adv_txt}祝您一路顺风！"
    )


# 无工具场景的规则化中文回复（关键词 → 回复），按序匹配取首个命中
_RULE_REPLIES: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("笑话", "幽默", "好玩"),
        "好啊：我家电动车问我为什么总在半夜带它出门，我说——因为谷电便宜又低碳，"
        "它听完默默把电量条染成了绿色😄 需要充电推荐时随时叫我。",
    ),
    (
        ("碳强度", "碳排", "排放"),
        "当前电网碳强度处于中等水平（约 570 gCO2/kWh，AEF-消费口径）。"
        "如需精确核算请调用 carbon-verify 技能执行 LCA 全链路计算。",
    ),
    (
        ("积分", "兑换"),
        "碳积分按核销减排量核发（对比场景均值基线，等级信用因子 A=1.0 / B=0.7 / C=0.3，"
        "单笔封顶 100 分），可跨场景兑换充电优惠券、停车折扣与购物积分。可调用 carbon-points 技能查询余额。",
    ),
)

_DEFAULT_REPLY = (
    "我是 AI4S 充电助手（mock sglang 后端）。可以帮您推荐充电站、核算碳排放、"
    "查询碳积分。请描述您的出行或充电需求。"
)


def _llm_chat(messages: list[dict], temperature: float = 0.7) -> Optional[str]:
    """调用外部 OpenAI 兼容 LLM（未配置/失败 → None）。"""
    if not _LLM_BASE_URL:
        return None
    payload = {
        "model": _LLM_MODEL,
        "messages": messages,
        "temperature": temperature,
    }
    request = urllib.request.Request(
        f"{_LLM_BASE_URL}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {_LLM_API_KEY}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=_LLM_TIMEOUT_S) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        return content if isinstance(content, str) and content.strip() else None
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError,
            json.JSONDecodeError, OSError) as exc:
        logger.warning("外部 LLM 调用失败: %s", exc)
        return None


def _llm_passthrough(messages: list[dict]) -> Optional[str]:
    """将对话透传给外部 OpenAI 兼容 LLM（未配置/失败 → None）。

    仅透传 user/assistant 文本消息，另注入充电助手人设 system 提示，
    tool 角色消息与非文本 content 不参与，避免外部模型误触工具协议。
    """
    history = [
        {"role": m["role"], "content": m["content"]}
        for m in messages
        if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)
    ]
    return _llm_chat(
        [{"role": "system", "content": _LLM_SYSTEM_PROMPT}] + history[-20:]
    )


_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _llm_polish(user_text: str, draft: str) -> str:
    """让外部 LLM 将引擎模板底稿改写为自然文案（未配置/失败 → 原样返回底稿）。

    数值仍由本地确定性引擎计算，LLM 只负责组织语言；```ev-stations``` 卡片块
    是前端渲染协议，先摘出、只润色纯文本，再原样拼回；若 LLM 输出中混入
    代码围栏，或出现底稿/用户问题之外的新数字（小模型易篡改数值，如把
    4 积分改成 97、11 分钟改成 7），均视为不可靠，退回底稿。

    速度开关：``MOCK_LLM_POLISH!=1`` 时直接返回底稿，跳过 LLM 调用（默认关，
    省约 0.8s/条；引擎底稿已通顺，设 ``MOCK_LLM_POLISH=1`` 重新开启润色）。
    """
    if os.environ.get("MOCK_LLM_POLISH", "0") != "1":
        return draft
    m = re.search(r"```ev-stations\n.*?\n```", draft, re.S)
    prose = draft.replace(m.group(0), "").strip() if m else draft
    polished = _llm_chat(
        [
            {"role": "system", "content": _LLM_POLISH_PROMPT},
            {"role": "user", "content": f"用户问题：{user_text}\n\n回复底稿：\n{prose}"},
        ],
        temperature=0.3,
    )
    if not polished or "```" in polished:
        return draft
    allowed = set(_NUM_RE.findall(prose)) | set(_NUM_RE.findall(user_text))
    strange = [n for n in _NUM_RE.findall(polished) if n not in allowed]
    if strange:
        logger.warning("LLM 润色引入底稿外数字 %s，退回底稿", strange)
        return draft
    polished = polished.strip()
    return f"{polished}\n\n{m.group(0)}" if m else polished


class ChatCompletionRequest(BaseModel):
    """OpenAI /v1/chat/completions 请求体（仅保留 mock 所需字段）。"""

    model: str = MOCK_MODEL_ID
    messages: list[dict] = Field(default_factory=list)
    tools: Optional[list[dict]] = None
    tool_choice: Optional[Any] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    chat_template_kwargs: Optional[dict] = None


def _deterministic_id(payload: Any) -> str:
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode()
    ).hexdigest()
    return f"chatcmpl-mock-{digest[:16]}"


def _last_user_text(messages: list[dict]) -> str:
    for msg in reversed(messages):
        if msg.get("role") == "user":
            content = msg.get("content") or ""
            return content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    return ""


def _has_tool_result(messages: list[dict]) -> bool:
    return any(msg.get("role") == "tool" for msg in messages)


def _score_tool(user_text: str, tool: dict) -> int:
    """按名称/描述中的词与用户消息的字符重合度打分（确定性）。"""
    fn = tool.get("function", {})
    text = f"{fn.get('name', '')} {fn.get('description', '')}"
    score = 0
    for token in text.replace("_", " ").replace("-", " ").split():
        if token and token in user_text:
            score += len(token)
    # 中文描述逐字符双连匹配，避免分词依赖
    desc = fn.get("description", "")
    for i in range(len(desc) - 1):
        bigram = desc[i : i + 2]
        if bigram.strip() and bigram in user_text:
            score += 1
    return score


def _select_tool(user_text: str, tools: list[dict]) -> Optional[dict]:
    scored = sorted(
        ((_score_tool(user_text, t), i, t) for i, t in enumerate(tools)),
        key=lambda x: (-x[0], x[1]),
    )
    best_score, _, best = scored[0]
    return best if best_score > 0 else None


def _rule_reply(
    user_text: str, messages: Optional[list[dict]] = None
) -> Optional[str]:
    """规则命中 → 回复文本；未命中任何规则 → None（交给 LLM 透传/兜底）。

    引擎类回复数值由本地确定性引擎计算，文案经外部 LLM 润色（可选）。
    """
    # 选站确认与充电站卡片经个性化推荐引擎生成（地点/电量/偏好加权敏感）
    if "我选择：" in user_text or "我选择:" in user_text:
        return _llm_polish(user_text, _chosen_station_reply(user_text, messages))
    if any(
        k in user_text
        for k in ("充电", "哪里充", "快充", "慢充", "超充", "补能", "导航", "路线", "怎么走")
    ):
        return _llm_polish(user_text, _station_cards_reply(user_text))
    for keywords, reply in _RULE_REPLIES:
        if any(k in user_text for k in keywords):
            return reply
    return None


def _summarize_tool_results(messages: list[dict]) -> str:
    """将 tool 角色消息的 JSON 输出压缩为中文总结。"""
    parts: list[str] = []
    for msg in messages:
        if msg.get("role") != "tool":
            continue
        content = msg.get("content") or ""
        try:
            data = json.loads(content) if isinstance(content, str) else content
            keys = ", ".join(list(data.keys())[:6]) if isinstance(data, dict) else ""
            parts.append(f"工具返回字段：{keys}" if keys else "工具已返回结果。")
        except (json.JSONDecodeError, TypeError):
            parts.append("工具已返回结果。")
    body = "；".join(parts) if parts else "工具已返回结果。"
    return f"根据工具执行结果为您总结：{body}。详细数据请查看前端对应面板。"


def create_app() -> FastAPI:
    """构建 mock sglang FastAPI 应用（测试可直接 TestClient 挂载）。"""
    app = FastAPI(title="mock-sglang", version="0.1.0")

    # 允许浏览器前端直接探活 /health
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "mock": True}

    @app.get("/v1/models")
    def models() -> dict:
        return {
            "object": "list",
            "data": [
                {
                    "id": MOCK_MODEL_ID,
                    "object": "model",
                    "created": 0,
                    "owned_by": "ai4s-mock",
                }
            ],
        }

    @app.post("/v1/chat/completions")
    def chat_completions(req: ChatCompletionRequest) -> dict:
        user_text = _last_user_text(req.messages)
        tool_calls: list[dict] = []
        content = ""

        if req.tools and not _has_tool_result(req.messages):
            selected = _select_tool(user_text, req.tools)
            if selected is not None:
                fn = selected.get("function", {})
                tool_calls = [
                    {
                        "id": f"call_{_deterministic_id(user_text)[-8:]}",
                        "type": "function",
                        "function": {"name": fn.get("name", ""), "arguments": "{}"},
                    }
                ]
        if not tool_calls:
            if _has_tool_result(req.messages):
                content = _summarize_tool_results(req.messages)
            else:
                content = _rule_reply(user_text, req.messages)
                if content is None:
                    # 未命中任何规则的闲聊 → 透传外部 LLM，失败退回兜底文案
                    content = _llm_passthrough(req.messages) or _DEFAULT_REPLY

        message: dict[str, Any] = {"role": "assistant", "content": content}
        if tool_calls:
            message["tool_calls"] = tool_calls

        prompt_tokens = sum(len(str(m.get("content", ""))) for m in req.messages) // 4
        completion_tokens = max(1, len(content) // 4)
        return {
            "id": _deterministic_id(req.messages),
            "object": "chat.completion",
            "created": int(time.time()),
            "model": req.model or MOCK_MODEL_ID,
            "choices": [
                {
                    "index": 0,
                    "message": message,
                    "finish_reason": "tool_calls" if tool_calls else "stop",
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        }

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="OpenAI 兼容 mock sglang 服务器")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=30000)
    args = parser.parse_args()

    import uvicorn

    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
