"""推荐系统驱动的充电调度适配器。

将仿真充电会话转为 CandidatePlan 候选集，调用项目真实推荐引擎
（ChargingOptimizer）选最优充电时刻，返回推荐方案碳排放。

这是 S2-4 CO₂ 减排评估与推荐系统的桥接层——减排率反映推荐系统的
真实决策效果，而非脱离系统的 oracle 上界。
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from ev_charging.recsys.optimizer import CandidatePlan, ChargingOptimizer
from ev_charging.recsys.policy_rules import PolicyRuleEngine
from ev_charging.recsys.profile import BaseProfile
from ev_charging.recsys.strategy_adjuster import ProfileBasedStrategyAdjuster
from ev_charging.recsys.station import Station

logger = logging.getLogger(__name__)

# 默认虚拟站的桩数（模拟评估场景）
_DEFAULT_CONNECTOR_COUNT = 20


class RecoDispatcher:
    """用推荐系统对每个会话选最优充电时刻。

    对给定会话（到达时刻、电量、停车窗口），生成停车窗口内的半小时
    CandidatePlan，先经过 VirtualPowerGrid 规则过滤/调分，再由
    ChargingOptimizer 取 top-1，返回其 carbon_kg 和对应的 CI。
    """

    def __init__(
        self,
        ci: pd.DataFrame,
        optimizer: Optional[ChargingOptimizer] = None,
        region: str = "shanghai_public",
        profile: Optional[BaseProfile] = None,
        policy: Optional[PolicyRuleEngine] = None,
        slot_minutes: int = 30,
    ) -> None:
        """初始化推荐调度器。

        Args:
            ci: 碳强度序列（timestamp, intensity_forecast, intensity_actual）
            optimizer: 推荐引擎实例。None 则用默认权重创建。
            region: 电价 region（用于 TariffModel 估算费用）
        """
        self.ci = ci.copy()
        self.ci["timestamp"] = pd.to_datetime(self.ci["timestamp"], utc=True)
        if "intensity_actual" not in self.ci.columns:
            raise ValueError("CI 表必须包含 intensity_actual 回测列")
        if "intensity_forecast" not in self.ci.columns:
            logger.warning(
                "CI 表缺少 intensity_forecast；将使用 actual 作为兼容回退，"
                "该模式不适合作为无泄漏生产验收"
            )
            self.ci["intensity_forecast"] = self.ci["intensity_actual"]
        self.ci = self.ci.dropna(
            subset=["intensity_actual", "intensity_forecast"]
        ).sort_values("timestamp").reset_index(drop=True)
        self._ci_ns = self.ci["timestamp"].astype("int64").to_numpy()
        self._actual_values = self.ci["intensity_actual"].to_numpy(dtype=float)
        self._forecast_values = self.ci["intensity_forecast"].to_numpy(dtype=float)
        self.forecast_source = (
            "intensity_forecast"
            if "intensity_forecast" in ci.columns
            else "compatibility_actual_fallback"
        )
        self.profile = profile or BaseProfile(
            user_id="co2-reduction-benchmark",
            dynamic_features={
                "carbon_sensitivity": 0.99,
                "cost_sensitivity": 0.005,
                "time_sensitivity": 0.005,
            },
        )
        self.policy = policy or PolicyRuleEngine()
        self.slot_minutes = max(5, int(slot_minutes))
        self.optimizer = optimizer or self._build_default_optimizer()
        self.region = region
        # 预建一个虚拟 Station（减排评估不关心具体站点，只关心时刻选择）
        self._station = Station(
            station_id="RECO_EVAL",
            name="推荐评估虚拟站",
            latitude=55.95,
            longitude=-3.18,
            rated_power_kw=7.0,
            region=region,
        )
        # 占用预测器：为 availability 维度提供真实数据
        # ST-GNN 需要历史占用序列，减排评估无此数据，用统计估算器按 hour 给占用率
        self._occupancy_estimator = None
        try:
            from ev_charging.forecasting.occupancy_predictor import StatisticalOccupancyEstimator
            self._occupancy_estimator = StatisticalOccupancyEstimator()
        except Exception as exc:
            logger.warning("占用估算器初始化失败: %s", exc)

    def _build_default_optimizer(self) -> ChargingOptimizer:
        """构造真正消费用户画像的推荐引擎。"""
        params = ProfileBasedStrategyAdjuster().adjust_optimizer_params(
            self.profile,
            base_params={"pareto_top_k": 5},
        )
        # For this KPI the profile controls the carbon/cost/time trade-off,
        # while the optimizer remains the production deterministic engine.
        return ChargingOptimizer(**params, baseline_ci=800.0)

    def _value_at(self, ts: pd.Timestamp, values: np.ndarray) -> float:
        """取离 ts 最近的序列值。"""
        if len(self._ci_ns) == 0:
            return 0.0
        target = pd.Timestamp(ts).value
        pos = int(np.searchsorted(self._ci_ns, target, side="left"))
        if pos <= 0:
            return float(values[0])
        if pos >= len(self._ci_ns):
            return float(values[-1])
        left = pos - 1
        right = pos
        chosen = left if target - self._ci_ns[left] <= self._ci_ns[right] - target else right
        return float(values[chosen])

    def _actual_at(self, ts: pd.Timestamp) -> float:
        return self._value_at(ts, self._actual_values)

    def _forecast_at(self, ts: pd.Timestamp) -> float:
        return self._value_at(ts, self._forecast_values)

    def recommend(
        self,
        start: pd.Timestamp,
        energy_kwh: float,
        window_hours: float,
    ) -> dict:
        """对单个会话调用推荐系统选最优充电时刻。

        Args:
            start: 会话到达时刻
            energy_kwh: 充电量
            window_hours: 移峰窗口上限（用户愿意停留的时间）

        Returns:
            {
                "baseline_ci": 到达时刻实际 CI（仅回测）,
                "baseline_forecast_ci": 到达时刻预测 CI,
                "recommended_timestamp": 推荐时刻,
                "predicted_recommended_ci": 推荐时刻预测 CI（用于决策）,
                "recommended_ci": 推荐时刻实际 CI（仅回测）,
                "recommended_carbon_kg": 推荐方案实际碳排放（仅回测）,
                "reduction_pct": 基于实际 CI 的回测减排率,
            }
        """
        baseline_actual_ci = self._actual_at(start)
        baseline_forecast_ci = self._forecast_at(start)
        baseline_actual_carbon = baseline_actual_ci * energy_kwh / 1000.0

        # 严格使用调用方给定的有效窗口；这里不能再套用旧的 8h 上限。
        window_end = start + pd.Timedelta(hours=max(0.0, float(window_hours)))
        candidates: list[CandidatePlan] = []
        candidate_times: list[tuple[pd.Timestamp, CandidatePlan]] = []
        # 使用 30 分钟候选粒度，避免整点采样漏掉 2h 窗口中的低碳槽位。
        cur = start
        while cur <= window_end:
            # Decision signal: future forecast only. Actual CI is never used
            # to rank candidates.
            forecast_ci = self._forecast_at(cur)
            # 用占用预测/估算填充 availability 维度
            hour = int(cur.hour)
            if self._occupancy_estimator is not None:
                avail = self._occupancy_estimator.estimate_available(
                    hour=hour,
                    connector_count=_DEFAULT_CONNECTOR_COUNT,
                    seed=int(start.timestamp()),
                )
            else:
                avail = _DEFAULT_CONNECTOR_COUNT
            plan = CandidatePlan(
                    station=self._station,
                    hour=hour,
                    kwh=energy_kwh,
                    ci_g_kwh=forecast_ci,
                    available_connectors=avail,
                    connector_count=_DEFAULT_CONNECTOR_COUNT,
                    duration_hours=energy_kwh / self._station.rated_power_kw,
                )
            candidates.append(plan)
            candidate_times.append((cur, plan))
            cur = cur + pd.Timedelta(minutes=self.slot_minutes)

        if not candidates:
            return {
                "baseline_ci": round(baseline_actual_ci, 4),
                "baseline_forecast_ci": round(baseline_forecast_ci, 4),
                "baseline_carbon_kg": round(baseline_actual_carbon, 6),
                "recommended_hour": start.hour,
                "recommended_timestamp": start.isoformat(),
                "predicted_recommended_ci": round(baseline_forecast_ci, 4),
                "recommended_ci": round(baseline_actual_ci, 4),
                "recommended_carbon_kg": round(baseline_actual_carbon, 6),
                "reduction_pct": 0.0,
                "forecast_source": self.forecast_source,
            }

        # VirtualPowerGrid HARD 规则先过滤，SOFT 规则再调分。
        candidates, _ = self.policy.filter_plans(candidates)
        if not candidates:
            return {
                "baseline_ci": round(baseline_actual_ci, 4),
                "baseline_forecast_ci": round(baseline_forecast_ci, 4),
                "baseline_carbon_kg": round(baseline_actual_carbon, 6),
                "recommended_hour": start.hour,
                "recommended_timestamp": start.isoformat(),
                "predicted_recommended_ci": round(baseline_forecast_ci, 4),
                "recommended_ci": round(baseline_actual_ci, 4),
                "recommended_carbon_kg": round(baseline_actual_carbon, 6),
                "reduction_pct": 0.0,
                "forecast_source": self.forecast_source,
            }
        result = self.optimizer.rank(candidates)
        adjusted = self.policy.adjust_ranked(result.ranked)
        top = adjusted[0][0]

        selected_timestamp = start + pd.Timedelta(
            minutes=(top.hour * 60 - start.hour * 60)
        )
        # Candidate hour is insufficient across midnight. Recover the exact
        # selected timestamp from the generated candidate list by matching the
        # selected plan identity.
        for candidate_ts, candidate in candidate_times:
            if candidate is top.plan:
                selected_timestamp = candidate_ts
                break
        predicted_recommended_ci = float(top.carbon_intensity_g_kwh)
        recommended_actual_ci = self._actual_at(selected_timestamp)
        recommended_actual_carbon = recommended_actual_ci * energy_kwh / 1000.0
        reduction = (
            (baseline_actual_carbon - recommended_actual_carbon)
            / baseline_actual_carbon * 100
            if baseline_actual_carbon > 0 else 0.0
        )

        return {
            "baseline_ci": round(baseline_actual_ci, 4),
            "baseline_forecast_ci": round(baseline_forecast_ci, 4),
            "baseline_carbon_kg": round(baseline_actual_carbon, 6),
            "recommended_hour": top.hour,
            "recommended_timestamp": selected_timestamp.isoformat(),
            "predicted_recommended_ci": round(predicted_recommended_ci, 4),
            "recommended_ci": round(recommended_actual_ci, 4),
            "recommended_carbon_kg": round(recommended_actual_carbon, 6),
            "reduction_pct": round(reduction, 4),
            "forecast_source": self.forecast_source,
        }
