"""范围证明 — 证明承诺值落入区间而不泄露值（Phase 23B, T2-2）。

非交互式（Fiat-Shamir）零知识范围证明，纯标准库实现，无 bulletproofs 外部依赖
（Plans 决策 E2 的退路：Pedersen + 比特分解 OR-proof）。

思路（证明 commit(value, r) 的 value ∈ [lower, upper]）：
  1. 令 d1 = value - lower，d2 = upper - value。两者都 ≥ 0 ⟺ value ∈ [lower, upper]。
     由同态：C1 = C·g^(-lower) = commit(d1, r)；C2 = g^upper·C^(-1) = commit(d2, -r)。
  2. 对每个分量证明「承诺值 ∈ [0, 2^n_bits)」（有界非负）：
     - 比特承诺 C_i = commit(b_i, r_i)；
     - 每个 C_i 用 Chaum-Pedersen OR-proof 证明 b_i ∈ {0,1}；
     - 连接证明：Π C_i^(2^i) 与分量承诺只差 h 的某次幂，用 Schnorr 证明该差的 h-离散对数已知，
       从而绑定「比特确实重构出分量值」。
  3. 2^n_bits 必须 > (upper - lower)，否则诚实证明者无法给出证明（防 mod-q 绕回）。

证明对象只含群元素与 mod-q 标量，不含 value/blinding 明文。
"""
from __future__ import annotations

import hashlib

from carbon_trust.trust.zkp.pedersen import (
    GENERATOR_G,
    GENERATOR_H,
    GROUP_ORDER,
    PRIME,
    commit,
)

DEFAULT_N_BITS = 20  # 覆盖 0..1,048,575（green_ratio ppm ≤ 1e6）

_G = GENERATOR_G
_H = GENERATOR_H
_P = PRIME
_Q = GROUP_ORDER
_G_INV = pow(_G, _P - 2, _P)


# ---------------------------------------------------------------------------
# 标量工具
# ---------------------------------------------------------------------------


def _inv(x: int) -> int:
    """x 在 mod p 下的逆元（p 为素数）。"""
    return pow(x % _P, _P - 2, _P)


def _hash_challenge(*elements: int) -> int:
    """Fiat-Shamir 挑战：对群元素序列哈希到 [0, q)。"""
    h = hashlib.sha256()
    for e in elements:
        h.update(str(e % _P).encode())
        h.update(b"|")
    return int(h.hexdigest(), 16) % _Q


# ---------------------------------------------------------------------------
# Chaum-Pedersen OR 证明：C 承诺 0 或 1
# ---------------------------------------------------------------------------
# Y0 = C            （若承诺 0，则 C = h^r，dlog_h(Y0)=r）
# Y1 = C · g^(-1)   （若承诺 1，则 C = g·h^r，dlog_h(Y1)=r）
# 证明知道 Y0 或 Y1 的 h-离散对数。


def _or_prove(commitment: int, bit: int, blinding: int) -> dict:
    y0 = commitment % _P
    y1 = (commitment * _G_INV) % _P
    import secrets

    if bit == 0:
        # 真分支 0，伪造分支 1
        e1 = secrets.randbelow(_Q)
        s1 = secrets.randbelow(_Q)
        t1 = (pow(_H, s1, _P) * _inv(pow(y1, e1, _P))) % _P
        k0 = secrets.randbelow(_Q)
        t0 = pow(_H, k0, _P)
        e = _hash_challenge(y0, y1, t0, t1)
        e0 = (e - e1) % _Q
        s0 = (k0 + e0 * blinding) % _Q
    else:
        # 真分支 1，伪造分支 0
        e0 = secrets.randbelow(_Q)
        s0 = secrets.randbelow(_Q)
        t0 = (pow(_H, s0, _P) * _inv(pow(y0, e0, _P))) % _P
        k1 = secrets.randbelow(_Q)
        t1 = pow(_H, k1, _P)
        e = _hash_challenge(y0, y1, t0, t1)
        e1 = (e - e0) % _Q
        s1 = (k1 + e1 * blinding) % _Q
    return {"t0": t0, "t1": t1, "e0": e0, "e1": e1, "s0": s0, "s1": s1}


def _or_verify(commitment: int, proof: dict) -> bool:
    y0 = commitment % _P
    y1 = (commitment * _G_INV) % _P
    t0, t1 = proof["t0"], proof["t1"]
    e0, e1 = proof["e0"], proof["e1"]
    s0, s1 = proof["s0"], proof["s1"]
    e = _hash_challenge(y0, y1, t0, t1)
    if (e0 + e1) % _Q != e:
        return False
    check0 = pow(_H, s0, _P) == (t0 * pow(y0, e0, _P)) % _P
    check1 = pow(_H, s1, _P) == (t1 * pow(y1, e1, _P)) % _P
    return check0 and check1


# ---------------------------------------------------------------------------
# Schnorr 连接证明：知道 Y = h^w 的 w
# ---------------------------------------------------------------------------


