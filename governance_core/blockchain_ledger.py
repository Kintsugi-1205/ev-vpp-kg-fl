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
from typing import Any, Dict, Iterable, List, Optional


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


class BlockchainLedger:
    """轻量本地账本，用于记录跨机构治理过程中的关键交易。"""

    def __init__(self, ledger_path: str = "output_viz/governance_ledger.jsonl"):
        self.ledger_path = ledger_path
        os.makedirs(os.path.dirname(ledger_path) or ".", exist_ok=True)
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

    def verify_chain(self) -> bool:
        """校验账本链式哈希是否连续，用于审计是否被篡改。"""
        for i, block in enumerate(self.blocks):
            expected_prev = self.blocks[i - 1].block_hash if i > 0 else "0" * 64
            if block.prev_hash != expected_prev:
                return False
            expected_hash = self.calculate_hash(
                block.index,
                block.timestamp,
                block.tx_type,
                block.payload,
                block.prev_hash,
            )
            if block.block_hash != expected_hash:
                return False
        return True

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
