"""T1-4 verify --chain 测试（Phase 23A）。

完整链→valid True；篡改→False 且定位 broken_index。直接调函数（非 subprocess）。
"""
from __future__ import annotations

import hashlib
import json

import pytest

from carbon_trust.trust.ledger.block_ledger import BlockLedger
from carbon_trust.trust.verify import verify_chain_file


@pytest.fixture
def ledger_path(tmp_path):
    path = str(tmp_path / "chain.jsonl")
    ledger = BlockLedger(path)
    ledger.append_block([hashlib.sha256(b"a").hexdigest()], timestamp="2026-06-15T10:00:00+00:00")
    ledger.append_block([hashlib.sha256(b"b").hexdigest()], timestamp="2026-06-15T11:00:00+00:00")
    return path


class TestVerifyChainFile:
    def test_intact_chain_passes(self, ledger_path):
        result = verify_chain_file(ledger_path)
        assert result["valid"] is True
        assert result["broken_index"] is None

    def test_tampered_chain_fails_and_locates(self, ledger_path):
        # 篡改 index=1 的块
        lines = []
        with open(ledger_path) as f:
            for line in f:
                obj = json.loads(line)
                if obj["index"] == 1:
                    obj["merkle_root"] = "0" * 64
                lines.append(json.dumps(obj))
        with open(ledger_path, "w") as f:
            f.write("\n".join(lines) + "\n")

        result = verify_chain_file(ledger_path)
        assert result["valid"] is False
        assert result["broken_index"] == 1

    def test_missing_file_invalid(self, tmp_path):
        result = verify_chain_file(str(tmp_path / "nope.jsonl"))
        assert result["valid"] is False
