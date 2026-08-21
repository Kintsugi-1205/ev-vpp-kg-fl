"""Paillier additively homomorphic encryption helpers.

Pure-Python implementation sufficient for cross-domain sum aggregation in tests
and local deployments. Supports non-negative integer plaintexts and encrypted
addition via ciphertext multiplication modulo n^2.
"""
from __future__ import annotations

import math
import secrets
from dataclasses import dataclass


@dataclass(frozen=True)
class PaillierPublicKey:
    n: int
    g: int

    @property
    def n_sq(self) -> int:
        return self.n * self.n

    def encrypt(self, value: int, r: int | None = None) -> int:
        if value < 0:
            raise ValueError("Paillier only supports non-negative integers here")
        if value >= self.n:
            raise ValueError("plaintext must be < n")
        r = r or _coprime_random(self.n)
        return (pow(self.g, value, self.n_sq) * pow(r, self.n, self.n_sq)) % self.n_sq

    def add(self, *ciphertexts: int) -> int:
        total = 1
        for c in ciphertexts:
            total = (total * int(c)) % self.n_sq
        return total


@dataclass(frozen=True)
class PaillierPrivateKey:
    public_key: PaillierPublicKey
    lam: int
    mu: int

    def decrypt(self, ciphertext: int) -> int:
        n = self.public_key.n
        n_sq = self.public_key.n_sq
        x = pow(int(ciphertext), self.lam, n_sq)
        l_val = (x - 1) // n
        return (l_val * self.mu) % n


@dataclass(frozen=True)
class PaillierKeyPair:
    public_key: PaillierPublicKey
    private_key: PaillierPrivateKey


def generate_keypair(bits: int = 128) -> PaillierKeyPair:
    if bits < 64:
        raise ValueError("bits must be >= 64")
    half = bits // 2
    p = _generate_prime(half)
    q = _generate_prime(half)
    while q == p:
        q = _generate_prime(half)
    n = p * q
    g = n + 1
    lam = _lcm(p - 1, q - 1)
    n_sq = n * n
    x = pow(g, lam, n_sq)
    l_val = (x - 1) // n
    mu = pow(l_val, -1, n)
    pub = PaillierPublicKey(n=n, g=g)
    priv = PaillierPrivateKey(public_key=pub, lam=lam, mu=mu)
    return PaillierKeyPair(public_key=pub, private_key=priv)


def _lcm(a: int, b: int) -> int:
    return abs(a * b) // math.gcd(a, b)


def _coprime_random(n: int) -> int:
    while True:
        r = secrets.randbelow(n - 2) + 1
        if math.gcd(r, n) == 1:
            return r


def _generate_prime(bits: int) -> int:
    while True:
        candidate = secrets.randbits(bits) | (1 << (bits - 1)) | 1
        if _is_probable_prime(candidate):
            return candidate


def _is_probable_prime(n: int, rounds: int = 8) -> bool:
    if n < 2:
        return False
    small_primes = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29)
    for p in small_primes:
        if n == p:
            return True
        if n % p == 0:
            return False
    d = n - 1
    s = 0
    while d % 2 == 0:
        s += 1
        d //= 2
    for _ in range(rounds):
        a = secrets.randbelow(n - 3) + 2
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(s - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True
