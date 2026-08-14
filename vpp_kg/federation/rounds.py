"""Fail-closed, model-version-bound federation round state."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json
import re
from typing import Mapping

import torch

from ..contracts import ModelSpec
from .secure_aggregation import SecureAggregator, SecureMessage


@dataclass
class FederationRound:
    task_id: str
    round_id: str
    round_index: int
    spec: ModelSpec
    party_ids: tuple[str, ...]
    base_state: dict[str, torch.Tensor]
    aggregator: SecureAggregator
    updates: dict[str, SecureMessage] = field(default_factory=dict)
    state: str = "open"
    aggregated_state: dict[str, torch.Tensor] | None = None

    def upload(self, message: SecureMessage) -> None:
        if self.state != "open":
            raise RuntimeError(f"round is not open: {self.state}")
        if message.task_id != self.task_id or message.round_id != self.round_id:
            raise ValueError("secure message round identity mismatch")
        if message.round_index != self.round_index:
            raise ValueError("secure message round index mismatch")
        if message.model_version != self.spec.model_version:
            raise ValueError("secure message model_version mismatch")
        if message.graph_artifact_sha256 != self.spec.graph_artifact_sha256:
            raise ValueError("secure message graph artifact mismatch")
        if not re.fullmatch(r"[0-9a-f]{64}", message.payload_sha256):
            raise ValueError("secure message payload hash is required")
        if message.party_id not in self.party_ids:
            raise ValueError("unknown federation participant")
        expected_keys = set(self.base_state)
        if set(message.payload) != expected_keys:
            raise ValueError("secure message parameter names differ from model state")
        if message.party_id in self.updates:
            raise ValueError("duplicate federation participant update")
        self.updates[message.party_id] = message

    def commit(self) -> dict[str, torch.Tensor]:
        if self.state != "open":
            raise RuntimeError(f"round is not open: {self.state}")
        if len(self.updates) < self.aggregator.threshold:
            raise RuntimeError(f"quorum not reached: {len(self.updates)} < {self.aggregator.threshold}")
        try:
            aggregate = self.aggregator.aggregate(list(self.updates.values()), self.round_index)
            self.aggregated_state = {}
            for name, base in self.base_state.items():
                delta = aggregate[name].to(base.device, base.dtype)
                if delta.shape != base.shape or not bool(torch.isfinite(delta).all()):
                    raise ValueError(f"aggregated parameter is invalid: {name}")
                self.aggregated_state[name] = base + delta
            self.state = "committed"
            return {name: value.clone() for name, value in self.aggregated_state.items()}
        except Exception:
            self.state = "aborted"
            self.aggregated_state = None
            raise

    def status(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "round_id": self.round_id,
            "round_index": self.round_index,
            "model_version": self.spec.model_version,
            "graph_artifact_sha256": self.spec.graph_artifact_sha256,
            "participants": list(self.party_ids),
            "uploaded": sorted(self.updates),
            "quorum": self.aggregator.threshold,
            "state": self.state,
        }


class FederationCoordinator:
    """Transport-independent coordinator used by tests and the gRPC service."""

    def __init__(
        self,
        *,
        threshold: int | None = None,
        seed: int = 20260814,
        nonce_path: str | Path | None = None,
        state_path: str | Path | None = None,
    ):
        self.threshold = threshold
        self.seed = seed
        self.nonce_path = nonce_path
        self.state_path = Path(state_path) if state_path is not None else None
        self.rounds: dict[str, FederationRound] = {}
        self.parties: dict[str, dict[str, str]] = {}

    def _persist(self, round_state: FederationRound) -> None:
        if self.state_path is None:
            return
        if not round_state.round_id or any(char in round_state.round_id for char in "\\/"):
            raise ValueError("round_id must be path-safe for persistence")
        self.state_path.mkdir(parents=True, exist_ok=True)
        payload = round_state.status()
        payload["base_state"] = {
            name: {"shape": list(value.shape), "dtype": str(value.dtype), "values": value.detach().cpu().tolist()}
            for name, value in sorted(round_state.base_state.items())
        }
        if round_state.aggregated_state is not None:
            payload["aggregated_state"] = {
                name: {"shape": list(value.shape), "dtype": str(value.dtype), "values": value.detach().cpu().tolist()}
                for name, value in sorted(round_state.aggregated_state.items())
            }
        path = self.state_path / f"{round_state.round_id}.json"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        temporary.replace(path)

    def register_party(self, party_id: str, *, certificate_fingerprint: str = "", signing_public_key: str = "") -> dict[str, object]:
        if not party_id:
            raise ValueError("party_id is required")
        self.parties[party_id] = {
            "party_id": party_id,
            "certificate_fingerprint": certificate_fingerprint,
            "signing_public_key": signing_public_key,
        }
        return dict(self.parties[party_id])

    def start_round(
        self,
        *,
        task_id: str,
        round_id: str,
        round_index: int,
        spec: ModelSpec,
        party_ids: list[str],
        base_state: Mapping[str, torch.Tensor],
    ) -> FederationRound:
        if round_id in self.rounds:
            raise ValueError(f"round already exists: {round_id}")
        if len(set(party_ids)) != len(party_ids) or len(party_ids) < 2:
            raise ValueError("at least two unique parties are required")
        unregistered = [party_id for party_id in party_ids if party_id not in self.parties]
        if unregistered:
            raise ValueError(f"participants must register before a round starts: {unregistered}")
        state = {name: value.detach().cpu().clone() for name, value in base_state.items()}
        aggregator = SecureAggregator(party_ids, threshold=self.threshold, seed=self.seed, nonce_path=self.nonce_path)
        for party_id in party_ids:
            public_key = self.parties.get(party_id, {}).get("signing_public_key", "")
            if public_key:
                aggregator.register_public_key(party_id, public_key)
        round_state = FederationRound(task_id, round_id, round_index, spec, tuple(party_ids), state, aggregator)
        self.rounds[round_id] = round_state
        self._persist(round_state)
        return round_state

    def upload(self, message: SecureMessage) -> dict[str, object]:
        if message.round_id not in self.rounds:
            raise KeyError(f"unknown round: {message.round_id}")
        round_state = self.rounds[message.round_id]
        round_state.upload(message)
        self._persist(round_state)
        return round_state.status()

    def commit(self, round_id: str) -> dict[str, object]:
        if round_id not in self.rounds:
            raise KeyError(f"unknown round: {round_id}")
        round_state = self.rounds[round_id]
        try:
            state = round_state.commit()
        except Exception:
            self._persist(round_state)
            raise
        self._persist(round_state)
        return {"status": round_state.status(), "state": state}

    def status(self, round_id: str) -> dict[str, object]:
        if round_id not in self.rounds:
            raise KeyError(f"unknown round: {round_id}")
        return self.rounds[round_id].status()
