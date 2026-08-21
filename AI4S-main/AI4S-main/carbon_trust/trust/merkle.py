"""Merkle 树 — 碳信用/收据的不可篡改聚合（Phase 23A, T1-1）。

为块账本（block_ledger）提供：
- 把一批已 hash 的叶子聚合成单个 Merkle root（任意叶变动 → root 变）；
- 为任意叶生成 inclusion proof（O(log N) 大小）；
- 独立验证 proof。

纯标准库（hashlib/json），无外部依赖。约定：
- 叶子是十六进制 SHA-256 串；内部节点 = sha256((left+right).encode())。
- 奇数节点复制末位（与多数实现一致）。
"""
from __future__ import annotations

import hashlib
import json

_EMPTY_ROOT = hashlib.sha256(b"").hexdigest()


def hash_leaf(payload: dict) -> str:
    """把结构化 payload（receipt/credit）转成确定性叶子哈希。

    sort_keys 保证键顺序无关；与 trust/hash_chain.py 同构。
    """
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _hash_pair(left: str, right: str) -> str:
    return hashlib.sha256((left + right).encode()).hexdigest()


def build_merkle_root(leaves: list[str]) -> str:
    """聚合叶子为 Merkle root。

    空树返回固定常量 sha256(b"")；单叶返回该叶本身。
    """
    if not leaves:
        return _EMPTY_ROOT
    level = list(leaves)
    while len(level) > 1:
        level = _next_level(level)
    return level[0]


def _next_level(level: list[str]) -> list[str]:
    """由当前层计算上一层；奇数节点复制末位。"""
    nxt: list[str] = []
    for i in range(0, len(level), 2):
        left = level[i]
        right = level[i + 1] if i + 1 < len(level) else level[i]
        nxt.append(_hash_pair(left, right))
    return nxt


def build_merkle_proof(leaves: list[str], index: int) -> list[dict]:
    """为第 index 个叶子生成 inclusion proof。

    返回每步 {"sibling": <hash>, "position": "left"|"right"}，
    position 指 sibling 相对当前节点的位置。单叶树返回 []。
    """
    if index < 0 or index >= len(leaves):
        raise IndexError(f"index {index} 越界（共 {len(leaves)} 叶）")

    proof: list[dict] = []
    level = list(leaves)
    idx = index
    while len(level) > 1:
        is_right_node = idx % 2 == 1
        if is_right_node:
            sibling = level[idx - 1]
            proof.append({"sibling": sibling, "position": "left"})
        else:
            # 偶数节点：兄弟在右；奇数总长时末位复制自身
            sibling_idx = idx + 1 if idx + 1 < len(level) else idx
            proof.append({"sibling": level[sibling_idx], "position": "right"})
        level = _next_level(level)
        idx //= 2
    return proof


def verify_merkle_proof(leaf: str, proof: list[dict], root: str) -> bool:
    """用 proof 从 leaf 重算到 root 并比对。"""
    current = leaf
    for step in proof:
        sibling = step["sibling"]
        if step["position"] == "left":
            current = _hash_pair(sibling, current)
        else:
            current = _hash_pair(current, sibling)
    return current == root
