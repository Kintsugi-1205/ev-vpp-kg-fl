"""Privacy-preserving blockchain attestation records."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict, dataclass
from typing import Any


def stable_hash(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_subject(subject_id: str) -> str:
    return hashlib.sha256(subject_id.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class AttestationPayload:
    record_type: str
    subject_hash: str
    data_hash: str
    source: str
    permission_scope: str
    model_version: str | None = None
    carbon_credit: float | None = None
    carbon_points: float | None = None
    credit_policy_version: str | None = None
    transaction_ref: str | None = None
    created_at: float = 0.0

    @classmethod
    def create(
        cls,
        *,
        record_type: str,
        subject_id: str,
        payload: dict[str, Any],
        source: str,
        permission_scope: str,
        model_version: str | None = None,
        carbon_credit: float | None = None,
        carbon_points: float | None = None,
        credit_policy_version: str | None = None,
    ) -> "AttestationPayload":
        return cls(
            record_type=record_type,
            subject_hash=hash_subject(subject_id),
            data_hash=stable_hash(payload),
            source=source,
            permission_scope=permission_scope,
            model_version=model_version,
            carbon_credit=carbon_credit,
            carbon_points=carbon_points,
            credit_policy_version=credit_policy_version,
            transaction_ref=f"tx-{uuid.uuid4().hex[:12]}",
            created_at=time.time(),
        )

    def to_ledger_payload(self) -> dict[str, Any]:
        return asdict(self)
