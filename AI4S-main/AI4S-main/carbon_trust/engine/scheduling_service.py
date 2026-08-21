"""碳调度与费用评估服务（生产级）。

职责：
- 基于模型预测为真实会话选择未来 24 小时低碳充电时段；
- 用实际 NESO 碳强度回算基线/优化碳排放；
- 评估静态费率下的费用（明确不伪造 TOU 节约）。

依赖注入：
    SchedulingService(unified, model, sessions) —— 数据由调用方注入。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from carbon_trust.engine.pipeline_metrics import cost_metrics, scheduling_metrics
from carbon_trust.engine.ridge_forecast import NumpyRidgeModel


class SchedulingError(RuntimeError):
    """调度评估参数错误。"""


class SchedulingService:
    """基于预测选时并进行碳排/费用评估。"""

    def __init__(
        self,
        unified: pd.DataFrame,
        model: NumpyRidgeModel,
        sessions: pd.DataFrame,
        window_hours: int = 24,
    ) -> None:
        if unified.empty or sessions.empty:
            raise SchedulingError("统一表和会话表不能为空")
        self.unified = unified.copy().sort_values("timestamp").reset_index(drop=True)
        self.model = model
        self.sessions = sessions
        self.window_hours = int(window_hours)

    def evaluate_carbon(self) -> tuple[dict, pd.DataFrame]:
        """计算减排指标并返回会话级明细。"""
        grid = self.unified.copy()
        grid["prediction"] = self.model.predict(grid)
        grid = grid.dropna(subset=["intensity_actual", "prediction"]).reset_index(drop=True)

        rows = []
        for _, session in self.sessions.iterrows():
            raw_start = pd.Timestamp(session["Start"])
            start = raw_start.tz_convert("UTC") if raw_start.tzinfo is not None else raw_start.tz_localize("UTC")
            candidates = grid[
                (grid["timestamp"] >= start)
                & (grid["timestamp"] <= start + pd.Timedelta(hours=self.window_hours))
            ]
            if candidates.empty:
                continue
            baseline_idx = (grid["timestamp"] - start).abs().idxmin()
            baseline_ci = float(grid.loc[baseline_idx, "intensity_actual"])
            chosen = candidates.loc[candidates["prediction"].idxmin()]
            rows.append({
                "start": start.isoformat(),
                "energy_kwh": float(session["Consumed(kWh)"]),
                "baseline_ci": baseline_ci,
                "optimized_ci": float(chosen["intensity_actual"]),
                "chosen_timestamp": chosen["timestamp"].isoformat(),
                "predicted_ci": float(chosen["prediction"]),
            })

        detail = pd.DataFrame(rows)
        if detail.empty:
            return {"n_sessions": 0, "status": "NOT_ASSESSABLE"}, detail
        metrics = scheduling_metrics(detail["energy_kwh"], detail["baseline_ci"], detail["optimized_ci"])
        metrics["status"] = "ASSESSED"
        return metrics, detail

    def evaluate_costs(self, raw_dir: Path | str) -> dict:
        """评估费用。真实 GridCharge 为静态费率，不做 TOU 节约推算。"""
        infra_paths = list(Path(raw_dir).glob("**/charging_infrastructure.csv"))
        if not infra_paths:
            return {"n_sessions": 0, "status": "NOT_ASSESSABLE",
                    "reason": "GridCharge infrastructure file was not downloaded"}
        infra = pd.concat([pd.read_csv(path) for path in infra_paths], ignore_index=True)
        infra["CP ID"] = infra["CP ID"].astype(str)
        infra = infra.drop_duplicates(subset=["CP ID"], keep="first")
        session_cp = self.sessions["CP ID"].astype(str)
        joined = self.sessions.assign(cp_key=session_cp).merge(
            infra[["CP ID", "Tariff", "Connection Fee"]], left_on="cp_key", right_on="CP ID", how="left"
        )
        joined["Tariff"] = pd.to_numeric(joined["Tariff"], errors="coerce")
        joined["Connection Fee"] = pd.to_numeric(joined["Connection Fee"], errors="coerce").fillna(0)
        valid = joined.dropna(subset=["Tariff"])
        if valid.empty:
            return {"n_sessions": 0, "status": "NOT_ASSESSABLE",
                    "reason": "No valid real tariff values for downloaded sessions"}
        baseline = valid["Consumed(kWh)"] * valid["Tariff"] + valid["Connection Fee"]
        result = cost_metrics(baseline, baseline)
        result["status"] = "NOT_ASSESSABLE"
        result["source"] = "GridCharge charging_infrastructure.csv"
        result["interpretation"] = (
            "The downloaded source exposes a static per-connector tariff, so time shifting "
            "cannot be credited with artificial TOU savings."
        )
        return result
