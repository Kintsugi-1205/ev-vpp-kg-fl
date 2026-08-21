"""TripPlanner（EV 出行充电路径规划器）+ mock 出行决策链路测试。

验证点（覆盖计划验收标准）：
  1. 能耗模型：续航/能量换算准确
  2. 决策树：电量充足 → destination_charging；不足 → enroute_charging
  3. 应急路径规划：Dijkstra 产出可行方案、政策规则一致（0077/0091）、
     动用安全余量标记、成本核算与 TariffModel 一致
  4. 确定性：同输入 → 同输出
  5. mock 回复：两种场景的文案与卡片格式兼容
"""
from __future__ import annotations

import json
import re

import pytest

from ev_charging.recsys.policy_rules import PolicyRuleEngine
from ev_charging.recsys.station import SHANGHAI_DEMO_STATIONS
from ev_charging.recsys.tariff import TariffModel
from ev_charging.recsys.trip_planner import (
    CHARGE_TARGET_SOC,
    DEFAULT_ENROUTE_HOUR,
    TripPlanner,
    VehicleProfile,
)
from scripts.mock_sglang_server import _load_stations, _station_cards_reply

# 浦东机场 / 虹桥机场（与 mock _LANDMARKS 对齐）
PVG = (31.1443, 121.8083)
SHA = (31.1979, 121.3363)
# 人民广场 / 静安寺（静安寺充电站 SH-JA-001 恰在此，构成目的地充电站场景）
RENMIN = (31.2304, 121.4737)
JINGAN = (31.2230, 121.4470)


@pytest.fixture(scope="module")
def planner() -> TripPlanner:
    return TripPlanner(stations=SHANGHAI_DEMO_STATIONS, tariff=TariffModel())


# ── ① 能耗模型 ──


def test_vehicle_energy_model():
    v = VehicleProfile()
    # 综合能耗 = 基础能耗 × 路况 × 天气 × 载重
    expected = 15.5 * 1.10 * 1.05 * 1.02 / 100.0
    assert v.kwh_per_km == pytest.approx(expected)
    # 40% 电量扣 10% 余量 → 18kWh 可用
    assert v.range_km(40) == pytest.approx(18.0 / expected)
    assert v.range_km(5) == 0.0  # 低于安全余量无可用续航
    assert v.energy_kwh(100) == pytest.approx(expected * 100)


# ── ② 充电时机决策树 ──


def test_assess_sufficient_soc_goes_destination_charging(planner):
    """电量 40% 足以从浦东机场到虹桥机场 → 目的地充电模式。"""
    trip = planner.assess(*PVG, *SHA, soc=40)
    assert trip.feasible
    assert trip.mode == "destination_charging"
    assert trip.range_km >= trip.trip_km
    assert trip.margin_km > 0


def test_assess_low_soc_goes_enroute_charging(planner):
    """电量 15% 不足以直达 → 应急充电模式，缺口为正。"""
    trip = planner.assess(*PVG, *SHA, soc=15)
    assert not trip.feasible
    assert trip.mode == "enroute_charging"
    assert trip.margin_km < 0


# ── ③ 应急路径规划 ──


def test_plan_routes_emergency(planner):
    """电量 15%：应产出补电路径；政策规则（0077/0091）在路径层生效。"""
    routes = planner.plan_routes(*PVG, *SHA, soc=15)
    assert routes, "应至少产出一条应急补电路径"
    for opt in routes:
        assert opt.stops, "应急路径必须包含补电停靠"
        for stop in opt.stops:
            st = stop.station
            assert st.available  # W07M02_RULE_0091：不可用站不参与建图
            assert st.charger_type != "slow"  # W07M02_RULE_0077：低电量排除慢充
            assert stop.depart_soc == CHARGE_TARGET_SOC
        assert opt.arrival_soc > 0  # 到达目的地不亏电
        # 汇总口径一致
        assert opt.total_cost_cny == pytest.approx(
            round(sum(s.cost_cny for s in opt.stops), 2)
        )
        assert opt.total_charge_kwh == pytest.approx(
            round(sum(s.charge_kwh for s in opt.stops), 2)
        )
    # 电量 15% 从浦东机场出发必须动用安全余量才能抵达首站
    assert all(opt.used_reserve for opt in routes)


def test_plan_routes_never_returns_zero_stop_route(planner):
    """短途缺口场景（浦东机场→迪士尼）：放开余量后不得产出零补电直达方案。"""
    disney = (31.1440, 121.6570)
    routes = planner.plan_routes(*PVG, *disney, soc=15)
    assert routes, "应产出应急补电路径"
    assert all(opt.stops for opt in routes), "应急路径必须至少含一个补电站"


