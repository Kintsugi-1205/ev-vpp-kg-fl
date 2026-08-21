"""T3-1 积分账本测试（Phase 23C）。

append-only JSONL 积分流水：发放/核销/转移记账、余额累加、txn_id 确定性防双发、
损坏行跳过、history 过滤。
"""
from __future__ import annotations

import json

import pytest

from carbon_trust.credit.points.points_ledger import PointsLedger


@pytest.fixture
def ledger(tmp_path):
    return PointsLedger(str(tmp_path / "points.jsonl"))


class TestRecord:
    def test_issue_increases_balance(self, ledger):
        ledger.record("alice", 100, kind="issue", source="carbon", ref="ep-1")
        assert ledger.balance("alice") == 100

    def test_multiple_events_accumulate(self, ledger):
        ledger.record("alice", 100, kind="issue", source="carbon", ref="ep-1")
        ledger.record("alice", -30, kind="redeem", source="charging", ref="rd-1")
        assert ledger.balance("alice") == 70

    def test_returns_txn_id(self, ledger):
        res = ledger.record("alice", 100, kind="issue", source="carbon", ref="ep-1")
        assert res["success"] is True
        assert res["txn_id"].startswith("PTS-")


class TestDeterministicDedup:
    def test_same_inputs_same_txn_id(self, ledger):
        r1 = ledger.record("alice", 100, kind="issue", source="carbon", ref="ep-1")
        # 第二次相同参数 → 同 txn_id → 视为重复，不再入账
        r2 = ledger.record("alice", 100, kind="issue", source="carbon", ref="ep-1")
        assert r1["txn_id"] == r2["txn_id"]
        assert r2["success"] is False
        assert r2.get("duplicate") is True
        assert ledger.balance("alice") == 100  # 余额不变

    def test_different_ref_not_duplicate(self, ledger):
        ledger.record("alice", 100, kind="issue", source="carbon", ref="ep-1")
        ledger.record("alice", 100, kind="issue", source="carbon", ref="ep-2")
        assert ledger.balance("alice") == 200


class TestHistory:
    def test_history_filters_by_user(self, ledger):
        ledger.record("alice", 100, kind="issue", source="carbon", ref="ep-1")
        ledger.record("bob", 50, kind="issue", source="carbon", ref="ep-2")
        alice_hist = ledger.history("alice")
        assert len(alice_hist) == 1
        assert alice_hist[0]["delta"] == 100

    def test_unknown_user_zero_balance(self, ledger):
        assert ledger.balance("nobody") == 0
        assert ledger.history("nobody") == []


class TestRobustness:
    def test_corrupt_line_skipped(self, tmp_path):
        path = tmp_path / "points.jsonl"
        ledger = PointsLedger(str(path))
        ledger.record("alice", 100, kind="issue", source="carbon", ref="ep-1")
        with open(path, "a") as f:
            f.write("{ this is not valid json\n")
        ledger.record("alice", 50, kind="issue", source="carbon", ref="ep-2")
        assert ledger.balance("alice") == 150

    def test_user_identifier_anonymized(self, tmp_path):
        path = tmp_path / "points.jsonl"
        ledger = PointsLedger(str(path))
        ledger.record("alice@example.com", 100, kind="issue", source="carbon", ref="ep-1")
        raw = path.read_text()
        assert "alice@example.com" not in raw  # 明文不落盘
