"""碳效可信计算引擎的评估指标模块（生产级）。

职责：集中定义回归、碳排调度、费用三类指标的计算逻辑，
供 E2E 管道和各验证脚本复用，保证口径一致。

指标：
    regression_metrics: MAE / RMSE / MAPE / R²
    scheduling_metrics: CO₂ 总量与均值减排率
    cost_metrics:       费用节约率

依赖：numpy，无外部 I/O，可独立单元测试。
"""
from __future__ import annotations

from typing import Iterable

import numpy as np


class MetricError(ValueError):
    """指标计算参数错误。"""


def regression_metrics(actual: Iterable[float], predicted: Iterable[float]) -> dict:
    """回归指标：MAE / RMSE / MAPE / R²。

    Args:
        actual: 真实值序列。
        predicted: 预测值序列。

    Returns:
        dict 含 n、mae、rmse、mape_pct、r2。
    """
    actual_arr = np.asarray(list(actual), dtype=float)
    predicted_arr = np.asarray(list(predicted), dtype=float)
    if actual_arr.shape != predicted_arr.shape or actual_arr.size == 0:
        raise MetricError("actual 与 predicted 必须为非空且等长的序列")
    mask = np.isfinite(actual_arr) & np.isfinite(predicted_arr)
    actual_arr, predicted_arr = actual_arr[mask], predicted_arr[mask]
    if actual_arr.size == 0:
        raise MetricError("没有有效数值可用于回归指标计算")

    errors = predicted_arr - actual_arr
    mae = float(np.mean(np.abs(errors)))
    rmse = float(np.sqrt(np.mean(errors**2)))
    non_zero = np.abs(actual_arr) > 1e-8
    if non_zero.any():
        mape = float(np.mean(np.abs(errors[non_zero] / actual_arr[non_zero])) * 100)
    else:
        mape = float("inf")
    ss_res = float(np.sum(errors**2))
    ss_tot = float(np.sum((actual_arr - np.mean(actual_arr)) ** 2))
    r2 = float(1 - ss_res / ss_tot) if ss_tot > 1e-12 else 0.0
    return {
        "n": int(actual_arr.size),
        "mae": round(mae, 4),
        "rmse": round(rmse, 4),
        "mape_pct": round(mape, 4),
        "r2": round(r2, 4),
    }


def scheduling_metrics(
    energy_kwh: Iterable[float],
    baseline_ci: Iterable[float],
    optimized_ci: Iterable[float],
) -> dict:
    """碳排调度指标：总量减排率与会话均值减排率。

    Args:
        energy_kwh: 每会话充电量 (kWh)。
        baseline_ci: 每会话基线碳强度 (gCO₂/kWh)。
        optimized_ci: 每会话优化后碳强度 (gCO₂/kWh)。

    Returns:
        dict 含 n_sessions、baseline_co2_kg、optimized_co2_kg、
        aggregate_reduction_pct、mean_session_reduction_pct。
    """
    energy = np.asarray(list(energy_kwh), dtype=float)
    base_ci = np.asarray(list(baseline_ci), dtype=float)
    opt_ci = np.asarray(list(optimized_ci), dtype=float)
    if not (energy.shape == base_ci.shape == opt_ci.shape) or energy.size == 0:
        raise MetricError("三个输入序列必须非空且等长")

    baseline_co2 = (energy * base_ci) / 1000.0
    optimized_co2 = (energy * opt_ci) / 1000.0
    aggregate = baseline_co2.sum()
    if aggregate <= 0:
        raise MetricError("基线碳排放必须大于 0 才能计算减排率")
    aggregate_reduction = (aggregate - optimized_co2.sum()) / aggregate * 100
    per_session = np.divide(
        (baseline_co2 - optimized_co2),
        baseline_co2,
        out=np.zeros_like(baseline_co2),
        where=np.abs(baseline_co2) > 1e-9,
    ) * 100
    return {
        "n_sessions": int(energy.size),
        "baseline_co2_kg": round(float(baseline_co2.sum()), 6),
        "optimized_co2_kg": round(float(optimized_co2.sum()), 6),
        "aggregate_reduction_pct": round(float(aggregate_reduction), 4),
        "mean_session_reduction_pct": round(float(np.mean(per_session)), 4),
    }


def cost_metrics(costs_baseline: Iterable[float], costs_optimized: Iterable[float]) -> dict:
    """费用节约指标。

    Args:
        costs_baseline: 基线策略的实际费用。
        costs_optimized: 优化策略的实际费用。

    Returns:
        dict 含 n、baseline_total、optimized_total、savings_pct。
    """
    base = np.asarray(list(costs_baseline), dtype=float)
    opt = np.asarray(list(costs_optimized), dtype=float)
    if base.shape != opt.shape or base.size == 0:
        raise MetricError("两个费用序列必须非空且等长")
    base_total = float(base.sum())
    if base_total <= 0:
        raise MetricError("基线总费用必须大于 0")
    savings = (base_total - float(opt.sum())) / base_total * 100
    return {
        "n": int(base.size),
        "baseline_total": round(base_total, 6),
        "optimized_total": round(float(opt.sum()), 6),
        "savings_pct": round(float(savings), 4),
    }
