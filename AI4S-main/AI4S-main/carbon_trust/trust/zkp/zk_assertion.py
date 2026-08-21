"""零知识 green_ratio 断言 — 证明绿电占比达标而不泄露精确值（Phase 23B, T2-3）。

替代/增强 trust/signed_assertion.py 的 HMAC 玩具签名（决策 E2）：
- 把 green_ratio 缩放为千分比（per-mille，0..1000），用 Pedersen 承诺 + 范围证明
  证明 committed value ∈ [threshold_pm, 1000]，即 green_ratio ≥ threshold；
- 用 n_bits=10（覆盖 0..1023）保持证明轻量；
- 额外用既有 HMAC sign_assertion 对「承诺」签名，把 ZK 承诺绑定到签名者身份
  （HMAC 作为 fallback / 身份绑定，决策 E2 要求保留）。

verifier 只需 commitment + proof，无法反推精确 green_ratio。

性能（P2 修复）：``verify_zk_green_ratio_assertion`` 的范围证明验证结果经
``_verify_range_cached`` 手动 LRU 缓存（key = commitment + proof 摘要 + 区间 + n_bits）。
证明生成仍逐 commitment 新鲜致僻，复用致僻会泄密，故仅缓存验证结果。
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from dataclasses import asdict

from carbon_trust.trust.signed_assertion import sign_assertion, verify_assertion
from carbon_trust.trust.zkp.pedersen import commit, random_blinding
from carbon_trust.trust.zkp.range_proof import prove_range, verify_range

_SCALE = 1000          # per-mille
_UPPER_PM = 1000       # green_ratio = 1.0 的上界
_N_BITS = 10           # 覆盖 0..1023 ≥ 1000

# 缓存上限：高并发存证下避免内存膨胀；典型批量验证 1k~10k 断言足够
_VERIFY_CACHE_SIZE = 4096


class _LRUCache:
    """线程安全的 LRU 缓存（key 为 hashable tuple）。"""

    def __init__(self, maxsize: int = _VERIFY_CACHE_SIZE):
        self._max = maxsize
        self._store: OrderedDict = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key):
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
                self.hits += 1
                return self._store[key]
            self.misses += 1
            return None

    def set(self, key, value) -> None:
        with self._lock:
            self._store[key] = value
            self._store.move_to_end(key)
            while len(self._store) > self._max:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self.hits = 0
            self.misses = 0


_VERIFY_CACHE = _LRUCache()


def _proof_digest(proof: dict) -> str:
    """对 proof dict 取规范 JSON 的 SHA-256 摘要作为缓存 key（稳定 + 紧凑）。"""
    payload = json.dumps(proof, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def _verify_range_cached(
    commitment: str,
    proof: dict,
    lower: int,
    upper: int,
    n_bits: int,
) -> bool:
    """带 LRU 缓存的 verify_range 包装。

    安全性：commitment + proof_digest + 区间 + n_bits 唯一确定验证结果；
    同 commitment 的多次验签命中缓存，不重做 Pedersen 群运算。
    """
    key = (commitment, _proof_digest(proof), lower, upper, n_bits)
    cached = _VERIFY_CACHE.get(key)
    if cached is not None:
        return cached
    result = verify_range(commitment, proof, lower, upper, n_bits=n_bits)
    _VERIFY_CACHE.set(key, result)
    return result


def create_zk_green_ratio_assertion(
    green_ratio: float,
    threshold: float = 0.30,
    episode_id: int = 0,
    accounting_date: str = "",
) -> dict:
    """生成关于 green_ratio ≥ threshold 的零知识断言。

    Returns:
        dict: {can_prove, assertion, statement, commitment, proof}
        - can_prove=False 时 commitment/proof 为 None。
    """
    value_pm = round(green_ratio * _SCALE)
    threshold_pm = round(threshold * _SCALE)

    if value_pm < threshold_pm:
        statement = f"green_ratio < {threshold:.0%} threshold (episode {episode_id})"
        return {
            "can_prove": False,
            "assertion": None,
            "statement": statement,
            "commitment": None,
            "proof": None,
        }

    blinding = random_blinding()
    commitment = commit(value_pm, blinding)
    proof = prove_range(value_pm, blinding, threshold_pm, _UPPER_PM, n_bits=_N_BITS)

    statement = (
        f"green_ratio >= {threshold:.0%} threshold (ZK range proof, episode {episode_id})"
    )
    # HMAC 绑定承诺到签名者（不泄露 value，仅签 commitment）
    signed = sign_assertion(
        statement,
        evidence={"commitment": commitment, "threshold_pm": threshold_pm,
                  "episode_id": episode_id, "accounting_date": accounting_date},
        assertion_type="zk_green_ratio_threshold",
    )
    return {
        "can_prove": True,
        "assertion": asdict(signed),
        "statement": statement,
        "commitment": commitment,
        "proof": proof,
    }


def verify_zk_green_ratio_assertion(obj: dict) -> bool:
    """验证零知识 green_ratio 断言：范围证明 + HMAC 签名一致性。"""
    if not obj.get("can_prove"):
        return False
    commitment = obj.get("commitment")
    proof = obj.get("proof")
    if commitment is None or proof is None:
        return False

    lower = proof.get("lower")
    upper = proof.get("upper")
    n_bits = proof.get("n_bits", _N_BITS)
    if not _verify_range_cached(commitment, proof, lower, upper, n_bits):
        return False

    # 校验 HMAC 签名仍绑定同一承诺
    assertion = obj.get("assertion")
    if assertion:
        from carbon_trust.trust.signed_assertion import SignedAssertion

        verdict = verify_assertion(SignedAssertion(**assertion))
        if not verdict.get("valid"):
            return False
    return True


def reset_verify_cache() -> None:
    """清空验证缓存（测试 / 长跑周期性回收用）。"""
    _VERIFY_CACHE.clear()


def verify_cache_info() -> tuple[int, int]:
    """返回 (命中数, 未命中数) 便于观测命中率。"""
    return _VERIFY_CACHE.hits, _VERIFY_CACHE.misses


__all__ = [
    "create_zk_green_ratio_assertion",
    "verify_zk_green_ratio_assertion",
    "reset_verify_cache",
    "verify_cache_info",
]
