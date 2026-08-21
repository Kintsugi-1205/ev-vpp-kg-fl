"""VirtualPowerGrid 政策规则库接入层（policy_rule_handoff 投影包）。

数据来源（已 vendor 到 config/policy_rules/）：
  https://github.com/TSqqqq/VirtualPowerGrid
  policy_rule_handoff/week_08_2026-06-20_to_2026-06-26/
      m01_external_handoff_asset_bundle/

  - policy_projection_bundle_week07_supplement.json — 79 条可执行投影规则
    （HARD 48 / SOFT 31，dispatch_interface 五分类）
  - stage1_rule_card_library_310.csv — 310 条规则卡（人读口径，不参与计算）

接入策略与交接包边界声明一致（「不代表所有 310 条规则已全量自动参与
调度」）：只把能落到充电推荐场景的规则显式绑定到引擎行为，其余规则
保持 inert（加载但不触发）。绑定表：

  硬约束（候选过滤，eligibility_checks / hard_constraints，同时作用于
  计划层 filter_plans 与路径层 filter_route_stations）：
    W07M02_RULE_0091  调度不得超过站点并发功率上限 → 站点不可用即排除
    W07M02_RULE_0077  车辆最低离站 SOC 约束 → 低电量(≤20%)排除慢充计划

  软规则（排序调分，reward_terms；delta 叠加到 UnifiedScorer score，
  越低越好，负值 = 优先）：
    W07M02_RULE_0081  低谷时段优先安排补能           → 谷段 -0.04
    W07M02_RULE_0083  提高低碳电源权重               → -0.06 × green_ratio
    W07M02_RULE_0094  优先吸收弃风弃光电量           → 高绿电长时段再 -0.02

  提示类（卡片/文案透出，cost_terms）：
    W07M02_RULE_0065  Tesla 充满 20 分钟内驶离免超时占用费
    W07M02_RULE_0067  超充结束 15 分钟未归还充电枪触发占用费

全部计算纯函数、确定性，无随机/时间因素。

Usage:
    from ev_charging.recsys.policy_rules import PolicyRuleEngine

    engine = PolicyRuleEngine(tariff=TariffModel())
    kept, hard_hits = engine.filter_plans(plans, soc=15)
    adjusted = engine.adjust_ranked(optimizer.rank(kept).ranked)
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

from ev_charging.recsys.optimizer import CandidatePlan, RankedPlan
from ev_charging.recsys.station import Station
from ev_charging.recsys.tariff import TariffModel

logger = logging.getLogger(__name__)

_DEFAULT_BUNDLE = (
    Path(__file__).resolve().parent
    / "config"
    / "policy_rules"
    / "policy_projection_bundle_week07_supplement.json"
)

# 310 条规则卡全量口径（stage1_rule_card_library_310.csv），仅用于 stats 透出
_RULE_CARD_TOTAL = 310

# 低电量阈值（%）：低于该值时按 W07M02_RULE_0077 排除慢充计划
_LOW_SOC_THRESHOLD = 20

# 软规则调分幅度（叠加到 UnifiedScorer 归一化 score，越低越好）
_VALLEY_BONUS = -0.04  # W07M02_RULE_0081
_GREEN_WEIGHT_BONUS = -0.06  # W07M02_RULE_0083（× green_ratio）
_CURTAILMENT_BONUS = -0.02  # W07M02_RULE_0094
_CURTAILMENT_MIN_GREEN = 0.8
_CURTAILMENT_MIN_HOURS = 1.0


@dataclass(frozen=True)
class RuleHit:
    """一条规则在某个计划/站点上的命中记录。"""

    policy_id: str  # 投影包 policy_id（如 W07M02_RULE_0081）
    rule_name: str  # 投影包 rule_name
    rule_strength: str  # "HARD" | "SOFT"
    dispatch_interface: str  # hard_constraints / eligibility_checks / ...
    effect: str  # "exclude" | "score_delta" | "advisory"
    score_delta: float  # effect=score_delta 时的调分值，其余为 0
    detail: str  # 面向用户的中文说明


class PolicyRuleEngine:
    """加载 VirtualPowerGrid 投影包并将适用规则绑定到推荐链路。

    纯确定性计算，可安全并发只读使用。
    """

    def __init__(
        self,
        bundle_path: Optional[Path] = None,
        tariff: Optional[TariffModel] = None,
    ):
        path = bundle_path or _DEFAULT_BUNDLE
        with open(path, "r", encoding="utf-8") as f:
            bundle = json.load(f)

        self._tariff = tariff or TariffModel()
        self._bundle_id: str = bundle.get("bundle_id", "")

        # outcomes 按 outcome_id 索引，取 dispatch_interface 归类
        outcomes = {
            o["outcome_id"]: o for o in bundle.get("outcomes", [])
        }

        # policy_id → 规则记录（合并首个 outcome 的 dispatch_interface）
        self._rules: dict[str, dict] = {}
        for rule in bundle.get("policy_rules", []):
            record = dict(rule)
            interface = ""
            for oid in rule.get("outcome_binding_ids", []):
                outcome = outcomes.get(oid)
                if outcome:
                    interface = (
                        outcome.get("parameters", {}).get("dispatch_interface", "")
                    )
                    break
            record["dispatch_interface"] = interface
            self._rules[rule["policy_id"]] = record

        hard = sum(
            1 for r in self._rules.values() if r.get("rule_strength") == "HARD"
        )
        logger.info(
            "PolicyRuleEngine: bundle=%s rules=%d (HARD=%d SOFT=%d)",
            self._bundle_id, len(self._rules), hard, len(self._rules) - hard,
        )

    # ------------------------------------------------------------------
    # 元信息
    # ------------------------------------------------------------------

    @property
    def min_departure_soc(self) -> int:
        """W07M02_RULE_0077 约定的最低离站 SOC 阈值（%，供路径规划层引用）。"""
        return _LOW_SOC_THRESHOLD

    @property
    def stats(self) -> dict:
        """规则库口径（供回复文案透出）。"""
        hard = sum(
            1 for r in self._rules.values() if r.get("rule_strength") == "HARD"
        )
        return {
            "bundle_id": self._bundle_id,
            "projection_rules": len(self._rules),
            "hard_rules": hard,
            "soft_rules": len(self._rules) - hard,
            "rule_cards": _RULE_CARD_TOTAL,
        }

    def _hit(
        self,
        policy_id: str,
        effect: str,
        detail: str,
        score_delta: float = 0.0,
    ) -> Optional[RuleHit]:
        """由 policy_id 构造 RuleHit；投影包中缺失该规则时优雅跳过。"""
        rule = self._rules.get(policy_id)
        if rule is None:
            return None
        return RuleHit(
            policy_id=policy_id,
            rule_name=rule.get("rule_name", policy_id),
            rule_strength=rule.get("rule_strength", ""),
            dispatch_interface=rule.get("dispatch_interface", ""),
            effect=effect,
            score_delta=round(score_delta, 6),
            detail=detail,
        )

    # ------------------------------------------------------------------
    # 硬约束：候选过滤（hard_constraints / eligibility_checks）
    # ------------------------------------------------------------------

    def filter_plans(
        self,
        plans: Sequence[CandidatePlan],
        soc: Optional[int] = None,
    ) -> tuple[list[CandidatePlan], list[RuleHit]]:
        """按 HARD 规则过滤候选计划。

        Returns:
            (保留的计划, 命中记录)；hits 按 (policy_id, station_id) 去重。
        """
        kept: list[CandidatePlan] = []
        hits: list[RuleHit] = []
        seen: set[tuple[str, str]] = set()

        def _record(hit: Optional[RuleHit], station_id: str) -> None:
            if hit is None:
                return
            key = (hit.policy_id, station_id)
            if key not in seen:
                seen.add(key)
                hits.append(hit)

        for plan in plans:
            st = plan.station
            # W07M02_RULE_0091：站点并发功率已满/不可用 → 不得调度
            if not st.available:
                _record(
                    self._hit(
                        "W07M02_RULE_0091",
                        "exclude",
                        f"「{st.name}」当前不可用（站点并发功率上限约束），已排除",
                    ),
                    st.station_id,
                )
                continue
            # W07M02_RULE_0077：低电量须保障最低离站 SOC，排除慢充计划
            if (
                soc is not None
                and soc <= _LOW_SOC_THRESHOLD
                and st.charger_type == "slow"
            ):
                _record(
                    self._hit(
                        "W07M02_RULE_0077",
                        "exclude",
                        f"电量 {soc}% 触发最低离站 SOC 约束，慢充「{st.name}」已排除",
                    ),
                    st.station_id,
                )
                continue
            kept.append(plan)
        return kept, hits

    def filter_route_stations(
        self,
        stations: Sequence[Station],
        soc: Optional[int] = None,
    ) -> tuple[list[Station], list[RuleHit]]:
        """路径规划层的 HARD 规则过滤（站点粒度，供 TripPlanner 建图）。

        与 filter_plans 同一套规则绑定：
          W07M02_RULE_0091 不可用站点不参与建图
          W07M02_RULE_0077 低电量时慢充站不参与应急补电
        """
        kept: list[Station] = []
        hits: list[RuleHit] = []
        for st in stations:
            if not st.available:
                hit = self._hit(
                    "W07M02_RULE_0091",
                    "exclude",
                    f"「{st.name}」当前不可用（站点并发功率上限约束），不参与路径规划",
                )
                if hit:
                    hits.append(hit)
                continue
            if (
                soc is not None
                and soc <= _LOW_SOC_THRESHOLD
                and st.charger_type == "slow"
            ):
                hit = self._hit(
                    "W07M02_RULE_0077",
                    "exclude",
                    f"电量 {soc}% 触发最低离站 SOC 约束，慢充「{st.name}」不参与应急补电",
                )
                if hit:
                    hits.append(hit)
                continue
            kept.append(st)
        return kept, hits

    # ------------------------------------------------------------------
    # 软规则：排序调分（reward_terms）
    # ------------------------------------------------------------------

    def score_adjustment(
        self, plan: CandidatePlan
    ) -> tuple[float, list[RuleHit]]:
        """计算单个计划的 SOFT 规则调分（负 delta = 优先）。"""
        delta = 0.0
        hits: list[RuleHit] = []

        # W07M02_RULE_0081：低谷时段优先安排补能
        period = self._tariff.get_period(plan.hour, plan.station.region)
        if period.name == "valley":
            hit = self._hit(
                "W07M02_RULE_0081",
                "score_delta",
                f"{plan.hour:02d}点为低谷时段，政策鼓励优先补能",
                score_delta=_VALLEY_BONUS,
            )
            if hit:
                delta += hit.score_delta
                hits.append(hit)

        # W07M02_RULE_0083：提高低碳电源（绿电/储能/V2G）权重
        if plan.green_ratio > 0:
            bonus = _GREEN_WEIGHT_BONUS * plan.green_ratio
            hit = self._hit(
                "W07M02_RULE_0083",
                "score_delta",
                f"绿电占比 {plan.green_ratio:.0%}，低碳电源权重上调",
                score_delta=bonus,
            )
            if hit:
                delta += hit.score_delta
                hits.append(hit)

        # W07M02_RULE_0094：高绿电 + 长时段充电优先吸收弃风弃光
        if (
            plan.green_ratio >= _CURTAILMENT_MIN_GREEN
            and plan.estimated_duration_hours >= _CURTAILMENT_MIN_HOURS
        ):
            hit = self._hit(
                "W07M02_RULE_0094",
                "score_delta",
                "高绿电长时段充电，优先吸收弃风弃光电量",
                score_delta=_CURTAILMENT_BONUS,
            )
            if hit:
                delta += hit.score_delta
                hits.append(hit)

        return round(delta, 6), hits

    def adjust_ranked(
        self, ranked: Sequence[RankedPlan]
    ) -> list[tuple[RankedPlan, float, list[RuleHit]]]:
        """对引擎排序结果叠加 SOFT 调分并按调整后 score 重排（稳定排序）。"""
        adjusted: list[tuple[RankedPlan, float, list[RuleHit]]] = []
        for r in ranked:
            delta, hits = self.score_adjustment(r.plan)
            adjusted.append((r, round(r.score + delta, 6), hits))
        adjusted.sort(key=lambda item: item[1])
        return adjusted

    # ------------------------------------------------------------------
    # 提示类：卡片/文案透出（cost_terms）
    # ------------------------------------------------------------------

    def advisories(self, station: Station) -> list[RuleHit]:
        """所选站点适用的占位费提示（不影响排序）。"""
        hits: list[RuleHit] = []
        if station.charger_type in ("fast", "ultra_fast"):
            for policy_id, detail in (
                (
                    "W07M02_RULE_0065",
                    "充满后 20 分钟内驶离可免超时占用费",
                ),
                (
                    "W07M02_RULE_0067",
                    "充电结束请在 15 分钟内归还充电枪，避免触发占用费",
                ),
            ):
                hit = self._hit(policy_id, "advisory", detail)
                if hit:
                    hits.append(hit)
        return hits