def test_charge_stop_cost_matches_tariff(planner):
    """补电费用必须与 TariffModel 分时电价核算一致。"""
    tariff = TariffModel()
    routes = planner.plan_routes(*PVG, *SHA, soc=15)
    stop = routes[0].stops[0]
    expected = tariff.estimate_cost(
        kwh=stop.charge_kwh, hour=DEFAULT_ENROUTE_HOUR, region=stop.station.region
    )
    assert stop.cost_cny == pytest.approx(round(expected.cost_cny, 2))
    assert stop.period == expected.period


def test_plan_routes_deterministic(planner):
    """同输入 → 同输出（无随机/时间因素）。"""
    a = planner.plan_routes(*PVG, *SHA, soc=15)
    b = planner.plan_routes(*PVG, *SHA, soc=15)
    assert [
        ([s.station.station_id for s in o.stops], o.total_min, o.total_cost_cny)
        for o in a
    ] == [
        ([s.station.station_id for s in o.stops], o.total_min, o.total_cost_cny)
        for o in b
    ]


def test_policy_route_station_filter():
    """filter_route_stations：0091 排除不可用站、0077 低电量排除慢充站。"""
    engine = PolicyRuleEngine(tariff=TariffModel())
    kept, hits = engine.filter_route_stations(SHANGHAI_DEMO_STATIONS, soc=15)
    ids = {s.station_id for s in kept}
    assert "SH-MH-001" not in ids  # 不可用（维护中）
    assert "SH-XH-001" not in ids  # 慢充 + 低电量
    assert {h.policy_id for h in hits} == {"W07M02_RULE_0091", "W07M02_RULE_0077"}
    # 高电量时慢充站保留
    kept_hi, _ = engine.filter_route_stations(SHANGHAI_DEMO_STATIONS, soc=60)
    assert "SH-XH-001" in {s.station_id for s in kept_hi}
    assert engine.min_departure_soc == 20


# ── ④ 目的地充电站场景（目的地本身设有充电站，到站即充至满电）──


def test_nearest_destination_station(planner):
    """静安寺驻车半径内有可用站 SH-JA-001；虹桥机场最近站维护中 → None。"""
    st = planner.nearest_destination_station(*JINGAN)
    assert st is not None and st.station_id == "SH-JA-001"
    # 虹桥机场最近的 SH-MH-001 available=False，不应被识别为目的地充电站
    assert planner.nearest_destination_station(*SHA) is None


def test_plan_destination_charge_direct(planner):
    """人民广场→静安寺 电量80%：直达静安寺充电站单站方案、到站充至满电。"""
    route = planner.plan_destination_charge(*RENMIN, *JINGAN, soc=80)
    assert route is not None
    assert route.dest_park  # 到站即完成行程
    assert route.final_leg_km == 0.0  # 终点后续里程为 0
    assert route.arrival_soc == 100.0  # 充至满电
    assert len(route.stops) == 1
    stop = route.stops[0]
    assert stop.station.station_id == "SH-JA-001"
    assert stop.depart_soc == 100.0  # 目的地充电站充至满电（非 CHARGE_TARGET_SOC）
    assert stop.arrival_soc > 0  # 到站不亏电
    # 补电量 = 满电与到站电量之差，纳入既有时间/费用框架
    assert route.total_charge_kwh == pytest.approx(stop.charge_kwh)
    assert route.total_min == pytest.approx(
        round(route.total_km / 40.0 * 60.0 + stop.wait_min + stop.charge_min, 1)
    )


def test_plan_destination_charge_no_station_returns_none(planner):
    """目的地驻车半径内无可用充电站（虹桥机场）→ None，交由应急补电兜底。"""
    assert planner.plan_destination_charge(*PVG, *SHA, soc=80) is None


def test_assess_exposes_dest_station_id(planner):
    """assess 暴露目的地充电站 id：静安寺命中 SH-JA-001，虹桥机场为 None。"""
    assert planner.assess(*RENMIN, *JINGAN, soc=80).dest_station_id == "SH-JA-001"
    assert planner.assess(*PVG, *SHA, soc=40).dest_station_id is None


# ── ⑤ mock 出行决策链路 ──


def _extract_block(reply: str) -> dict | list:
    m = re.search(r"```ev-stations\n(.*?)\n```", reply, re.S)
    assert m, "回复必须包含 ev-stations 卡片块"
    return json.loads(m.group(1))


def _extract_cards(reply: str) -> list[dict]:
    payload = _extract_block(reply)
    # 协议升级后为对象（含地图坐标），兼容旧版纯数组
    return payload["stations"] if isinstance(payload, dict) else payload


