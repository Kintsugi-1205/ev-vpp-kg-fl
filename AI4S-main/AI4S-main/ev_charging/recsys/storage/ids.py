"""确定性 ID / 匿名哈希助手。

自包含于 recsys（遵守 CLAUDE.md 模块单向依赖：recsys 不 import credit/trust），
但有意复刻 credit/anti_double_count.py 的约定，使 recsys 侧 strategy_id/feedback_id
与 trust 层 credit_id 风格一致、可端到端追溯（决策 D5）。
"""

from __future__ import annotations

import hashlib
import json

_NAMESPACE = "vpp-ev-lca"


def anon_hash(identifier: str) -> str:
    """把可识别标识匿名化为 16 位十六进制哈希（对齐 charger_id_hash/user_hash）。"""
    return hashlib.sha256(f"{_NAMESPACE}:{identifier}".encode()).hexdigest()[:16]


def deterministic_id(prefix: str, *components: object) -> str:
    """由组件确定性派生带前缀的 24 位 ID（对齐 CREDIT-<hash[:24]>）。

    同组件 → 同 ID（可追溯、防重复）。组件用 JSON 数组序列化后哈希，
    避免分隔符碰撞（('a|b','c') 与 ('a','b|c') 不会撞）。
    """
    raw = json.dumps([_NAMESPACE, *[str(c) for c in components]], ensure_ascii=False)
    digest = hashlib.sha256(raw.encode()).hexdigest()[:24]
    return f"{prefix}-{digest}"
