"""仿真充电场景会话聚合器。

将 1s 级仿真数据集（EV_Dataset_{Office,Commercial,Residential,Highway}.csv）
聚合为车次级会话，并映射到真实碳强度序列的时间轴上，供 CO₂ 减排评估使用。

数据集字段见 data/仿真/数据集特征说明清单.md：
- TimeOfDay_s: 一天内秒数（绝对时刻）
- Planned_Stay_h / Actual_Stay_h: 计划/实际停车时长
- SOC_percent: 荷电状态（首行为初始值，末行为结束值）
- Tariff_CNY_per_kWh: 分时电价

映射策略：仿真数据无具体日期（仅 TimeOfDay_s），将每个车次复制到碳强度序列
覆盖的每一天，使评估覆盖碳强度的真实日内波动与日间波动，避免单日随机分配
引入的方差。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

SCENES = ("Office", "Commercial", "Residential", "Highway")


def load_sim_sessions(
    scene: str,
    data_dir: Path | str,
    ci: pd.DataFrame,
    max_sessions: int = 0,
    seed: int = 42,
    days_per_session: int = 0,
) -> pd.DataFrame:
    """加载一个仿真场景，聚合成车次级会话。

    Args:
        scene: 场景名（Office/Commercial/Residential/Highway）
        data_dir: 含 EV_Dataset_{scene}.csv 的目录
        ci: 碳强度序列（含 timestamp 列），用于映射到达时刻
        max_sessions: 最多取多少车次（0=全部）
        seed: 随机种子
        days_per_session: 每个车次复制到多少天（0=碳强度序列覆盖的所有天）。
            复制到多天可覆盖碳强度的日间波动，避免单日随机分配的方差。

    Returns:
        统一 schema 的 DataFrame: Start(UTC), Duration(timedelta str),
        Consumed(kWh), Region, Planned_Stay_h, Actual_Stay_h
    """
    data_dir = Path(data_dir)
    csv = data_dir / f"EV_Dataset_{scene}.csv"
    if not csv.exists():
        raise FileNotFoundError(f"仿真数据不存在: {csv}")
    df = pd.read_csv(csv)

    # 聚合：每个 Episode_ID = 一次充电会话
    eps = df.groupby("Episode_ID").agg(
        start_s=("TimeOfDay_s", "min"),
        capacity=("Battery_Capacity_kWh", "first"),
        soc_init=("SOC_percent", "first"),
        soc_end=("SOC_percent", "last"),
        actual_stay_h=("Actual_Stay_h", "first"),
        planned_stay_h=("Planned_Stay_h", "first"),
        power_mean=("Power_kW", "mean"),
    ).reset_index()

    # 充电量 = 电池容量 × (SOC 变化)
    eps["energy_kwh"] = eps["capacity"] * (eps["soc_end"] - eps["soc_init"]) / 100.0
    eps["energy_kwh"] = eps["energy_kwh"].clip(lower=0)

    # 充电所需时间（用于 Co2ReductionService 的连续块计算）
    eps["charge_h"] = (
        eps["energy_kwh"] / eps["power_mean"].clip(lower=1.0)
    ).clip(upper=eps["planned_stay_h"])

    # 限制车次数
    if max_sessions > 0 and len(eps) > max_sessions:
        eps = eps.sample(n=max_sessions, random_state=seed).sort_values("start_s")

    # 映射到碳强度序列的天
    ci_days = sorted(ci["timestamp"].dt.date.unique())
    if days_per_session > 0 and days_per_session < len(ci_days):
        rng = np.random.default_rng(seed)
        # 每个车次均匀采样 days_per_session 天（覆盖整个时间范围）
        step = max(1, len(ci_days) // days_per_session)
        selected_days = ci_days[::step][:days_per_session]
    else:
        selected_days = ci_days

    # 每个车次复制到 selected_days 天（覆盖碳强度的日间波动）
    rows = []
    for day in selected_days:
        for _, r in eps.iterrows():
            start = pd.Timestamp(day, tz="UTC") + pd.Timedelta(seconds=int(r["start_s"]))
            rows.append({
                "Start": start,
                # Duration = Planned_Stay_h（用户愿意停留的时间，移峰窗口上限）
                "Duration": f"{int(r['planned_stay_h'] * 3600)} seconds",
                "Consumed(kWh)": round(r["energy_kwh"], 2),
                "Region": scene,
                # Charge_h = 充电所需时间（电量/功率），充电块可在 Duration 窗口内滑动
                "Charge_h": round(float(r["charge_h"]), 2),
                "Planned_Stay_h": round(r["planned_stay_h"], 2),
                "Actual_Stay_h": round(r["actual_stay_h"], 2),
            })

    result = pd.DataFrame(rows)
    result["Start"] = pd.to_datetime(result["Start"], utc=True)
    return result

