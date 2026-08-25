from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any


def _canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class TrustLedgerAdapter:
    """Anchor fusion-stage hashes with AI4S's local Merkle block ledger."""

    def __init__(self, ledger_path: Path) -> None:
        project_root = Path(__file__).resolve().parents[2]
        ai4s_root = project_root / "AI4S-main" / "AI4S-main"
        if str(ai4s_root) not in sys.path:
            sys.path.insert(0, str(ai4s_root))
        from carbon_trust.trust.ledger.block_ledger import BlockLedger

        self._ledger = BlockLedger(str(ledger_path))

    def anchor(self, payloads: dict[str, Any], timestamp: str) -> dict[str, Any]:
        payload_hashes = {name: _canonical_hash(value) for name, value in payloads.items()}
        block = self._ledger.append_block(list(payload_hashes.values()), timestamp=timestamp)
        return {
            "backend": "AI4S.local_merkle_block_ledger",
            "block": block.to_dict(),
            "payload_hashes": payload_hashes,
            "verification": self._ledger.verify_chain(),
        }

