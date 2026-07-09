"""
价值共享与权益结算模块。

根据贡献分生成三类回报：
1. 调度优先权积分 priority_credit
2. 收益分成比例 revenue_share
3. 碳核算服务额度 carbon_service_quota
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SettlementResult:
    vpp_id: str
    contribution_score: float
    priority_credit: int
    revenue_share: float
    carbon_service_quota: float
    priority_token: bool


class ValueSettlement:
    """贡献分到权益的映射器。"""

    def __init__(self, priority_threshold: float = 0.55, total_revenue_pool: float = 10000.0):
        self.priority_threshold = priority_threshold
        self.total_revenue_pool = total_revenue_pool

    def settle(self, vpp_id: str, contribution_score: float, total_score: float) -> SettlementResult:
        safe_total = total_score if total_score > 0 else 1.0
        revenue_share = contribution_score / safe_total
        priority_credit = int(round(contribution_score * 1000))
        carbon_service_quota = round(contribution_score * 100.0, 2)
        return SettlementResult(
            vpp_id=vpp_id,
            contribution_score=round(contribution_score, 4),
            priority_credit=priority_credit,
            revenue_share=round(revenue_share, 4),
            carbon_service_quota=carbon_service_quota,
            priority_token=contribution_score >= self.priority_threshold,
        )

    def settle_amount(self, result: SettlementResult) -> float:
        return round(result.revenue_share * self.total_revenue_pool, 2)
