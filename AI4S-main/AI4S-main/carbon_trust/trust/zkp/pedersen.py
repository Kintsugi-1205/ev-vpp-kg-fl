"""Pedersen 承诺 — 加法同态、计算绑定、完美隐藏（Phase 23B, T2-1）。

C(v, r) = g^v · h^r  (mod p)

在安全素数 p = 2q+1 的二次剩余子群（阶为素数 q）上构造：
- g：子群生成元（任一非平凡 QR 的阶都是 q）；
- h：通过 nothing-up-my-sleeve 哈希构造，相对 g 的离散对数未知
  （否则承诺者可作弊打开为不同 value）。

纯标准库（hashlib/secrets），无外部依赖，兼容 Python 3.9。
群参数用 RFC 3526 2048-bit MODP（Group 14）素数。
"""
from __future__ import annotations

import hashlib
import secrets

# RFC 3526 Group 14 (2048-bit MODP) 安全素数 p = 2q + 1
PRIME = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD1"
    "29024E088A67CC74020BBEA63B139B22514A08798E3404DD"
    "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245"
    "E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3D"
    "C2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
    "83655D23DCA3AD961C62F356208552BB9ED529077096966D"
    "670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
    "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9"
    "DE2BCBF6955817183995497CEA956AE515D2261898FA0510"
    "15728E5A8AACAA68FFFFFFFFFFFFFFFF",
    16,
)
GROUP_ORDER = (PRIME - 1) // 2  # q，子群（二次剩余）的素数阶

# g：取 2 的平方（QR），在安全素数下阶为 q
GENERATOR_G = pow(2, 2, PRIME)


def _derive_independent_generator(seed: str) -> int:
    """nothing-up-my-sleeve 构造一个相对 g 离散对数未知的子群元素 h。

    取 hash(seed) 映射到 [2, p) 后平方（保证落入 QR 子群），h≠1 时返回。
    没有任何已知 s 使 g^s = h，故 h 与 g 独立。
    """
    counter = 0
    while True:
        digest = hashlib.sha256(f"{seed}:{counter}".encode()).hexdigest()
        candidate = int(digest, 16) % PRIME
        if candidate < 2:
            counter += 1
            continue
        h = pow(candidate, 2, PRIME)  # 平方 → 二次剩余，落入阶 q 子群
        if h != 1:
            return h
        counter += 1


GENERATOR_H = _derive_independent_generator("vpp-ev-lca:pedersen:h-generator:v1")


def commit(value: int, blinding: int) -> int:
    """C(value, blinding) = g^value · h^blinding (mod p)。指数在 mod q 下运算。"""
    v = value % GROUP_ORDER
    r = blinding % GROUP_ORDER
    return (pow(GENERATOR_G, v, PRIME) * pow(GENERATOR_H, r, PRIME)) % PRIME


def verify_commitment(commitment: int, value: int, blinding: int) -> bool:
    """验证 commitment 是否为 (value, blinding) 的承诺。"""
    return commitment == commit(value, blinding)


def random_blinding() -> int:
    """密码学安全的随机致盲因子 r ∈ [0, q)。"""
    return secrets.randbelow(GROUP_ORDER)