def test_mock_reply_sufficient_soc_destination_mode():
    reply = _station_cards_reply("从浦东机场到虹桥机场，电量40%，哪里充电")
    assert "续航评估" in reply
    assert "电量充足 → 目的地充电模式" in reply
    assert "目的地虹桥机场附近" in reply
    # 电价/碳效建议按预计到达时段给出，而非当前时段
    assert "按预计到达时间" in reply and "绿电占比" in reply
    cards = _extract_cards(reply)
    assert 1 <= len(cards) <= 4
    assert all("目的地充电" in c["tags"] for c in cards)
    # 卡片必须携带充电费用估算
    assert all(c["est_cost"].startswith("充") for c in cards)
    # 确定性
    assert reply == _station_cards_reply("从浦东机场到虹桥机场，电量40%，哪里充电")


def test_mock_reply_destination_charging_station_direct():
    """目的地本身设有充电站（静安寺）→ 直达到站即充至满电，首卡片专属标签。"""
    reply = _station_cards_reply("从人民广场到静安寺，电量80%，哪里充电")
    assert "电量充足 → 目的地充电模式" in reply
    assert "静安寺充电站" in reply and "直达到站即充至满电" in reply
    assert "无需中途补电" in reply
    cards = _extract_cards(reply)
    assert 1 <= len(cards) <= 4
    # 目的地充电站置顶，携带「到站即充」专属标签
    assert cards[0]["name"] == "静安寺充电站"
    assert "目的地充电站·到站即充" in cards[0]["tags"]
    # 确定性
    assert reply == _station_cards_reply("从人民广场到静安寺，电量80%，哪里充电")


def test_mock_reply_low_soc_emergency_mode():
    reply = _station_cards_reply("从浦东机场到虹桥机场，电量15%，哪里充电")
    assert "电量不足 → 已启动应急充电规划" in reply
    assert "应急补电路径方案" in reply and "方案1" in reply
    cards = _extract_cards(reply)
    # 首张卡片必须是路径上的第一补电站
    assert any("应急补电第1站" in t for t in cards[0]["tags"])
    # 低电量硬约束：卡片不出现慢充
    assert all("慢充" not in c["tags"] for c in cards)


def test_mock_reply_origin_without_preposition():
    """无介词「X到Y」句式：始发地/目的地均正确提取，走行程决策而非锚点就近。"""
    from scripts.mock_sglang_server import _parse_trip_context

    origin, dest, *_rest, soc, _pref = _parse_trip_context(
        "浦东机场到上海迪士尼，电量15%，怎么充电更划算"
    )
    assert origin == "浦东机场" and dest == "迪士尼" and soc == 15
    reply = _station_cards_reply("浦东机场到上海迪士尼，电量15%，怎么充电更划算")
    assert "续航评估：浦东机场→迪士尼" in reply


def test_mock_reply_without_trip_context_keeps_legacy_behavior():
    """无出发地/目的地/电量 → 按锚点就近推荐（原行为不回归）。"""
    reply = _station_cards_reply("陆家嘴附近哪里充电便宜？")
    assert "续航评估" not in reply
    assert "陆家嘴附近" in reply
    assert _extract_cards(reply)


def test_mock_reply_block_carries_map_coordinates():
    """ev-stations 块携带地图标注数据：起终点坐标 + 每站经纬度。"""
    payload = _extract_block(
        _station_cards_reply("从浦东机场到虹桥机场，电量80%，哪里充电")
    )
    assert isinstance(payload, dict)
    assert payload["origin"]["name"] == "浦东机场"
    assert payload["destination"]["name"] == "虹桥机场"
    for point in (payload["origin"], payload["destination"]):
        assert 30 < point["latitude"] < 32 and 120 < point["longitude"] < 123
    assert all(
        30 < c["latitude"] < 32 and 120 < c["longitude"] < 123
        for c in payload["stations"]
    )
    # 无行程上下文时退回锚点坐标，地图仍有参考点
    anchor_payload = _extract_block(_station_cards_reply("陆家嘴附近哪里充电便宜？"))
    assert anchor_payload["anchor"]["name"] == "陆家嘴"
    assert "origin" not in anchor_payload and "destination" not in anchor_payload


