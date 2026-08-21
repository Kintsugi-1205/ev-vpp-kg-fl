"""T1-3 LedgerAnchor 测试（Phase 23A）。

把碳信用/收据锚定到块账本；anchor 后链 +1；merkle_root 与 records 一致可验；
BlockLedgerAnchor 满足 LedgerAnchor Protocol（runtime_checkable）。
"""
from __future__ import annotations

import pytest

from carbon_trust.trust.ledger.anchor import BlockLedgerAnchor, anchor_credit_records
from carbon_trust.trust.ledger.block_ledger import BlockLedger
from carbon_trust.trust.merkle import hash_leaf, verify_merkle_proof, build_merkle_proof
from carbon_trust.trust.protocols import LedgerAnchor

TS = "2026-06-15T12:00:00+00:00"


@pytest.fixture
def ledger_path(tmp_path):
    return str(tmp_path / "anchor_chain.jsonl")


class TestProtocol:
    def test_satisfies_ledger_anchor_protocol(self, ledger_path):
        anchor = BlockLedgerAnchor(ledger_path)
        assert isinstance(anchor, LedgerAnchor)


class TestAnchor:
    def test_anchor_adds_one_block(self, ledger_path):
        anchor = BlockLedgerAnchor(ledger_path)
        before = len(BlockLedger(ledger_path).read_all())  # genesis = 1
        info = anchor.anchor(["a" * 64, "b" * 64], timestamp=TS)
        after = len(BlockLedger(ledger_path).read_all())
        assert after == before + 1
        assert info["block_index"] == 1
        assert "block_hash" in info and "merkle_root" in info

    def test_chain_still_valid_after_anchor(self, ledger_path):
        anchor = BlockLedgerAnchor(ledger_path)
        anchor.anchor(["a" * 64], timestamp=TS)
        anchor.anchor(["b" * 64, "c" * 64], timestamp=TS)
        assert BlockLedger(ledger_path).verify_chain()["valid"] is True


class TestAnchorCreditRecords:
    def test_records_anchored_and_provable(self, ledger_path):
        records = [
            {"credit_id": "CREDIT-1", "credited_kg": 1.5},
            {"credit_id": "CREDIT-2", "credited_kg": 2.0},
        ]
        info = anchor_credit_records(records, ledger_path, timestamp=TS)
        leaves = [hash_leaf(r) for r in records]
        # 第 0 条记录可生成 inclusion proof 并验证到 merkle_root
        proof = build_merkle_proof(leaves, 0)
        assert verify_merkle_proof(leaves[0], proof, info["merkle_root"]) is True

    def test_anchor_info_has_leaves(self, ledger_path):
        records = [{"credit_id": "CREDIT-1"}]
        info = anchor_credit_records(records, ledger_path, timestamp=TS)
        assert info["leaf_count"] == 1
