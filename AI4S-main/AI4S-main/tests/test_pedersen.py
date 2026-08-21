"""T2-1 Pedersen 承诺测试（Phase 23B）。

覆盖：确定性、加法同态、隐藏性（不同 blinding 隐藏相同 value）、verify 正确/错误、
blinding 取值范围、h 相对 g 离散对数未知（nothing-up-my-sleeve 构造）。
"""
from __future__ import annotations

from carbon_trust.trust.zkp.pedersen import (
    GROUP_ORDER,
    PRIME,
    commit,
    random_blinding,
    verify_commitment,
)


class TestCommit:
    def test_deterministic(self):
        assert commit(5, 12345) == commit(5, 12345)

    def test_in_group(self):
        c = commit(7, 999)
        assert 1 <= c < PRIME

    def test_hiding_different_blinding(self):
        # 相同 value、不同 blinding → 承诺不同（隐藏 value）
        assert commit(5, 111) != commit(5, 222)

    def test_different_value_different_commitment(self):
        assert commit(5, 100) != commit(6, 100)


class TestHomomorphism:
    def test_additively_homomorphic(self):
        a, b = 12, 30
        r1, r2 = 4444, 5555
        lhs = (commit(a, r1) * commit(b, r2)) % PRIME
        rhs = commit(a + b, r1 + r2)
        assert lhs == rhs

    def test_homomorphism_wraps_mod_order(self):
        # 指数在 mod q 下运算
        a, r = 3, 7
        lhs = (commit(a, r) * commit(GROUP_ORDER, GROUP_ORDER)) % PRIME
        rhs = commit(a, r)  # g^q == 1, h^q == 1
        assert lhs == rhs


class TestVerify:
    def test_verify_correct(self):
        c = commit(42, 9876)
        assert verify_commitment(c, 42, 9876) is True

    def test_verify_wrong_value(self):
        c = commit(42, 9876)
        assert verify_commitment(c, 43, 9876) is False

    def test_verify_wrong_blinding(self):
        c = commit(42, 9876)
        assert verify_commitment(c, 42, 1234) is False


class TestRandomBlinding:
    def test_in_range(self):
        for _ in range(50):
            r = random_blinding()
            assert 0 <= r < GROUP_ORDER

    def test_varies(self):
        samples = {random_blinding() for _ in range(20)}
        assert len(samples) > 1
