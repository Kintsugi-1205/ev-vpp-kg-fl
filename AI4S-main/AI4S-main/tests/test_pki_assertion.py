"""S1 PKI 后端：ECDSA-P256 签名/验签 + 后端开关集成测试。"""
from __future__ import annotations

import pytest


@pytest.fixture
def pki_env(monkeypatch):
    """生成 ECDSA-P256 密钥对并注入环境变量。"""
    from carbon_trust.trust.pki_assertion import generate_keypair_pem

    priv, pub = generate_keypair_pem()
    monkeypatch.setenv("LCA_SIGNING_KEY_PEM", priv)
    monkeypatch.setenv("LCA_VERIFY_PUBKEY_PEM", pub)
    monkeypatch.setenv("LCA_SIG_BACKEND", "pki")
    # 同步清掉 HMAC key 防回退误判
    monkeypatch.delenv("LCA_SIGNING_KEY", raising=False)
    return pub


def test_pki_round_trip(pki_env):
    """PKI 签名 → 公钥验签 通过。"""
    from carbon_trust.trust.pki_assertion import sign_payload, verify_payload

    sig = sign_payload("green_ratio > 30%|abc|2025-01-01|2026-01-01")
    assert verify_payload("green_ratio > 30%|abc|2025-01-01|2026-01-01", sig) is True


def test_pki_tamper_detection(pki_env):
    """篡改 payload → 验签失败。"""
    from carbon_trust.trust.pki_assertion import sign_payload, verify_payload

    sig = sign_payload("original")
    assert verify_payload("tampered", sig) is False


def test_pki_missing_private_key_raises(monkeypatch):
    """缺省 LCA_SIGNING_KEY_PEM → RuntimeError。"""
    monkeypatch.delenv("LCA_SIGNING_KEY_PEM", raising=False)
    from carbon_trust.trust.pki_assertion import sign_payload

    with pytest.raises(RuntimeError, match="LCA_SIGNING_KEY_PEM"):
        sign_payload("x")


def test_signed_assertion_backend_switch(pki_env):
    """LCA_SIG_BACKEND=pki → sign_assertion 走 PKI 后端；篡改可被检出。"""
    from carbon_trust.trust.signed_assertion import (
        sign_assertion,
        verify_assertion,
        SignedAssertion,
    )

    assertion = sign_assertion("green_ratio > 30%", {"x": 1}, "green_ratio_threshold")
    assert verify_assertion(assertion)["valid"] is True

    tampered = SignedAssertion(
        statement="tampered",
        evidence_hash=assertion.evidence_hash,
        signature=assertion.signature,
        signed_at=assertion.signed_at,
        signer_id=assertion.signer_id,
        valid_until=assertion.valid_until,
        assertion_type=assertion.assertion_type,
        backend=assertion.backend,  # 保留原 backend（OCR 修复：避免 backend 漂移）
    )
    assert verify_assertion(tampered)["valid"] is False


def test_signed_assertion_hmac_backend(monkeypatch):
    """LCA_SIG_BACKEND=hmac（默认）→ 走 HMAC 后端。"""
    monkeypatch.setenv("LCA_SIG_BACKEND", "hmac")
    monkeypatch.setenv("LCA_SIGNING_KEY", "x" * 32)
    from carbon_trust.trust.signed_assertion import sign_assertion, verify_assertion

    assertion = sign_assertion("green_ratio > 30%", {"x": 1}, "green_ratio_threshold")
    assert verify_assertion(assertion)["valid"] is True
