from __future__ import annotations

from ev_vpp.dispatch.policy import CarbonAwareDispatchPolicy
from ev_vpp.dispatch.state import DispatchCandidate, DispatchDecision


class DownstreamBridge:
    def __init__(self):
        # 存储当前下发的调度权掩码
        self.current_mask = []

    def sync_constraints(self, priority_mask):
        """
        [子任务1.2] 将Mask作为子任务3的硬性约束
        接收来自联邦合约的调度优先权掩码并同步至下游强化学习环境，作为其行动空间的硬性掩码。
        """
        self.current_mask = priority_mask
        print(f"成功下发硬性约束 Priority_Mask: {self.current_mask}")

    def build_dispatch_input(
        self,
        candidates: list[DispatchCandidate],
        *,
        vpp_order: list[str],
        grid_ci_g_per_kwh: float,
        duration_h: float = 0.25,
        policy: CarbonAwareDispatchPolicy | None = None,
    ) -> list[DispatchDecision]:
        """Convert model predictions and Priority_Mask into carbon-aware dispatch decisions."""
        policy = policy or CarbonAwareDispatchPolicy()
        priority_by_vpp = {
            vpp_id: bool(self.current_mask[idx]) if idx < len(self.current_mask) else False
            for idx, vpp_id in enumerate(vpp_order)
        }
        return [
            policy.decide(
                candidate,
                has_priority=priority_by_vpp.get(candidate.vpp_id, False),
                grid_ci_g_per_kwh=grid_ci_g_per_kwh,
                duration_h=duration_h,
            )
            for candidate in candidates
        ]

    def get_carbon_accounting_api(self, grid_green_ratio):
        """
        [子任务1.2] 电网侧开放碳核算 API
        根据当前大电网的绿色能源占比，为下游提供实时碳排放核算标准接口。
        """
        # 返回当前电网的清洁能源占比情况
        return {"grid_green_ratio": grid_green_ratio, "status": "API_OPEN"}
