"""EV 出行充电路径规划器：续航评估 + 充电时机决策 + 应急路径搜索。

三层决策（全部纯函数、确定性，无随机/时间因素）：

  ① 电量续航评估（VehicleProfile 能耗模型）
     实际续航 = 电池容量 × SOC ÷ 综合能耗（基础能耗 × 路况 × 天气 × 载重），
     并预留最低到站安全余量（reserve_soc）。

  ② 智能充电时机决策树（TripPlanner.assess）
     可用续航 ≥ 行程里程 → destination_charging（直达目的地后充电）
     可用续航 <  行程里程 → enroute_charging（应急充电规划，中途补电）

  ③ 应急充电路径规划（TripPlanner.plan_routes，Dijkstra 变种）
     节点 = 出发地 + 充电站 + 目的地；边权重 = 行驶 + 排队 + 充电的综合成本。
     每个充电站离站 SOC 固定充至 CHARGE_TARGET_SOC，因此边权重与路径无关，
     标准 Dijkstra 即为精确解。按三个目标各跑一遍：
       fewest_stops — 最少充电次数
       fastest      — 最短总时间（行驶+排队+充电）
       cheapest     — 最低充电费用（TariffModel 分时电价）

  VirtualPowerGrid 政策规则库（PolicyRuleEngine）在路径层同样生效：
    W07M02_RULE_0091 不可用站点不参与建图（硬约束）
    W07M02_RULE_0077 低电量（≤ 最低离站 SOC）时慢充站不参与应急补电

Usage:
    from ev_charging.recsys.trip_planner import TripPlanner

    planner = TripPlanner(stations=SHANGHAI_DEMO_STATIONS)
    trip = planner.assess(o_lat, o_lon, d_lat, d_lon, soc=40)
    if not trip.feasible:
        routes = planner.plan_routes(o_lat, o_lon, d_lat, d_lon, soc=15)
"""
from __future__ import annotations

import heapq
import logging
from dataclasses import dataclass
from typing import Optional, Sequence

from ev_charging.recsys.ci_forecast import get_provider
from ev_charging.recsys.policy_rules import PolicyRuleEngine, RuleHit
from ev_charging.recsys.station import Station, haversine_km
from ev_charging.recsys.tariff import TariffModel

logger = logging.getLogger(__name__)

# 直线距离 → 道路距离修正系数（城市路网绕行）
ROAD_DETOUR_FACTOR = 1.3
# 城市平均行驶速度（km/h），用于时间成本估算
AVG_SPEED_KMH = 40.0
# 应急补电目标 SOC（%）：补到该值后继续行程
CHARGE_TARGET_SOC = 80.0
# 桩型确定性排队等待（分钟）：热门超充排队更久
QUEUE_WAIT_MIN = {"slow": 5.0, "fast": 10.0, "ultra_fast": 15.0}
# 应急补电默认按平段电价立即执行（无实时钟，保证确定性）
DEFAULT_ENROUTE_HOUR = 12
# 目的地驻车充电判定半径（km，道路里程口径=直线×ROAD_DETOUR_FACTOR）：
# 末站距目的地在此范围内视为目的地停车场（如迪士尼申迪P4——私家车只能停到
# 这里，到站充电即完成行程）。乐园锚点在园区中心而停车场在园区边缘，
# 道路里程约 3km（直线约 2.3km），故取 3.0
DEST_PARK_RADIUS_KM = 3.0
# 到站可达性临界容差（%）：reserve_soc 本身已是保守安全余量，允许到站 SOC 略低于
# 名义余量（如 9.9% vs 10%）以吸收四舍五入/边界噪声，避免更近的目的地站因差零点
# 几个百分点被误判「够不到」。取 0.5（对 60kWh 电池约 0.3kWh≈2km 续航）。
REACH_SOC_TOLERANCE = 0.5


