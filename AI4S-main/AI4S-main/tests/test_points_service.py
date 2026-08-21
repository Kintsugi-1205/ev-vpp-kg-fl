"""T3-5 积分服务层测试（Phase 23C）。

5 字段信封；余额查询；兑换成功落账本；余额不足→error_code 2004；目录信封。
"""
from __future__ import annotations

import pytest

from carbon_trust.credit.contract.credit_contract import CreditContract
from carbon_trust.credit.points.points_ledger import PointsLedger
from carbon_trust.credit.points.points_service import ErrorCode, PointsService

_ENVELOPE_KEYS = {"success", "data", "error_code", "error_message", "request_id"}


@pytest.fixture
def service(tmp_path):
    ledger = PointsLedger(str(tmp_path / "points.jsonl"))
    contract = CreditContract(ledger)
    return PointsService(contract)


def _is_envelope(obj) -> bool:
    return isinstance(obj, dict) and set(obj) == _ENVELOPE_KEYS


class TestBalance:
    def test_balance_envelope_shape(self, service):
        env = service.get_balance("alice")
        assert _is_envelope(env)
        assert env["success"] is True
        assert env["data"]["balance"] == 0
        assert env["request_id"]

    def test_balance_reflects_issued(self, service):
        service.contract.issue("alice", 500, source="carbon", ref="ep-1")
        env = service.get_balance("alice")
        assert env["data"]["balance"] == 500


class TestCatalog:
    def test_catalog_envelope(self, service):
        env = service.get_catalog()
        assert _is_envelope(env)
        assert env["success"] is True
        assert len(env["data"]["items"]) > 0


class TestRedeem:
    def test_redeem_success_appends_ledger(self, service):
        service.contract.issue("alice", 500, source="carbon", ref="ep-1")
        before = len(service.contract._ledger.read_all())
        env = service.redeem("alice", "charge_5kwh", ref="rd-1")
        assert env["success"] is True
        assert _is_envelope(env)
        after = len(service.contract._ledger.read_all())
        assert after == before + 1  # 账本 +1
        assert env["data"]["balance_after"] == 500 - 200

    def test_redeem_insufficient_2004(self, service):
        service.contract.issue("alice", 100, source="carbon", ref="ep-1")
        env = service.redeem("alice", "charge_5kwh", ref="rd-1")  # cost 200 > 100
        assert env["success"] is False
        assert env["error_code"] == ErrorCode.REDEEM_FAILED == 2004
        assert env["error_message"]

    def test_redeem_unknown_item_fails(self, service):
        service.contract.issue("alice", 1000, source="carbon", ref="ep-1")
        env = service.redeem("alice", "does-not-exist", ref="rd-1")
        assert env["success"] is False
        assert env["error_code"] == ErrorCode.REDEEM_FAILED


class TestRequestId:
    def test_request_ids_unique(self, service):
        ids = {service.get_balance("alice")["request_id"] for _ in range(5)}
        assert len(ids) == 5
