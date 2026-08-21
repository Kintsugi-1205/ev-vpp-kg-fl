"""T1-2 块账本测试（Phase 23A）。

覆盖：创世块固定、append 链接 prev_hash、block_hash 自洽、verify_chain 检测篡改
并定位 broken_index、merkle_root 与 payload 一致、read_all 往返、空账本自动创世。
"""
from __future__ import annotations

import hashlib
import json

import pytest

from carbon_trust.trust.ledger.block_ledger import Block, BlockLedger
from carbon_trust.trust.merkle import build_merkle_root

GENESIS_TS = "1970-01-01T00:00:00+00:00"


def _hashes(*names: str) -> list[str]:
    return [hashlib.sha256(n.encode()).hexdigest() for n in names]


@pytest.fixture
def ledger_path(tmp_path):
    return str(tmp_path / "chain.jsonl")


class TestGenesis:
    def test_empty_ledger_creates_genesis(self, ledger_path):
        ledger = BlockLedger(ledger_path)
        blocks = ledger.read_all()
        assert len(blocks) == 1
        assert blocks[0].index == 0
        assert blocks[0].prev_hash == "0" * 64
        assert blocks[0].payload_hashes == []

    def test_genesis_is_deterministic(self, tmp_path):
        l1 = BlockLedger(str(tmp_path / "a.jsonl"))
        l2 = BlockLedger(str(tmp_path / "b.jsonl"))
        assert l1.read_all()[0].block_hash == l2.read_all()[0].block_hash


class TestAppend:
    def test_append_links_prev_hash(self, ledger_path):
        ledger = BlockLedger(ledger_path)
        genesis = ledger.read_all()[0]
        b1 = ledger.append_block(_hashes("a", "b"), timestamp="2026-06-15T10:00:00+00:00")
        assert b1.index == 1
        assert b1.prev_hash == genesis.block_hash

    def test_append_sets_merkle_root(self, ledger_path):
        ledger = BlockLedger(ledger_path)
        payloads = _hashes("a", "b", "c")
        b1 = ledger.append_block(payloads, timestamp="2026-06-15T10:00:00+00:00")
        assert b1.merkle_root == build_merkle_root(payloads)

    def test_two_appends_chain(self, ledger_path):
        ledger = BlockLedger(ledger_path)
        b1 = ledger.append_block(_hashes("a"), timestamp="2026-06-15T10:00:00+00:00")
        b2 = ledger.append_block(_hashes("b"), timestamp="2026-06-15T11:00:00+00:00")
        assert b2.prev_hash == b1.block_hash
        assert b2.index == 2

    def test_read_all_roundtrip(self, ledger_path):
        ledger = BlockLedger(ledger_path)
        ledger.append_block(_hashes("a", "b"), timestamp="2026-06-15T10:00:00+00:00")
        # 新实例读同一文件
        reopened = BlockLedger(ledger_path)
        blocks = reopened.read_all()
        assert len(blocks) == 2
        assert all(isinstance(b, Block) for b in blocks)


class TestVerifyChain:
    def test_valid_chain(self, ledger_path):
        ledger = BlockLedger(ledger_path)
        ledger.append_block(_hashes("a"), timestamp="2026-06-15T10:00:00+00:00")
        ledger.append_block(_hashes("b", "c"), timestamp="2026-06-15T11:00:00+00:00")
        result = ledger.verify_chain()
        assert result["valid"] is True
        assert result["broken_index"] is None

    def test_tampered_merkle_root_detected(self, ledger_path):
        ledger = BlockLedger(ledger_path)
        ledger.append_block(_hashes("a"), timestamp="2026-06-15T10:00:00+00:00")
        ledger.append_block(_hashes("b"), timestamp="2026-06-15T11:00:00+00:00")
        # 篡改文件中 index=1 块的 merkle_root
        _tamper(ledger_path, target_index=1, field="merkle_root",
                value=hashlib.sha256(b"evil").hexdigest())
        result = BlockLedger(ledger_path).verify_chain()
        assert result["valid"] is False
        assert result["broken_index"] == 1

    def test_tampered_payload_detected(self, ledger_path):
        ledger = BlockLedger(ledger_path)
        ledger.append_block(_hashes("a", "b"), timestamp="2026-06-15T10:00:00+00:00")
        _tamper(ledger_path, target_index=1, field="payload_hashes",
                value=_hashes("a", "EVIL"))
        result = BlockLedger(ledger_path).verify_chain()
        assert result["valid"] is False
        assert result["broken_index"] == 1

    def test_broken_prev_link_detected(self, ledger_path):
        ledger = BlockLedger(ledger_path)
        ledger.append_block(_hashes("a"), timestamp="2026-06-15T10:00:00+00:00")
        ledger.append_block(_hashes("b"), timestamp="2026-06-15T11:00:00+00:00")
        _tamper(ledger_path, target_index=1, field="prev_hash", value="f" * 64)
        result = BlockLedger(ledger_path).verify_chain()
        assert result["valid"] is False
        assert result["broken_index"] == 1


def _tamper(path: str, target_index: int, field: str, value) -> None:
    """把 JSONL 中 index==target_index 的块某字段改掉（保留其它字段）。"""
    lines = []
    with open(path, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if obj["index"] == target_index:
                obj[field] = value
            lines.append(json.dumps(obj, ensure_ascii=False))
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