# ---------------------------------------------------------------------------
# 车辆能耗模型
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class VehicleProfile:
    """车辆能耗模型（路况/天气/载重乘性修正）。"""

    battery_kwh: float = 60.0  # 电池容量
    base_kwh_per_100km: float = 15.5  # 基础百公里能耗
    road_factor: float = 1.10  # 路况修正（城市拥堵）
    weather_factor: float = 1.05  # 天气修正（空调/低温）
    load_factor: float = 1.02  # 载重修正
    reserve_soc: float = 10.0  # 最低到站安全余量（%）

    @property
    def kwh_per_km(self) -> float:
        """综合能耗（kWh/km）。"""
        return (
            self.base_kwh_per_100km
            * self.road_factor
            * self.weather_factor
            * self.load_factor
            / 100.0
        )

    def range_km(self, soc: float, keep_reserve: bool = True) -> float:
        """SOC 对应的可用续航里程（默认扣除安全余量）。"""
        usable = soc - (self.reserve_soc if keep_reserve else 0.0)
        if usable <= 0:
            return 0.0
        return usable / 100.0 * self.battery_kwh / self.kwh_per_km

    def energy_kwh(self, km: float) -> float:
        """行驶 km 公里所需能量（kWh）。"""
        return km * self.kwh_per_km

    def soc_delta(self, km: float) -> float:
        """行驶 km 公里消耗的 SOC 百分点。"""
        return self.energy_kwh(km) / self.battery_kwh * 100.0


# ---------------------------------------------------------------------------
# 结果数据结构
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TripAssessment:
    """续航评估 + 充电时机决策结果。"""

    trip_km: float  # 道路里程（直线 × 绕行系数）
    range_km: float  # 当前 SOC 可用续航（已扣安全余量）
    energy_required_kwh: float  # 全程所需能量
    usable_kwh: float  # 可用能量（已扣安全余量）
    feasible: bool  # 电量是否充足
    margin_km: float  # 续航余量（负值 = 缺口）
    mode: str  # "destination_charging" | "enroute_charging"
    # 目的地驻车半径内可用充电站 id（目的地本身设有充电站时，如迪士尼申迪P4）；
    # 非空表示到站即完成行程、可直达充电，无需为继续行驶而中途补电
    dest_station_id: Optional[str] = None


@dataclass(frozen=True)
class ChargeStop:
    """路径上的一次补电停靠。"""

    station: Station
    leg_km: float  # 上一节点 → 本站的道路里程
    arrival_soc: float  # 到站 SOC（%）
    depart_soc: float  # 离站 SOC（%）
    charge_kwh: float  # 补电量
    charge_min: float  # 充电时长（分钟）
    wait_min: float  # 排队等待（分钟）
    hour: int  # 计价小时
    period: str  # peak/flat/valley
    cost_cny: float  # 本次补电费用
    carbon_kg: float  # 本次补电碳排
    green_ratio: float  # 补电时段绿电占比


@dataclass(frozen=True)
class RouteOption:
    """一条完整补电路径方案。"""

    objectives: tuple[str, ...]  # 满足的目标（去重合并）
    stops: tuple[ChargeStop, ...]
    final_leg_km: float  # 最后一站 → 目的地里程
    arrival_soc: float  # 到达目的地 SOC
    total_km: float
    total_min: float  # 行驶 + 排队 + 充电总分钟
    total_cost_cny: float
    total_charge_kwh: float
    used_reserve: bool  # 是否动用了安全余量（极端应急）
    dest_park: bool = False  # 末站即目的地停车场（≤DEST_PARK_RADIUS_KM），到站充电即完成行程


# ---------------------------------------------------------------------------
# 规划器
# ---------------------------------------------------------------------------


