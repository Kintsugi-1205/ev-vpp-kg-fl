"""块账本 — Merkle 链式不可篡改存证（Phase 23A, T1-2）。

每个块锚定一批 payload 哈希（碳信用/收据叶子），通过 prev_hash 链接前块，
通过 merkle_root 聚合本块内容。任意历史块被篡改 → verify_chain 检测并定位。

设计约束：
- append-only JSONL（仿 credit/anti_double_count.py）；
- 不在库内取系统时间（timestamp 由调用方传入），保证测试确定性；
- 创世块固定（index=0, prev_hash="0"*64, timestamp=GENESIS_TS），跨实例可复现。
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field

from carbon_trust.trust.merkle import build_merkle_root

GENESIS_PREV_HASH = "0" * 64
GENESIS_TIMESTAMP = "1970-01-01T00:00:00+00:00"

_BLOCK_HASH_FIELDS = ("index", "prev_hash", "merkle_root", "timestamp", "payload_hashes")


@dataclass(frozen=True)
class Block:
    """单个账本块（不可变）。"""

    index: int
    prev_hash: str
    merkle_root: str
    timestamp: str
    payload_hashes: list = field(default_factory=list)
    block_hash: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def compute_block_hash(
    index: int,
    prev_hash: str,
    merkle_root: str,
    timestamp: str,
    payload_hashes: list,
) -> str:
    """块自洽哈希：对核心字段做 sort_keys JSON 后 sha256。"""
    payload = {
        "index": index,
        "prev_hash": prev_hash,
        "merkle_root": merkle_root,
        "timestamp": timestamp,
        "payload_hashes": list(payload_hashes),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _make_block(index: int, prev_hash: str, timestamp: str, payload_hashes: list) -> Block:
    merkle_root = build_merkle_root(list(payload_hashes))
    block_hash = compute_block_hash(index, prev_hash, merkle_root, timestamp, payload_hashes)
    return Block(
        index=index,
        prev_hash=prev_hash,
        merkle_root=merkle_root,
        timestamp=timestamp,
        payload_hashes=list(payload_hashes),
        block_hash=block_hash,
    )


def _genesis_block() -> Block:
    return _make_block(0, GENESIS_PREV_HASH, GENESIS_TIMESTAMP, [])


class BlockLedger:
    """append-only Merkle 块账本，落地为 JSONL。"""

    def __init__(self, ledger_path: str):
        self._path = ledger_path
        self._ensure_genesis()

    # -- 写 --------------------------------------------------------------

    def _ensure_genesis(self) -> None:
        if os.path.exists(self._path) and os.path.getsize(self._path) > 0:
            return
        parent = os.path.dirname(self._path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._write_block(_genesis_block())

    def append_block(self, payload_hashes: list, timestamp: str) -> Block:
        """追加一个锚定 payload_hashes 的新块，返回该块。"""
        blocks = self.read_all()
        last = blocks[-1]
        block = _make_block(
            index=last.index + 1,
            prev_hash=last.block_hash,
            timestamp=timestamp,
            payload_hashes=payload_hashes,
        )
        self._write_block(block)
        return block

    def _write_block(self, block: Block) -> None:
        with open(self._path, "a") as f:
            f.write(json.dumps(block.to_dict(), ensure_ascii=False) + "\n")

    # -- 读 --------------------------------------------------------------

    def read_all(self) -> list:
        """读出全部块（跳过损坏行）。"""
        if not os.path.exists(self._path):
            return []
        blocks: list = []
        with open(self._path, "r") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                blocks.append(Block(**obj))
        return blocks

    # -- 验证 ------------------------------------------------------------

    def verify_chain(self) -> dict:
        """逐块校验 block_hash 自洽 + prev_hash 链接 + merkle_root 一致。

        Returns:
            {"valid": bool, "broken_index": int|None, "reason": str}
        """
        blocks = self.read_all()
        prev_hash = GENESIS_PREV_HASH
        for blk in blocks:
            recomputed_root = build_merkle_root(list(blk.payload_hashes))
            if recomputed_root != blk.merkle_root:
                return _fail(blk.index, "merkle_root 与 payload_hashes 不一致")
            recomputed_hash = compute_block_hash(
                blk.index, blk.prev_hash, blk.merkle_root, blk.timestamp, blk.payload_hashes
            )
            if recomputed_hash != blk.block_hash:
                return _fail(blk.index, "block_hash 自洽校验失败")
            if blk.prev_hash != prev_hash:
                return _fail(blk.index, "prev_hash 链接断裂")
            prev_hash = blk.block_hash
        return {"valid": True, "broken_index": None, "reason": "ok"}


def _fail(index: int, reason: str) -> dict:
    return {"valid": False, "broken_index": index, "reason": reason}
