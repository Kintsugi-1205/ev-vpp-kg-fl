"""Concrete Protocol adapters for trust module.

Wraps free functions (sign_assertion, create_green_ratio_assertion, build_hash_chain)
into Protocol-compatible classes so the composition root can wire them
without depending on concrete function signatures.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from carbon_trust.trust.signed_assertion import sign_assertion, create_green_ratio_assertion
from carbon_trust.trust.hash_chain import build_hash_chain
from carbon_trust.trust.he.collaborative import HomomorphicAggregationEngine

if TYPE_CHECKING:
    from trust.signed_assertion import SignedAssertion


class FunctionAssertionSigner:
    """Adapter: wraps sign_assertion + create_green_ratio_assertion → AssertionSigner Protocol."""

    def sign(
        self,
        statement: str,
        evidence: dict,
        assertion_type: str,
        signer_id: str = "vpp-ev-lca-v4",
        ttl_hours: int = 8760,
    ) -> SignedAssertion:
        return sign_assertion(
            statement=statement,
            evidence=evidence,
            assertion_type=assertion_type,
            signer_id=signer_id,
            ttl_hours=ttl_hours,
        )

    def create_green_ratio_assertion(
        self,
        green_ratio: float,
        threshold: float = 0.30,
        episode_id: int = 0,
        accounting_date: str = "",
    ) -> dict:
        return create_green_ratio_assertion(
            green_ratio=green_ratio,
            threshold=threshold,
            episode_id=episode_id,
            accounting_date=accounting_date,
        )


class FunctionHashChainBuilder:
    """Adapter: wraps build_hash_chain → HashChainBuilder Protocol."""

    def build(
        self,
        episodes_data: list[dict],
        accounting_date: str = "",
    ) -> list[str]:
        return build_hash_chain(
            episodes_data=episodes_data,
            accounting_date=accounting_date,
        )


class PaillierAggregationAdapter:
    """Adapter exposing HE aggregation through the trust protocol surface."""

    def __init__(self, scale: int = 1000):
        self._engine = HomomorphicAggregationEngine(scale=scale)

    def aggregate_named_metrics(self, parties: dict[str, dict[str, float]]) -> dict:
        return self._engine.aggregate_named_metrics(parties)
