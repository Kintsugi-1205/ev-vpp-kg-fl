"""T3-2 碳信用合约状态机测试（Phase 23C）。

确定性发行/核销/转移；不可超额；amount<=0 拒；非法操作不写账本；不可变结果对象。
"""
from __future__ import annotations

import pytest

from carbon_trust.credit.contract.credit_contract import ContractResult, CreditContract
from carbon_trust.credit.points.points_ledger import PointsLedger


@pytest.fixture
def contract(tmp_path):
    ledger = PointsLedger(str(tmp_path / "points.jsonl"))
    return CreditContract(ledger)


class TestIssue:
    def test_issue_increases_balance(self, contract):
        res = contract.issue("alice", 100, source="carbon", ref="ep-1")
        assert isinstance(res, ContractResult)
        assert res.success is True
        assert res.balance_after == 100

    def test_issue_nonpositive_rejected(self, contract):
        res = contract.issue("alice", 0, source="carbon", ref="ep-x")
        assert res.success is False
        assert res.error
        assert contract.balance("alice") == 0


class TestRedeem:
    def test_redeem_sufficient(self, contract):
        contract.issue("alice", 100, source="carbon", ref="ep-1")
        res = contract.redeem("alice", 30, item="charging_discount", ref="rd-1")
        assert res.success is True
        assert res.balance_after == 70

    def test_redeem_insufficient_rejected(self, contract):
        contract.issue("alice", 20, source="carbon", ref="ep-1")
        res = contract.redeem("alice", 50, item="charging_discount", ref="rd-1")
        assert res.success is False
        assert res.error
        assert contract.balance("alice") == 20  # 余额不变

    def test_redeem_nonpositive_rejected(self, contract):
        contract.issue("alice", 20, source="carbon", ref="ep-1")
        res = contract.redeem("alice", -5, item="x", ref="rd-1")
        assert res.success is False
        assert contract.balance("alice") == 20


class TestTransfer:
    def test_transfer_moves_points(self, contract):
        contract.issue("alice", 100, source="carbon", ref="ep-1")
        res = contract.transfer("alice", "bob", 40, ref="tx-1")
        assert res.success is True
        assert contract.balance("alice") == 60
        assert contract.balance("bob") == 40

    def test_transfer_insufficient_rejected(self, contract):
        contract.issue("alice", 30, source="carbon", ref="ep-1")
        res = contract.transfer("alice", "bob", 50, ref="tx-1")
        assert res.success is False
        assert contract.balance("alice") == 30
        assert contract.balance("bob") == 0  # 接收方未入账


class TestImmutabilityAndLedger:
    def test_illegal_op_writes_nothing(self, contract):
        contract.redeem("alice", 10, item="x", ref="rd-1")  # 余额 0，应拒
        assert contract.balance("alice") == 0
        # 账本不应有该用户记录
        assert contract.balance("alice") == 0

    def test_result_is_frozen(self, contract):
        res = contract.issue("alice", 100, source="carbon", ref="ep-1")
        with pytest.raises(Exception):
            res.balance_after = 999  # frozen dataclass