def _schnorr_prove(y: int, witness: int) -> dict:
    import secrets

    k = secrets.randbelow(_Q)
    t = pow(_H, k, _P)
    e = _hash_challenge(y, t)
    s = (k + e * witness) % _Q
    return {"t": t, "s": s}


def _schnorr_verify(y: int, proof: dict) -> bool:
    t, s = proof["t"], proof["s"]
    e = _hash_challenge(y, t)
    return pow(_H, s, _P) == (t * pow(y % _P, e, _P)) % _P


# ---------------------------------------------------------------------------
# 有界非负分量证明：承诺值 ∈ [0, 2^n_bits)
# ---------------------------------------------------------------------------


def _prove_component(comp_value: int, comp_blinding: int, n_bits: int) -> dict:
    if not (0 <= comp_value < (1 << n_bits)):
        raise ValueError(f"分量值 {comp_value} 不在 [0, 2^{n_bits}) 内")

    import secrets

    bit_commitments: list[int] = []
    or_proofs: list[dict] = []
    bit_blindings: list[int] = []
    for i in range(n_bits):
        b = (comp_value >> i) & 1
        ri = secrets.randbelow(_Q)
        ci = commit(b, ri)
        bit_commitments.append(ci)
        bit_blindings.append(ri)
        or_proofs.append(_or_prove(ci, b, ri))

    # 连接：Π C_i^(2^i) = commit(comp_value, R)，R = Σ r_i 2^i
    comp_commitment = commit(comp_value, comp_blinding)
    big_r = 0
    for i in range(n_bits):
        big_r = (big_r + bit_blindings[i] * (1 << i)) % _Q
    delta = (big_r - comp_blinding) % _Q  # Π C_i^(2^i) · C^(-1) = h^delta
    p_prod = 1
    for i in range(n_bits):
        p_prod = (p_prod * pow(bit_commitments[i], (1 << i), _P)) % _P
    y_link = (p_prod * _inv(comp_commitment)) % _P
    link = _schnorr_prove(y_link, delta)

    return {"bit_commitments": bit_commitments, "or_proofs": or_proofs, "link": link}


def _verify_component(comp_commitment: int, comp_proof: dict, n_bits: int) -> bool:
    bit_commitments = comp_proof["bit_commitments"]
    or_proofs = comp_proof["or_proofs"]
    if len(bit_commitments) != n_bits or len(or_proofs) != n_bits:
        return False
    for ci, orp in zip(bit_commitments, or_proofs):
        if not _or_verify(ci, orp):
            return False
    p_prod = 1
    for i in range(n_bits):
        p_prod = (p_prod * pow(bit_commitments[i], (1 << i), _P)) % _P
    y_link = (p_prod * _inv(comp_commitment)) % _P
    return _schnorr_verify(y_link, comp_proof["link"])


# ---------------------------------------------------------------------------
# 顶层 API
# ---------------------------------------------------------------------------


def prove_range(
    value: int,
    blinding: int,
    lower: int,
    upper: int,
    n_bits: int = DEFAULT_N_BITS,
) -> dict:
    """证明 commit(value, blinding) 的 value ∈ [lower, upper]。

    Raises:
        ValueError: value 越界，或 (upper-lower) 超出 2^n_bits 表示范围。
    """
    if lower > upper:
        raise ValueError("lower 不能大于 upper")
    if (upper - lower) >= (1 << n_bits):
        raise ValueError(f"区间宽度 {upper - lower} 超出 2^{n_bits} 表示范围")
    if not (lower <= value <= upper):
        raise ValueError(f"value {value} 不在 [{lower}, {upper}] 内")

    d1 = value - lower            # C1 = C·g^(-lower) = commit(d1, blinding)
    d2 = upper - value            # C2 = g^upper·C^(-1) = commit(d2, -blinding)
    comp1 = _prove_component(d1, blinding % _Q, n_bits)
    comp2 = _prove_component(d2, (-blinding) % _Q, n_bits)
    return {"n_bits": n_bits, "lower": lower, "upper": upper, "components": [comp1, comp2]}


def verify_range(
    commitment: int,
    proof: dict,
    lower: int,
    upper: int,
    n_bits: int = DEFAULT_N_BITS,
) -> bool:
    """验证 commitment 的承诺值 ∈ [lower, upper]。verifier 不需要 value。"""
    if proof.get("lower") != lower or proof.get("upper") != upper:
        return False
    n = proof.get("n_bits", n_bits)
    components = proof.get("components", [])
    if len(components) != 2:
        return False
    # 由公开的 commitment 与 lower/upper 重算两个分量承诺
    c1 = (commitment * pow(_G, (-lower) % _Q, _P)) % _P              # commit(d1, r)
    c2 = (pow(_G, upper % _Q, _P) * _inv(commitment)) % _P          # commit(d2, -r)
    return _verify_component(c1, components[0], n) and _verify_component(c2, components[1], n)
