"""T2-2 范围证明测试（Phase 23B）。

证明承诺的 value ∈ [lower, upper] 而不泄露 value。
覆盖：范围内→通过；越界→拒绝；边界值；篡改 proof→失败；
证明不暴露 witness（结构无 value/blinding 键 + 随机化）；记录证明大小/耗时。
"""
from __future__ import annotations

import json
import time

import pytest

from carbon_trust.trust.zkp.pedersen import commit, random_blinding
from carbon_trust.trust.zkp.range_proof import prove_range, verify_range

LOWER = 300_000   # ppm，对应 green_ratio=0.30
UPPER = 1_000_000  # ppm，对应 green_ratio=1.00


class TestValidRange:
    def test_value_in_range_verifies(self):
        value, r = 600_000, random_blinding()
        c = commit(value, r)
        proof = prove_range(value, r, LOWER, UPPER)
        assert verify_range(c, proof, LOWER, UPPER) is True

    def test_lower_boundary(self):
        value, r = LOWER, random_blinding()
        c = commit(value, r)
        proof = prove_range(value, r, LOWER, UPPER)
        assert verify_range(c, proof, LOWER, UPPER) is True

    def test_upper_boundary(self):
        value, r = UPPER, random_blinding()
        c = commit(value, r)
        proof = prove_range(value, r, LOWER, UPPER)
        assert verify_range(c, proof, LOWER, UPPER) is True


class TestOutOfRange:
    def test_below_lower_rejected(self):
        value, r = 200_000, random_blinding()
        with pytest.raises(ValueError):
            prove_range(value, r, LOWER, UPPER)

    def test_above_upper_rejected(self):
        value, r = 1_200_000, random_blinding()
        with pytest.raises(ValueError):
            prove_range(value, r, LOWER, UPPER)


class TestTampering:
    def test_tampered_response_fails(self):
        value, r = 600_000, random_blinding()
        c = commit(value, r)
        proof = prove_range(value, r, LOWER, UPPER)
        # 篡改第一个组件第一个比特 OR 证明的某个响应
        proof["components"][0]["or_proofs"][0]["s0"] = (
            proof["components"][0]["or_proofs"][0]["s0"] + 1
        )
        assert verify_range(c, proof, LOWER, UPPER) is False

    def test_wrong_commitment_fails(self):
        value, r = 600_000, random_blinding()
        proof = prove_range(value, r, LOWER, UPPER)
        wrong_c = commit(500_000, r)  # 与证明不符的承诺
        assert verify_range(wrong_c, proof, LOWER, UPPER) is False


class TestZeroKnowledge:
    def test_proof_has_no_witness_keys(self):
        value, r = 600_000, random_blinding()
        proof = prove_range(value, r, LOWER, UPPER)
        forbidden = {"value", "blinding", "d1", "d2", "bits", "witness"}
        assert _keys_recursive(proof).isdisjoint(forbidden)

    def test_proof_is_randomized(self):
        # 同 value 两次证明（新随机）→ 序列化不同，但都验证通过
        value = 600_000
        r1, r2 = random_blinding(), random_blinding()
        c1, c2 = commit(value, r1), commit(value, r2)
        p1 = prove_range(value, r1, LOWER, UPPER)
        p2 = prove_range(value, r2, LOWER, UPPER)
        assert json.dumps(p1) != json.dumps(p2)
        assert verify_range(c1, p1, LOWER, UPPER) is True
        assert verify_range(c2, p2, LOWER, UPPER) is True


def test_proof_size_and_timing(capsys):
    value, r = 600_000, random_blinding()
    c = commit(value, r)
    t0 = time.time()
    proof = prove_range(value, r, LOWER, UPPER)
    t_prove = time.time() - t0
    t1 = time.time()
    ok = verify_range(c, proof, LOWER, UPPER)
    t_verify = time.time() - t1
    size = len(json.dumps(proof))
    print(f"\n[range_proof] size={size}B prove={t_prove*1000:.1f}ms verify={t_verify*1000:.1f}ms")
    assert ok is True


def _keys_recursive(obj) -> set:
    keys = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.add(k)
            keys |= _keys_recursive(v)
    elif isinstance(obj, list):
        for item in obj:
            keys |= _keys_recursive(item)
    return keys