class TripPlanner:
    """充电路径规划器（纯确定性，可安全并发只读使用）。"""

    _OBJECTIVES = ("fewest_stops", "fastest", "cheapest")

    def __init__(
        self,
        stations: Sequence[Station],
        tariff: Optional[TariffModel] = None,
        ci_provider=None,
        policy: Optional[PolicyRuleEngine] = None,
        vehicle: Optional[VehicleProfile] = None,
    ):
        self._stations = tuple(stations)
        self._tariff = tariff or TariffModel()
        self._ci = ci_provider or get_provider()
        self._policy = policy or PolicyRuleEngine(tariff=self._tariff)
        self._vehicle = vehicle or VehicleProfile()

    @property
    def vehicle(self) -> VehicleProfile:
        return self._vehicle

    # ------------------------------------------------------------------
    # ① 续航评估 + ② 充电时机决策
    # ------------------------------------------------------------------

    def assess(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
        soc: float,
    ) -> TripAssessment:
        """评估当前电量能否直达目的地，输出充电时机决策。"""
        v = self._vehicle
        trip_km = round(
            haversine_km(origin_lat, origin_lon, dest_lat, dest_lon)
            * ROAD_DETOUR_FACTOR,
            1,
        )
        range_km = round(v.range_km(soc), 1)
        energy_required = round(v.energy_kwh(trip_km), 2)
        usable = round(max(0.0, soc - v.reserve_soc) / 100.0 * v.battery_kwh, 2)
        feasible = range_km >= trip_km
        dest_st = self.nearest_destination_station(dest_lat, dest_lon)
        return TripAssessment(
            trip_km=trip_km,
            range_km=range_km,
            energy_required_kwh=energy_required,
            usable_kwh=usable,
            feasible=feasible,
            margin_km=round(range_km - trip_km, 1),
            mode="destination_charging" if feasible else "enroute_charging",
            dest_station_id=dest_st.station_id if dest_st else None,
        )

    def nearest_destination_station(
        self, dest_lat: float, dest_lon: float
    ) -> Optional[Station]:
        """目的地驻车半径内最近的可用充电站（目的地本身设有充电站，如迪士尼申迪P4）。

        判定口径与 dest_park 一致：站点到目的地的道路里程（直线×绕行系数）
        ≤ DEST_PARK_RADIUS_KM 即视为「目的地充电站」——车辆直达该站充电即完成
        行程。同距离按 station_id 稳定选取以保证确定性；无匹配返回 None。
        """
        best: Optional[tuple[float, str, Station]] = None
        for s in self._stations:
            if not s.available:
                continue
            km = round(
                haversine_km(s.latitude, s.longitude, dest_lat, dest_lon)
                * ROAD_DETOUR_FACTOR,
                1,
            )
            if km <= DEST_PARK_RADIUS_KM:
                cand = (km, s.station_id, s)
                if best is None or cand < best:
                    best = cand
        return best[2] if best else None

    # ------------------------------------------------------------------
    # ③ 应急充电路径规划（Dijkstra 变种）
    # ------------------------------------------------------------------

    def plan_routes(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
        soc: float,
        charge_hour: int = DEFAULT_ENROUTE_HOUR,
    ) -> list[RouteOption]:
        """按三个目标各求一条最优补电路径，去重后返回。

        每个充电站离站 SOC 固定为 CHARGE_TARGET_SOC，因此每条边的
        （可行性, 权重）只取决于边的两端，标准 Dijkstra 即为精确解。
        先按保留安全余量建图；无可行路径时放开余量重试（used_reserve）。
        """
        stations, _hits = self._policy.filter_route_stations(self._stations, soc=soc)
        if not stations:
            return []

        results: dict[tuple[str, ...], RouteOption] = {}
        for keep_reserve in (True, False):
            for objective in self._OBJECTIVES:
                route = self._dijkstra(
                    origin_lat, origin_lon, dest_lat, dest_lon,
                    soc, stations, objective, charge_hour,
                    keep_reserve=keep_reserve,
                )
                if route is None:
                    continue
                key = tuple(s.station.station_id for s in route.stops)
                if key in results:
                    prev = results[key]
                    if objective not in prev.objectives:
                        results[key] = RouteOption(
                            objectives=prev.objectives + (objective,),
                            stops=prev.stops,
                            final_leg_km=prev.final_leg_km,
                            arrival_soc=prev.arrival_soc,
                            total_km=prev.total_km,
                            total_min=prev.total_min,
                            total_cost_cny=prev.total_cost_cny,
                            total_charge_kwh=prev.total_charge_kwh,
                            used_reserve=prev.used_reserve,
                            dest_park=prev.dest_park,
                        )
                else:
                    results[key] = route
            if results:  # 有余量方案就不再降级
                break
        return list(results.values())

    # ------------------------------------------------------------------
    # ④ 目的地充电站直达方案（目的地本身设有充电站）
    # ------------------------------------------------------------------

    def plan_destination_charge(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
        soc: float,
        charge_hour: int = DEFAULT_ENROUTE_HOUR,
        target_soc: float = 100.0,
    ) -> Optional[RouteOption]:
        """目的地充电站直达方案：直达目的地充电站并充至 target_soc（默认满电）。

        在目的地驻车半径内、按「离目的地由近到远」遍历可用站，返回第一个当前
        电量足以直达（保留安全余量）的站的单站方案——既让终点尽量贴近真实
        目的地，又保证够电开到。若半径内无可用站、或所有目的地站直达都不够电，
        返回 None（交由 plan_routes 走应急补电）。因到站即完成行程，方案无中途
        补电、终点后续里程为 0，全程时间 = 直达车程 + 排队 + 充电，纳入既有框架。

        注：不能只取「离目的地最近的那一个站」——最近站可能离起点过远而当前
        电量够不到（如迪士尼锚点周边站离浦东机场约 19km、到站已低于余量），而
        稍远一点的目的地站（如申迪P4）反而够得到，必须逐个筛选可直达者。
        """
        v = self._vehicle
        candidates: list[tuple[float, str, Station]] = []
        for s in self._stations:
            if not s.available:
                continue
            dest_km = round(
                haversine_km(s.latitude, s.longitude, dest_lat, dest_lon)
                * ROAD_DETOUR_FACTOR,
                1,
            )
            if dest_km <= DEST_PARK_RADIUS_KM:
                candidates.append((dest_km, s.station_id, s))
        candidates.sort(key=lambda c: (c[0], c[1]))
        for _dest_km, _sid, dest_st in candidates:
            km = round(
                haversine_km(
                    origin_lat, origin_lon, dest_st.latitude, dest_st.longitude
                )
                * ROAD_DETOUR_FACTOR,
                1,
            )
            arrival = round(soc - v.soc_delta(km), 1)
            if arrival < v.reserve_soc - REACH_SOC_TOLERANCE:
                continue  # 该目的地站直达不够电，尝试稍远但够得到的目的地站
            stop = self._make_stop(
                dest_st, km, arrival, charge_hour, target_soc=target_soc
            )
            drive_min = km / AVG_SPEED_KMH * 60.0
            return RouteOption(
                objectives=("destination",),
                stops=(stop,),
                final_leg_km=0.0,
                arrival_soc=round(target_soc, 1),
                total_km=round(km, 1),
                total_min=round(drive_min + stop.wait_min + stop.charge_min, 1),
                total_cost_cny=stop.cost_cny,
                total_charge_kwh=stop.charge_kwh,
                used_reserve=False,
                dest_park=True,
            )
        return None  # 无可直达的目的地充电站 → 交由 plan_routes 应急补电

    def _make_stop(
        self,
        station: Station,
        leg_km: float,
        arrival_soc: float,
        hour: int,
        target_soc: float = CHARGE_TARGET_SOC,
    ) -> ChargeStop:
        """构造一次补电停靠（默认充至 CHARGE_TARGET_SOC；目的地充电站充至满电）。"""
        v = self._vehicle
        charge_kwh = round(
            max(0.0, target_soc - arrival_soc) / 100.0 * v.battery_kwh, 2
        )
        charge_min = round(charge_kwh / station.rated_power_kw * 60.0, 1)
        estimate = self._tariff.estimate_cost(
            kwh=charge_kwh, hour=hour, region=station.region
        )
        ci = self._ci.get_ci(hour, station.region)
        return ChargeStop(
            station=station,
            leg_km=round(leg_km, 1),
            arrival_soc=round(arrival_soc, 1),
            depart_soc=round(target_soc, 1),
            charge_kwh=charge_kwh,
            charge_min=charge_min,
            wait_min=QUEUE_WAIT_MIN.get(station.charger_type, 10.0),
            hour=hour,
            period=estimate.period,
            cost_cny=round(estimate.cost_cny, 2),
            carbon_kg=round(ci.ci_g_kwh * charge_kwh / 1000.0, 3),
            green_ratio=ci.green_ratio,
        )

    def _dijkstra(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
        soc: float,
        stations: Sequence[Station],
        objective: str,
        charge_hour: int,
        keep_reserve: bool,
    ) -> Optional[RouteOption]:
        """单目标 Dijkstra：节点 0=出发地，1..n=充电站，n+1=目的地。"""
        v = self._vehicle
        n = len(stations)
        origin_idx, dest_idx = 0, n + 1
        coords = (
            [(origin_lat, origin_lon)]
            + [(s.latitude, s.longitude) for s in stations]
            + [(dest_lat, dest_lon)]
        )

        def road_km(a: int, b: int) -> float:
            la, lo = coords[a]
            lb, lob = coords[b]
            return haversine_km(la, lo, lb, lob) * ROAD_DETOUR_FACTOR

        def depart_soc(node: int) -> float:
            return soc if node == origin_idx else CHARGE_TARGET_SOC

        reserve = v.reserve_soc if keep_reserve else 0.0

        def edge(a: int, b: int) -> Optional[tuple[float, float]]:
            """可行边 → (权重, 到达 SOC)；不可行 → None。"""
            if a == b or b == origin_idx or a == dest_idx:
                return None
            if a == origin_idx and b == dest_idx:
                # 应急补电路径至少含一站：能否直达由 assess 决策，
                # 此处禁止零补电直达边，避免放开余量后产出空方案
                return None
            km = road_km(a, b)
            arrival = depart_soc(a) - v.soc_delta(km)
            if arrival < reserve:
                return None
            drive_min = km / AVG_SPEED_KMH * 60.0
            if b == dest_idx:  # 终点无充电成本
                if objective == "cheapest":
                    return km * 0.01, arrival
                if objective == "fewest_stops":
                    return km * 0.001, arrival
                return drive_min, arrival
            stop = self._make_stop(stations[b - 1], km, arrival, charge_hour)
            if objective == "fewest_stops":
                return 1000.0 + km * 0.001, arrival
            if objective == "cheapest":
                return stop.cost_cny + km * 0.01, arrival
            return drive_min + stop.wait_min + stop.charge_min, arrival

        # 标准 Dijkstra（节点数 ≤ 站点数+2，O(n²logn) 足够）
        inf = float("inf")
        dist = [inf] * (n + 2)
        prev: list[Optional[int]] = [None] * (n + 2)
        dist[origin_idx] = 0.0
        heap: list[tuple[float, int]] = [(0.0, origin_idx)]
        visited: set[int] = set()
        while heap:
            d, u = heapq.heappop(heap)
            if u in visited:
                continue
            visited.add(u)
            if u == dest_idx:
                break
            for w in range(n + 2):
                e = edge(u, w)
                if e is None:
                    continue
                nd = d + e[0]
                if nd < dist[w] - 1e-12:
                    dist[w] = nd
                    prev[w] = u
                    heapq.heappush(heap, (nd, w))

        if dist[dest_idx] == inf:
            return None

        # 回溯路径并重放各段，产出 ChargeStop 明细
        path: list[int] = []
        node: Optional[int] = dest_idx
        while node is not None:
            path.append(node)
            node = prev[node]
        path.reverse()

        stops: list[ChargeStop] = []
        total_km = total_min = total_cost = total_kwh = 0.0
        cur_soc = soc
        for a, b in zip(path, path[1:]):
            km = road_km(a, b)
            arrival = cur_soc - v.soc_delta(km)
            total_km += km
            total_min += km / AVG_SPEED_KMH * 60.0
            if b == dest_idx:
                final_leg, cur_soc = km, arrival
                continue
            stop = self._make_stop(stations[b - 1], km, arrival, charge_hour)
            stops.append(stop)
            total_min += stop.wait_min + stop.charge_min
            total_cost += stop.cost_cny
            total_kwh += stop.charge_kwh
            cur_soc = stop.depart_soc
        return RouteOption(
            objectives=(objective,),
            stops=tuple(stops),
            final_leg_km=round(final_leg, 1),
            arrival_soc=round(cur_soc, 1),
            total_km=round(total_km, 1),
            total_min=round(total_min, 1),
            total_cost_cny=round(total_cost, 2),
            total_charge_kwh=round(total_kwh, 2),
            used_reserve=not keep_reserve,
            dest_park=bool(stops) and round(final_leg, 1) <= DEST_PARK_RADIUS_KM,
        )
