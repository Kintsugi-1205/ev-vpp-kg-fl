"""账本锚定适配器 — 把碳信用/收据锚定到 Merkle 块账本（Phase 23A, T1-3）。

实现 trust.protocols.LedgerAnchor，使现有 anti_double_count 注册流程可同时把记录
锚定到不可篡改的块账本上（链上 root 可独立验证）。
"""
from __future__ import annotations

from carbon_trust.trust.ledger.block_ledger import BlockLedger
from carbon_trust.trust.merkle import hash_leaf


class BlockLedgerAnchor:
    """用 Merkle 块账本实现 LedgerAnchor Protocol。"""

    def __init__(self, ledger_path: str):
        self._ledger = BlockLedger(ledger_path)

    def anchor(self, payload_hashes: list, timestamp: str) -> dict:
        """把一批 payload 哈希锚定为新块，返回锚定信息。"""
        block = self._ledger.append_block(list(payload_hashes), timestamp=timestamp)
        return {
            "block_index": block.index,
            "block_hash": block.block_hash,
            "merkle_root": block.merkle_root,
        }


def anchor_credit_records(records: list, ledger_path: str, timestamp: str) -> dict:
    """把碳信用记录列表转成叶子并锚定到块账本。

    Args:
        records: 结构化记录 dict 列表（如 CreditRecord.asdict）。
        ledger_path: 块账本 JSONL 路径。
        timestamp: 调用方提供的时间戳（库内不取系统时间，保证可复现）。

    Returns:
        {block_index, block_hash, merkle_root, leaf_count} + 后端开关字段
        （backend / channel / chaincode / tx_id；本地模式 backend=fabric_compat）。
    """
    from carbon_trust.trust.ledger.fabric_anchor import make_ledger_anchor

    leaves = [hash_leaf(r) for r in records]
    anchor = make_ledger_anchor(ledger_path)
    info = anchor.anchor(leaves, timestamp=timestamp)
    return {**info, "leaf_count": len(leaves)}
