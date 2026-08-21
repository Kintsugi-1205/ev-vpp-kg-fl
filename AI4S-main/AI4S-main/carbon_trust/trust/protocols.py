"""Trust module Protocol definitions.

Defines abstract interfaces for assertion signing and hash chain building.
Enables engine/ to depend on interfaces rather than concrete implementations.

Usage pattern (same as recsys/ci_forecast.py CIProvider):
    from trust.protocols import AssertionSigner, HashChainBuilder

    def my_pipeline(signer: AssertionSigner, chain_builder: HashChainBuilder):
        assertion = signer.create_green_ratio_assertion(...)
        chain = chain_builder.build(episodes_data, accounting_date)
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from trust.signed_assertion import SignedAssertion


@runtime_checkable
class AssertionSigner(Protocol):
    """Protocol for HMAC-SHA256 assertion signing.

    Implementations:
        - trust.adapters.FunctionAssertionSigner (wraps sign_assertion + create_green_ratio_assertion)
    """

    def sign(
        self,
        statement: str,
        evidence: dict,
        assertion_type: str,
        signer_id: str = "vpp-ev-lca-v4",
        ttl_hours: int = 8760,
    ) -> SignedAssertion:
        """Sign an assertion about a carbon accounting claim."""
        ...

    def create_green_ratio_assertion(
        self,
        green_ratio: float,
        threshold: float = 0.30,
        episode_id: int = 0,
        accounting_date: str = "",
    ) -> dict:
        """Create a signed assertion about green electricity ratio.

        Returns:
            dict with keys: assertion (SignedAssertion | None), can_prove, statement.
        """
        ...


@runtime_checkable
class HashChainBuilder(Protocol):
    """Protocol for SHA-256 hash chain construction.

    Implementations:
        - trust.adapters.FunctionHashChainBuilder (wraps build_hash_chain)
    """

    def build(
        self,
        episodes_data: list[dict],
        accounting_date: str = "",
    ) -> list[str]:
        """Build a SHA-256 hash chain over episode carbon metrics.

        Returns:
            List of hex digest strings, one per episode.
        """
        ...


@runtime_checkable
class LedgerAnchor(Protocol):
    """Protocol for anchoring payload hashes into a tamper-evident ledger (Phase 23A).

    Implementations:
        - trust.ledger.anchor.BlockLedgerAnchor (Merkle 块账本)
        - trust.ledger.fabric_anchor.FabricStyleLedgerAnchor (Fabric-compatible facade)
    """

    def anchor(self, payload_hashes: list, timestamp: str) -> dict:
        """Anchor a batch of payload hashes as a new ledger block.

        Returns:
            dict with keys: block_index, block_hash, merkle_root.
        """
        ...


@runtime_checkable
class PrivateAggregationEngine(Protocol):
    """Protocol for cross-domain private aggregation using HE or compatible schemes."""

    def aggregate_named_metrics(self, parties: dict[str, dict[str, float]]) -> dict:
        """Aggregate per-party metrics without exposing raw values to the aggregator."""
        ...
