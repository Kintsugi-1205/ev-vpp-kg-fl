"""
碳足迹核算模块。

电网侧提供新能源出力比例或碳强度，负荷聚合平台提供分时充电电量，
该模块输出按 VPP 汇总的碳排放核算结果。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional


@dataclass
class CarbonRecord:
    vpp_id: str
    hour: int
    energy_kwh: float
    carbon_intensity_g_per_kwh: float


@dataclass
class CarbonSummary:
    vpp_id: str
    total_energy_kwh: float
    total_emission_kg: float
    avg_intensity_g_per_kwh: float


class CarbonAccountingService:
    """分时碳核算服务。"""

    def __init__(self, default_grid_intensity: float = 650.0):
        self.default_grid_intensity = default_grid_intensity

    def intensity_from_green_ratio(self, grid_green_ratio: float) -> float:
        # 简化公式：绿电比例越高，边际碳强度越低。真实场景可替换为电网公开碳因子。
        ratio = max(0.0, min(1.0, grid_green_ratio))
        return round(self.default_grid_intensity * (1.0 - 0.85 * ratio), 2)

    def carbon_credit(self, baseline_kg: float, actual_kg: float, credit_per_kg: float = 10.0) -> float:
        """Calculate carbon credits from avoided emissions."""
        return round(max(0.0, baseline_kg - actual_kg) * credit_per_kg, 6)

    def summarize(self, records: Iterable[CarbonRecord]) -> Dict[str, CarbonSummary]:
        grouped: Dict[str, List[CarbonRecord]] = {}
        for record in records:
            grouped.setdefault(record.vpp_id, []).append(record)

        summaries: Dict[str, CarbonSummary] = {}
        for vpp_id, items in grouped.items():
            total_energy = sum(max(0.0, r.energy_kwh) for r in items)
            total_emission_g = sum(max(0.0, r.energy_kwh) * r.carbon_intensity_g_per_kwh for r in items)
            avg_intensity = total_emission_g / total_energy if total_energy > 0 else 0.0
            summaries[vpp_id] = CarbonSummary(
                vpp_id=vpp_id,
                total_energy_kwh=round(total_energy, 3),
                total_emission_kg=round(total_emission_g / 1000.0, 3),
                avg_intensity_g_per_kwh=round(avg_intensity, 2),
            )
        return summaries

    def make_records_from_capacity(
        self,
        capacities_kw: Dict[str, float],
        grid_green_ratio: float,
        duration_h: float = 0.5,
        hour: Optional[int] = None,
    ) -> List[CarbonRecord]:
        """用当前可调容量近似生成一个时间片的碳核算记录。"""
        intensity = self.intensity_from_green_ratio(grid_green_ratio)
        return [
            CarbonRecord(
                vpp_id=vpp_id,
                hour=0 if hour is None else hour,
                energy_kwh=max(0.0, capacity_kw) * duration_h,
                carbon_intensity_g_per_kwh=intensity,
            )
            for vpp_id, capacity_kw in capacities_kw.items()
        ]
