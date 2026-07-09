from __future__ import annotations

import json

from ev_vpp.governance.ledger import BlockchainLedger


def test_ledger_detects_tampering(tmp_path):
    ledger_path = tmp_path / "ledger.jsonl"
    ledger = BlockchainLedger(str(ledger_path))
    ledger.append_transaction("DATA_AUTHORIZATION", {"vpp_id": "VPP_01", "allowed": True})
    assert ledger.verify_chain()

    lines = ledger_path.read_text(encoding="utf-8").splitlines()
    first_tx = json.loads(lines[-1])
    first_tx["payload"]["allowed"] = False
    lines[-1] = json.dumps(first_tx, ensure_ascii=False)
    ledger_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    tampered = BlockchainLedger(str(ledger_path))
    assert not tampered.verify_chain()
