"""PKI（ECDSA-P256）签名断言 — 替代对称 HMAC，实现第三方可验证抗抵赖。

设计：
- 私钥签名（``LCA_SIGNING_KEY_PEM`` 由 KMS/HSM 注入），公钥公开验证；
- ECDSA over SHA-256(prehashed)，签名结果以 hex 编码；
- 公钥指纹（SHA-256 前 16 hex 字符）随断言携带，验签方据其选钥。

切换方式：
- 默认仍走 HMAC（``LCA_SIG_BACKEND=hmac`` 或未设）；
- 设 ``LCA_SIG_BACKEND=pki`` 切换到本模块，由 ``signed_assertion._sign`` /
  ``_verify`` 经 ``LCA_SIG_BACKEND`` 派发。

依赖：``cryptography>=42.0.0``（requirements.txt 已声明）。
"""
from __future__ import annotations

import hashlib
import os

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils


def _load_private_key():
    """从 ``LCA_SIGNING_KEY_PEM`` 加载 ECDSA-P256 私钥（PKCS#8 PEM，无口令）。"""
    pem = os.environ.get("LCA_SIGNING_KEY_PEM", "")
    if not pem:
        raise RuntimeError(
            "LCA_SIGNING_KEY_PEM 未配置：PKI 后端要求由 KMS/HSM 注入 ECDSA-P256 私钥。"
        )
    return serialization.load_pem_private_key(pem.encode(), password=None)


def load_public_key_pem() -> str:
    """公开发布的验签公钥 PEM（可随断言分发或挂网站）。"""
    return os.environ["LCA_VERIFY_PUBKEY_PEM"]


def public_key_fingerprint(pubkey_pem: str) -> str:
    """公钥指纹（SHA-256 前 16 hex），用于验签方选钥。"""
    return hashlib.sha256(pubkey_pem.encode()).hexdigest()[:16]


def sign_payload(payload: str) -> str:
    """对 ``payload`` 计算 SHA-256 摘要并用 ECDSA-P256 私钥签名，返回 hex。"""
    digest = hashlib.sha256(payload.encode()).digest()
    sig = _load_private_key().sign(digest, ec.ECDSA(utils.Prehashed(hashes.SHA256())))
    return sig.hex()


def verify_payload(payload: str, signature_hex: str, pubkey_pem: str | None = None) -> bool:
    """用公钥验证 ``payload`` / ``signature_hex``。验证失败返回 False（不抛异常）。"""
    pub = serialization.load_pem_public_key((pubkey_pem or load_public_key_pem()).encode())
    digest = hashlib.sha256(payload.encode()).digest()
    try:
        pub.verify(
            bytes.fromhex(signature_hex),
            digest,
            ec.ECDSA(utils.Prehashed(hashes.SHA256())),
        )
        return True
    except (InvalidSignature, ValueError):
        return False


def generate_keypair_pem() -> tuple[str, str]:
    """生成本地测试用 ECDSA-P256 密钥对（生产应走 KMS）。

    返回 ``(private_pem, public_pem)``，均不含口令；仅供测试 / 演示。
    """
    priv = ec.generate_private_key(ec.SECP256R1())
    private_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    public_pem = priv.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    return private_pem, public_pem


__all__ = [
    "sign_payload",
    "verify_payload",
    "load_public_key_pem",
    "public_key_fingerprint",
    "generate_keypair_pem",
]
