from __future__ import annotations

import hashlib
import json
import hmac
from dataclasses import dataclass, asdict
from typing import Optional
import os


def _backend() -> str:
    """签名后端开关（运行时读取，支持 monkeypatch / 部署热切换）。

    - ``hmac``（默认，对称）：``LCA_SIGNING_KEY`` 注入；
    - ``pki``（ECDSA-P256，第三方可验证抗抵赖）：``LCA_SIG_BACKEND=pki`` 切换。
    """
    return os.environ.get("LCA_SIG_BACKEND", "hmac").lower()


@dataclass
class SignedAssertion:
    """A signed assertion about a carbon accounting claim.

    Backend:
    - ``hmac``（默认）：HMAC-SHA256，对称密钥（``LCA_SIGNING_KEY``），适合内部信任域；
    - ``pki``：ECDSA-P256，公钥可公开验签（``LCA_SIG_BACKEND=pki``），生产推荐。

    ``backend`` 字段固化签名时所用后端，避免后续环境切换导致验签派发到错误路径
    （如 PKI 签 → HMAC 验 → 永远 False 的潜在数据丢失）。
    """
    statement: str         # e.g., "green_ratio > 30% for episode 42"
    evidence_hash: str     # SHA-256 of the supporting evidence data
    signature: str         # hex(signature)
    signed_at: str         # ISO 8601
    signer_id: str         # System identifier
    valid_until: str       # Expiration timestamp
    assertion_type: str    # "green_ratio_threshold", "carbon_intensity_bound", "credit_grade"
    backend: str = "hmac"  # 签名时所用后端（hmac / pki），验签时优先用此字段


def _get_signing_key() -> bytes:
    """从环境变量读取 HMAC 签名密钥（仅 ``hmac`` 后端使用）。

    缺省即抛 ``RuntimeError``：禁止回退硬编码开发密钥（任何人知悉常量即可伪造断言）。
    生产应通过 KMS/HSM 注入；CI/单测由 ``tests/conftest.py`` 统一 setdefault。
    """
    key = os.environ.get("LCA_SIGNING_KEY", "")
    if not key:
        raise RuntimeError(
            "LCA_SIGNING_KEY 未配置：拒绝以硬编码开发密钥签名。"
            "请通过 KMS/HSM 或部署密钥管理注入后重试；测试由 conftest 注入。"
        )
    if len(key) < 32:
        raise ValueError(
            f"LCA_SIGNING_KEY 长度不足 32 字符（当前 {len(key)}），密钥强度不达标。"
        )
    return key.encode()


def _sign(payload: str, backend: str | None = None) -> str:
    """按 backend 派发到 hmac 或 pki 后端。backend=None 时读环境变量。"""
    backend = backend or _backend()
    if backend == "pki":
        from carbon_trust.trust.pki_assertion import sign_payload  # 延迟导入避免无 cryptography 环境炸裂
        return sign_payload(payload)
    return hmac.new(_get_signing_key(), payload.encode(), hashlib.sha256).hexdigest()


def _verify(payload: str, signature: str, backend: str | None = None) -> bool:
    """按 backend 派发验签。backend=None 时读环境变量。"""
    backend = backend or _backend()
    if backend == "pki":
        from carbon_trust.trust.pki_assertion import verify_payload
        return verify_payload(payload, signature)
    expected = hmac.new(_get_signing_key(), payload.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)

def sign_assertion(
    statement: str,
    evidence: dict,
    assertion_type: str,
    signer_id: str = "vpp-ev-lca-v4",
    ttl_hours: int = 8760,  # 1 year default
) -> SignedAssertion:
    """Sign an assertion about a carbon accounting claim.

    Args:
        statement: Human-readable claim (e.g., "green_ratio > 30%")
        evidence: Supporting data dict (will be hashed, not stored)
        assertion_type: Type of assertion for categorization
        signer_id: Identity of the signer
        ttl_hours: Time-to-live in hours

    Returns:
        SignedAssertion with HMAC signature
    """
    from datetime import datetime, timezone, timedelta

    evidence_hash = hashlib.sha256(
        json.dumps(evidence, sort_keys=True, default=str).encode()
    ).hexdigest()

    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=ttl_hours)

    # Create signature over statement + evidence + timestamps
    payload = f"{statement}|{evidence_hash}|{now.isoformat()}|{expires.isoformat()}"
    used_backend = _backend()  # 固化签名时后端，写入 assertion.backend 供验签路由
    signature = _sign(payload, used_backend)

    return SignedAssertion(
        statement=statement,
        evidence_hash=evidence_hash,
        signature=signature,
        signed_at=now.isoformat(),
        signer_id=signer_id,
        valid_until=expires.isoformat(),
        assertion_type=assertion_type,
        backend=used_backend,
    )

def verify_assertion(assertion: SignedAssertion) -> dict:
    """Verify a signed assertion.

    Returns:
        dict with 'valid' (bool), 'reason' (str), and 'expired' (bool)
    """
    from datetime import datetime, timezone

    # Check expiration
    try:
        expires = datetime.fromisoformat(assertion.valid_until)
        if datetime.now(timezone.utc) > expires:
            return {'valid': False, 'reason': 'Assertion expired', 'expired': True}
    except (ValueError, TypeError):
        return {'valid': False, 'reason': 'Invalid expiration format', 'expired': False}

    # Verify signature — 优先用 assertion.backend 字段（签名时固化），
    # 缺省（旧数据）才回退到当前环境变量
    backend = getattr(assertion, "backend", None) or _backend()
    payload = f"{assertion.statement}|{assertion.evidence_hash}|{assertion.signed_at}|{assertion.valid_until}"

    if not _verify(payload, assertion.signature, backend):
        return {'valid': False, 'reason': 'Signature mismatch', 'expired': False}

    return {'valid': True, 'reason': 'Assertion verified', 'expired': False}

def create_green_ratio_assertion(green_ratio: float, threshold: float = 0.30,
                                  episode_id: int = 0, accounting_date: str = "") -> dict:
    """Create and return a signed assertion about green ratio exceeding a threshold.

    This replaces the previous zk_prove_green_ratio_threshold function.
    Unlike the old implementation (which was just SHA-256 hashing), this:
    1. Creates a structured assertion with clear statement
    2. Signs it with HMAC-SHA256
    3. Can be independently verified by anyone with the signing key
    4. Has expiration and signer identity
    """
    evidence = {
        'green_ratio': round(green_ratio, 6),
        'threshold': threshold,
        'episode_id': episode_id,
        'accounting_date': accounting_date,
    }

    if green_ratio > threshold:
        statement = f"green_ratio = {green_ratio:.4f} > {threshold:.0%} threshold (episode {episode_id}, {accounting_date})"
        assertion = sign_assertion(statement, evidence, "green_ratio_threshold")
        return {
            'can_prove': True,
            'assertion': asdict(assertion),
            'statement': statement,
            'verification': verify_assertion(assertion),
        }
    else:
        statement = f"green_ratio = {green_ratio:.4f} <= {threshold:.0%} threshold (episode {episode_id}, {accounting_date})"
        return {
            'can_prove': False,
            'assertion': None,
            'statement': statement,
            'verification': {'valid': False, 'reason': 'Threshold not met', 'expired': False},
        }
