"""S2 Fabric 后端开关：make_ledger_anchor 工厂 + 本地模式回归。"""
from __future__ import annotations

import pytest


def test_make_ledger_anchor_defaults_local():
    """未设 LEDGER_BACKEND → FabricStyleLedgerAnchor（本地 Merkle 委托）。"""
    from carbon_trust.trust.ledger.fabric_anchor import (
        make_ledger_anchor,
        FabricStyleLedgerAnchor,
    )

    anchor = make_ledger_anchor("/tmp/anchor_chain.jsonl")
    assert isinstance(anchor, FabricStyleLedgerAnchor)


def test_make_ledger_anchor_explicit_local(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "local")
    from carbon_trust.trust.ledger.fabric_anchor import (
        make_ledger_anchor,
        FabricStyleLedgerAnchor,
    )

    anchor = make_ledger_anchor("/tmp/anchor_chain.jsonl")
    assert isinstance(anchor, FabricStyleLedgerAnchor)


def test_make_ledger_anchor_fabric_missing_env_raises(monkeypatch):
    """LEDGER_BACKEND=fabric 但缺 FABRIC_* → RuntimeError 提示部署未就绪。"""
    monkeypatch.setenv("LEDGER_BACKEND", "fabric")
    for v in (
        "FABRIC_ENDPOINT", "FABRIC_MSP_ID", "FABRIC_CERT",
        "FABRIC_KEY", "FABRIC_TLS_ROOT",
    ):
        monkeypatch.delenv(v, raising=False)

    from carbon_trust.trust.ledger.fabric_anchor import make_ledger_anchor

    with pytest.raises(RuntimeError, match="FABRIC_"):
        make_ledger_anchor("/tmp/anchor_chain.jsonl")


def test_anchor_credit_records_local_backend(tmp_path):
    """端到端：anchor_credit_records 默认走本地 Merkle，输出 backend=fabric_compat。"""
    from carbon_trust.trust.ledger.anchor import anchor_credit_records

    chain = tmp_path / "anchor_chain.jsonl"
    info = anchor_credit_records(
        [{"credit_id": "CREDIT-x", "credited_kg": 1.0, "grade": "A"}],
        str(chain),
        timestamp="2025-06-15T10:00Z",
    )
    assert info["backend"] == "fabric_compat"
    assert info["leaf_count"] == 1
    assert "merkle_root" in info
    assert "tx_id" in info  # 兼容字段，本地委托生成确定性 tx_id
