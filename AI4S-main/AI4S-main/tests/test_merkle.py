"""T1-1 Merkle 树测试（Phase 23A）。

覆盖：root 确定性、改叶→root 变、inclusion proof 生成/验证、篡改 proof 失败、
空/单叶/两叶/奇数叶边界、proof 长度 ≈ ceil(log2(N))。
"""
from __future__ import annotations

import hashlib
import json
import math

import pytest

from carbon_trust.trust.merkle import (
    build_merkle_proof,
    build_merkle_root,
    hash_leaf,
    verify_merkle_proof,
)


def _leaves(n: int) -> list[str]:
    return [hashlib.sha256(f"leaf-{i}".encode()).hexdigest() for i in range(n)]


# --------------------------------------------------------------------------
# build_merkle_root
# --------------------------------------------------------------------------


class TestBuildMerkleRoot:
    def test_root_deterministic(self):
        leaves = _leaves(8)
        assert build_merkle_root(leaves) == build_merkle_root(leaves)

    def test_changing_a_leaf_changes_root(self):
        leaves = _leaves(8)
        root1 = build_merkle_root(leaves)
        tampered = list(leaves)
        tampered[3] = hashlib.sha256(b"evil").hexdigest()
        assert build_merkle_root(tampered) != root1

    def test_empty_tree_constant(self):
        # 空树返回固定常量（sha256 of empty）
        assert build_merkle_root([]) == hashlib.sha256(b"").hexdigest()

    def test_single_leaf_returns_leaf(self):
        leaves = _leaves(1)
        assert build_merkle_root(leaves) == leaves[0]

    def test_two_leaves(self):
        a, b = _leaves(2)
        expected = hashlib.sha256((a + b).encode()).hexdigest()
        assert build_merkle_root([a, b]) == expected

    def test_odd_number_of_leaves(self):
        # 奇数叶不应崩溃，且结果稳定
        leaves = _leaves(5)
        assert isinstance(build_merkle_root(leaves), str)
        assert len(build_merkle_root(leaves)) == 64


# --------------------------------------------------------------------------
# proofs
# --------------------------------------------------------------------------


class TestMerkleProof:
    @pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 8, 13])
    def test_every_leaf_has_valid_proof(self, n):
        leaves = _leaves(n)
        root = build_merkle_root(leaves)
        for i in range(n):
            proof = build_merkle_proof(leaves, i)
            assert verify_merkle_proof(leaves[i], proof, root) is True

    def test_tampered_proof_fails(self):
        leaves = _leaves(8)
        root = build_merkle_root(leaves)
        proof = build_merkle_proof(leaves, 2)
        # 篡改某一步的 sibling
        proof[0] = {**proof[0], "sibling": hashlib.sha256(b"x").hexdigest()}
        assert verify_merkle_proof(leaves[2], proof, root) is False

    def test_wrong_leaf_fails(self):
        leaves = _leaves(8)
        root = build_merkle_root(leaves)
        proof = build_merkle_proof(leaves, 2)
        assert verify_merkle_proof(hashlib.sha256(b"nope").hexdigest(), proof, root) is False

    def test_proof_length_is_log_n(self):
        n = 8
        leaves = _leaves(n)
        proof = build_merkle_proof(leaves, 0)
        assert len(proof) == math.ceil(math.log2(n))

    def test_single_leaf_proof_empty(self):
        leaves = _leaves(1)
        root = build_merkle_root(leaves)
        proof = build_merkle_proof(leaves, 0)
        assert proof == []
        assert verify_merkle_proof(leaves[0], proof, root) is True


# --------------------------------------------------------------------------
# hash_leaf
# --------------------------------------------------------------------------


class TestHashLeaf:
    def test_deterministic_and_order_independent_keys(self):
        a = hash_leaf({"b": 2, "a": 1})
        b = hash_leaf({"a": 1, "b": 2})
        assert a == b  # sort_keys 保证

    def test_matches_manual_sha256(self):
        payload = {"episode_id": 42, "credited_kg": 1.5}
        expected = hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode()
        ).hexdigest()
        assert hash_leaf(payload) == expected
