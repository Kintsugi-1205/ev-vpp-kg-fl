"""
本地链式账本模块。

说明：
这里不是连接真实联盟链，而是用“区块哈希 + 前序哈希 + JSONL 持久化”
模拟区块链的可追溯、不可篡改审计能力。后续如果要接入 Fabric/FISCO BCOS，
可以保留交易结构，只替换写链适配层。
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from shutil import copyfile
from typing import Any, Dict, Iterable, List, Optional

from ev_vpp.paths import LEDGER_DIR


@dataclass
class LedgerBlock:
    """单个账本区块。"""

    index: int
    timestamp: float
    tx_type: str
    payload: Dict[str, Any]
    prev_hash: str
    block_hash: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class LedgerVerificationResult:
    """Detailed ledger verification result."""

    valid: bool
    reason: str
    block_index: int | None = None
    block_hash: str | None = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class BlockchainLedger:
    """轻量本地账本，用于记录跨机构治理过程中的关键交易。"""

    def __init__(self, ledger_path: str | None = None):
        self.ledger_path = str(ledger_path or (LEDGER_DIR / "governance_ledger.jsonl"))
        os.makedirs(os.path.dirname(self.ledger_path) or ".", exist_ok=True)
        self.blocks: List[LedgerBlock] = []
        self._load_or_create()

    def _load_or_create(self) -> None:
        """加载已有账本；如果没有账本，则创建创世区块。"""
        if os.path.exists(self.ledger_path) and os.path.getsize(self.ledger_path) > 0:
            with open(self.ledger_path, "r", encoding="utf-8") as f:
                for line in f:
                    data = json.loads(line)
                    self.blocks.append(LedgerBlock(**data))
        else:
            self.append_transaction("GENESIS", {"message": "EV-VPP 联邦治理账本初始化"})

    @staticmethod
    def _canonical_payload(payload: Dict[str, Any]) -> str:
        """将交易内容转为稳定 JSON，保证同一内容哈希一致。"""
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    @classmethod
    def calculate_hash(
        cls,
        index: int,
        timestamp: float,
        tx_type: str,
        payload: Dict[str, Any],
        prev_hash: str,
    ) -> str:
        raw = f"{index}|{timestamp:.6f}|{tx_type}|{cls._canonical_payload(payload)}|{prev_hash}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def append_transaction(self, tx_type: str, payload: Dict[str, Any]) -> LedgerBlock:
        """追加一笔治理交易，并写入本地 JSONL 账本。"""
        index = len(self.blocks)
        timestamp = time.time()
        prev_hash = self.blocks[-1].block_hash if self.blocks else "0" * 64
        block_hash = self.calculate_hash(index, timestamp, tx_type, payload, prev_hash)
        block = LedgerBlock(index, timestamp, tx_type, payload, prev_hash, block_hash)
        self.blocks.append(block)
        with open(self.ledger_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(block.to_dict(), ensure_ascii=False) + "\n")
        return block

    def reset(self) -> None:
        """Remove all records and recreate the genesis block."""
        if os.path.exists(self.ledger_path):
            os.unlink(self.ledger_path)
        self.blocks = []
        self.append_transaction("GENESIS", {"message": "EV-VPP 联邦治理账本初始化"})

    def records(self) -> List[Dict[str, Any]]:
        """Return all ledger records as dictionaries."""
        return [block.to_dict() for block in self.blocks]

    def get(self, block_hash: str) -> Dict[str, Any] | None:
        """Return one ledger block by block hash."""
        for block in self.blocks:
            if block.block_hash == block_hash:
                return block.to_dict()
        return None

    def verify_chain(self) -> bool:
        """校验账本链式哈希是否连续，用于审计是否被篡改。"""
        return self.verify_chain_result().valid

    def verify_chain_result(self) -> LedgerVerificationResult:
        """Verify the ledger and return a machine-readable failure reason."""
        for i, block in enumerate(self.blocks):
            expected_prev = self.blocks[i - 1].block_hash if i > 0 else "0" * 64
            if block.prev_hash != expected_prev:
                return LedgerVerificationResult(False, "previous hash link mismatch", block.index, block.block_hash)
            expected_hash = self.calculate_hash(
                block.index,
                block.timestamp,
                block.tx_type,
                block.payload,
                block.prev_hash,
            )
            if block.block_hash != expected_hash:
                return LedgerVerificationResult(False, "block hash mismatch", block.index, block.block_hash)
        return LedgerVerificationResult(True, "ledger chain is valid")

    def create_tampered_copy(self, tampered_path: str | Path, payload_field: str = "carbon_kg") -> LedgerVerificationResult:
        """Create a tampered ledger copy and verify that the copy fails validation."""
        source = Path(self.ledger_path)
        target = Path(tampered_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(source, target)
        lines = target.read_text(encoding="utf-8").splitlines()
        if not lines:
            return LedgerVerificationResult(True, "no records to tamper")

        tampered_idx = 0
        for idx, line in enumerate(lines):
            data = json.loads(line)
            if data.get("tx_type") != "GENESIS":
                tampered_idx = idx
                break

        data = json.loads(lines[tampered_idx])
        payload = data.setdefault("payload", {})
        if payload_field in payload and isinstance(payload[payload_field], (int, float)):
            payload[payload_field] = round(float(payload[payload_field]) + 1.0, 6)
        else:
            payload["tampered"] = True
        lines[tampered_idx] = json.dumps(data, ensure_ascii=False)
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return BlockchainLedger(str(target)).verify_chain_result()

    def create_tampered_copy_trace(
        self,
        tampered_path: str | Path,
        *,
        payload_field: str = "carbon_kg",
        target_tx_type: str = "CARBON_FOOTPRINT",
    ) -> Dict[str, Any]:
        """Create a tampered copy and return the evidence used to detect it."""

        source_verification = self.verify_chain_result()
        target_position = next(
            (position for position, block in enumerate(self.blocks) if block.tx_type == target_tx_type),
            None,
        )
        if target_position is None:
            raise ValueError("no carbon attestation records available for tamper detection")

        source = Path(self.ledger_path)
        target = Path(tampered_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(source, target)
        lines = target.read_text(encoding="utf-8").splitlines()
        data = json.loads(lines[target_position])
        payload = data.setdefault("payload", {})
        before_value = payload.get(payload_field)
        if not isinstance(before_value, (int, float)):
            raise ValueError(f"tamper field is not numeric: {payload_field}")
        after_value = round(float(before_value) + 1.0, 6)
        payload[payload_field] = after_value
        lines[target_position] = json.dumps(data, ensure_ascii=False)
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")

        tampered_ledger = BlockchainLedger(str(target))
        tampered_verification = tampered_ledger.verify_chain_result()
        tampered_block = tampered_ledger.blocks[target_position]
        recomputed_hash = self.calculate_hash(
            tampered_block.index,
            tampered_block.timestamp,
            tampered_block.tx_type,
            tampered_block.payload,
            tampered_block.prev_hash,
        )
        official_verification = self.verify_chain_result()
        result = tampered_verification.to_dict()
        result["trace"] = {
            "source_ledger": source.name,
            "tampered_copy": target.name,
            "payload_field": payload_field,
            "before_value": before_value,
            "after_value": after_value,
            "block_index": tampered_block.index,
            "session_id": tampered_block.payload.get("session_id"),
            "prev_hash": tampered_block.prev_hash,
            "stored_hash": tampered_block.block_hash,
            "recomputed_hash": recomputed_hash,
            "stored_hash_matches": tampered_block.block_hash == recomputed_hash,
            "source_verification_before": source_verification.to_dict(),
            "official_verification": official_verification.to_dict(),
            "tampered_verification": tampered_verification.to_dict(),
        }
        return result

    def query(self, tx_type: Optional[str] = None, actor_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """按交易类型或参与方查询账本记录。"""
        results: List[LedgerBlock] = self.blocks
        if tx_type is not None:
            results = [b for b in results if b.tx_type == tx_type]
        if actor_id is not None:
            results = [
                b for b in results
                if b.payload.get("actor_id") == actor_id or b.payload.get("vpp_id") == actor_id
            ]
        return [b.to_dict() for b in results]

    def iter_blocks(self) -> Iterable[LedgerBlock]:
        return iter(self.blocks)
