"""碳信用合约状态机 — 确定性发行/核销/转移（Phase 23C, T3-2）。

在 PointsLedger 之上实现"智能合约"语义（轻量替代真链上合约，决策 E3）：
- issue：发放积分（碳减排奖励）；
- redeem：核销积分（兑换权益），余额不足拒绝；
- transfer：用户间转移，发送方余额不足拒绝。

所有方法返回不可变 ContractResult；非法操作（amount<=0、超额）不写账本。
"""
from __future__ import annotations

from dataclasses import dataclass

from carbon_trust.credit.points.points_ledger import PointsLedger


@dataclass(frozen=True)
class ContractResult:
    """合约操作结果（不可变）。"""

    success: bool
    balance_after: int
    txn_id: str = ""
    error: str = ""


class CreditContract:
    """碳积分合约状态机。"""

    def __init__(self, ledger: PointsLedger):
        self._ledger = ledger

    def balance(self, user: str) -> int:
        return self._ledger.balance(user)

    # -- 发行 ------------------------------------------------------------

    def issue(self, user: str, amount: int, source: str = "", ref: str = "") -> ContractResult:
        if amount <= 0:
            return ContractResult(False, self.balance(user), error="amount 必须为正")
        res = self._ledger.record(user, amount, kind="issue", source=source, ref=ref)
        if not res["success"]:
            return ContractResult(False, self.balance(user), res["txn_id"], "重复发放")
        return ContractResult(True, self.balance(user), res["txn_id"])

    # -- 核销 ------------------------------------------------------------

    def redeem(self, user: str, amount: int, item: str = "", ref: str = "") -> ContractResult:
        if amount <= 0:
            return ContractResult(False, self.balance(user), error="amount 必须为正")
        current = self.balance(user)
        if current < amount:
            return ContractResult(False, current, error=f"余额不足（{current} < {amount}）")
        res = self._ledger.record(user, -amount, kind="redeem", source=item, ref=ref)
        if not res["success"]:
            return ContractResult(False, current, res["txn_id"], "重复核销")
        return ContractResult(True, self.balance(user), res["txn_id"])

    # -- 转移 ------------------------------------------------------------

    def transfer(self, from_user: str, to_user: str, amount: int, ref: str = "") -> ContractResult:
        if amount <= 0:
            return ContractResult(False, self.balance(from_user), error="amount 必须为正")
        sender_balance = self.balance(from_user)
        if sender_balance < amount:
            return ContractResult(
                False, sender_balance, error=f"发送方余额不足（{sender_balance} < {amount}）"
            )
        out = self._ledger.record(from_user, -amount, kind="transfer", source=to_user, ref=f"{ref}:out")
        if not out["success"]:
            return ContractResult(False, sender_balance, out["txn_id"], "重复转移")
        self._ledger.record(to_user, amount, kind="transfer", source=from_user, ref=f"{ref}:in")
        return ContractResult(True, self.balance(from_user), out["txn_id"])
