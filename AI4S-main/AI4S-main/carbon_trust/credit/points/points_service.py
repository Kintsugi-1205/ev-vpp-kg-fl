"""碳积分服务层 — envelope 化的对外接口（Phase 23C, T3-5）。

提供余额查询 / 兑换 / 目录三个操作，返回统一 5 字段信封。
使用 core.envelope.ApiEnvelope 共享基础设施，消除与 recsys/api/envelope.py 的重复定义。
HTTP 路由（FastAPI）可在顶层 api/ 薄封装本服务层。
"""
from __future__ import annotations

from infrastructure.core.envelope import ApiEnvelope, ErrorCode

from carbon_trust.credit.contract.credit_contract import CreditContract
from carbon_trust.credit.points.redemption_catalog import get_catalog, get_item


class PointsService:
    """碳积分对外服务（在 CreditContract 之上做 envelope 化）。"""

    def __init__(self, contract: CreditContract):
        self.contract = contract

    def get_balance(self, user: str) -> dict:
        return ApiEnvelope.ok(data={"user": user, "balance": self.contract.balance(user)}).to_dict()

    def get_catalog(self) -> dict:
        return ApiEnvelope.ok(data={"items": get_catalog()}).to_dict()

    def redeem(self, user: str, item_id: str, ref: str = "") -> dict:
        item = get_item(item_id)
        if item is None:
            return ApiEnvelope.error(
                ErrorCode.REDEEM_FAILED, f"兑换项不存在: {item_id}"
            ).to_dict()
        result = self.contract.redeem(user, item["cost_points"], item=item_id, ref=ref)
        if not result.success:
            return ApiEnvelope.error(ErrorCode.REDEEM_FAILED, result.error).to_dict()
        return ApiEnvelope.ok(
            data={
                "user": user,
                "item": item,
                "balance_after": result.balance_after,
                "txn_id": result.txn_id,
            },
        ).to_dict()
