"""S1 即时硬化：签名断言密钥不得回退硬编码开发密钥。

验证两条不变量：
1. 缺省 ``LCA_SIGNING_KEY`` 时调用 ``sign_assertion`` 必须抛 ``RuntimeError``；
2. 密钥长度 < 32 字符必须抛 ``ValueError``。

测试通过 ``monkeypatch.delenv`` 临时移除环境变量，验证失败即抛；
通过后再 ``setenv`` 还原以避免污染后续测试。
"""
from __future__ import annotations

import pytest


def test_missing_signing_key_raises(monkeypatch):
    """缺省密钥 → RuntimeError，禁止回退硬编码开发密钥。"""
    monkeypatch.delenv("LCA_SIGNING_KEY", raising=False)
    from carbon_trust.trust.signed_assertion import sign_assertion

    with pytest.raises(RuntimeError, match="LCA_SIGNING_KEY"):
        sign_assertion("green_ratio > 30%", {"x": 1}, "green_ratio_threshold")


def test_short_signing_key_raises(monkeypatch):
    """密钥长度 < 32 → ValueError（密钥强度不达标）。"""
    monkeypatch.setenv("LCA_SIGNING_KEY", "short")
    from carbon_trust.trust.signed_assertion import sign_assertion

    with pytest.raises(ValueError, match="32"):
        sign_assertion("green_ratio > 30%", {"x": 1}, "green_ratio_threshold")


def test_valid_signing_key_round_trip(monkeypatch):
    """合法密钥（≥32 字符）→ 签名 + 验签通过。"""
    monkeypatch.setenv("LCA_SIGNING_KEY", "x" * 32)
    from carbon_trust.trust.signed_assertion import (
        sign_assertion,
        verify_assertion,
    )

    assertion = sign_assertion("green_ratio > 30%", {"x": 1}, "green_ratio_threshold")
    assert verify_assertion(assertion)["valid"] is True