def test_mock_reply_block_nearby_stations_for_map(monkeypatch):
    """nearby 字段：周边未入选卡片的站带坐标且不与推荐站重复（地图绿点）。"""
    import scripts.mock_sglang_server as mss

    # 演示站集仅 6 站、默认 5km 半径可能无剩余站，放大半径做确定性验证
    monkeypatch.setattr(mss, "_NEARBY_MAP_RADIUS_KM", 1000.0)
    payload = _extract_block(_station_cards_reply("陆家嘴附近哪里充电便宜？"))
    assert isinstance(payload, dict)
    nearby = payload.get("nearby", [])
    picked_names = {c["name"] for c in payload["stations"]}
    for st in nearby:
        assert st["name"] not in picked_names
        assert 30 < st["latitude"] < 32 and 120 < st["longitude"] < 123
    # 卡片外的可用站进入周边绿点（不可用站已被 find_nearby 过滤）
    assert len(nearby) > 0


def test_mock_reply_cards_green_guidance_fields(monkeypatch):
    """绿电引导：峰电时段的目的地推荐卡片给出「稍后谷电开充」积分对比。"""
    import scripts.mock_sglang_server as mss

    monkeypatch.setattr(mss, "_now_hour", lambda: 14)  # 峰电时段出发
    reply = _station_cards_reply("从浦东机场到虹桥机场，电量40%，哪里充电")
    cards = _extract_cards(reply)
    guided = [c for c in cards if "best_hour" in c]
    assert guided, "峰电到达时段应至少有一张卡片携带绿电引导字段"
    valley_hours = {0, 1, 2, 3, 4, 5, 23}
    for c in guided:
        # 最佳时段积分严格高于卡片时段，且落在谷电小时（CI 最低）
        assert c["best_points"] > c["carbon_points"]
        assert c["best_hour"] in valley_hours
        assert c["best_period"] == "谷电"
    # 文案同步升级：时段建议里携带积分对比引导
    assert "碳积分" in reply and "开充" in reply
    # 确定性（同一 monkeypatch 时钟下两次调用一致）
    assert reply == _station_cards_reply("从浦东机场到虹桥机场，电量40%，哪里充电")


def test_mock_reply_emergency_cards_no_green_guidance(monkeypatch):
    """应急补电不引导等待：卡片不携带 best_hour 绿电引导字段。"""
    import scripts.mock_sglang_server as mss

    monkeypatch.setattr(mss, "_now_hour", lambda: 14)
    reply = _station_cards_reply("从浦东机场到虹桥机场，电量15%，哪里充电")
    assert "应急" in reply
    assert all("best_hour" not in c for c in _extract_cards(reply))


# ── ⑥ 站点数据源加载（demo/live 切换 + 降级回退）──


def test_load_stations_default_demo(monkeypatch):
    """默认 demo 模式：不碰网络，直接返回演示站集。"""
    import scripts.mock_sglang_server as mss

    monkeypatch.setattr(mss, "_STATION_SOURCE", "demo")
    assert _load_stations() == tuple(SHANGHAI_DEMO_STATIONS)


def test_load_stations_live_empty_falls_back(monkeypatch):
    """live 模式取数为空（无 Key 无缓存）→ 回退演示站集保证可用。"""
    import scripts.mock_sglang_server as mss
    from ev_charging.stations import charging_stations

    monkeypatch.setattr(mss, "_STATION_SOURCE", "live")
    monkeypatch.setattr(charging_stations, "fetch_stations", lambda **kw: [])
    assert _load_stations() == tuple(SHANGHAI_DEMO_STATIONS)


def test_load_stations_live_dedup_and_zero_power_filter(monkeypatch):
    """live 模式：跨锚点去重、过滤 0kW 换电站、按 station_id 稳定排序。"""
    import scripts.mock_sglang_server as mss
    from ev_charging.stations import charging_stations

    live = [
        {"id": "amap-B2", "name": "机场P4快充站", "lat": 31.15, "lon": 121.80,
         "max_power_kw": 120.0, "status": "available"},
        {"id": "amap-B1", "name": "蔚来换电站", "lat": 31.16, "lon": 121.81,
         "max_power_kw": 0.0, "status": "available"},  # 0kW 应被过滤
        {"id": "amap-B2", "name": "机场P4快充站", "lat": 31.15, "lon": 121.80,
         "max_power_kw": 120.0, "status": "available"},  # 重复锚点命中
        {"id": "amap-A9", "name": "迪士尼超充站", "lat": 31.14, "lon": 121.66,
         "max_power_kw": 240.0, "status": "available"},
    ]
    monkeypatch.setattr(mss, "_STATION_SOURCE", "live")
    monkeypatch.setattr(charging_stations, "fetch_stations", lambda **kw: list(live))
    stations = _load_stations()
    assert [s.station_id for s in stations] == ["amap-A9", "amap-B2"]
    assert all(s.rated_power_kw > 0 for s in stations)
    assert stations[1].charger_type == "fast"  # 120kW → fast
