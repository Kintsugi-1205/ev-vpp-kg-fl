"""Architecture-neutral contracts between model backends and federation."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol

import torch

from ..contracts import ModelSpec


@dataclass(frozen=True)
class LocalBatch:
    x: torch.Tensor
    target: torch.Tensor
    graph: Any
    edge_index: torch.Tensor
    edge_weight: torch.Tensor | None = None


@dataclass(frozen=True)
class LocalTrainResult:
    steps: int
    losses: tuple[float, ...]
    sample_count: int


@dataclass(frozen=True)
class FederatedUpdate:
    task_id: str
    round_id: str
    participant_id: str
    model_version: str
    graph_artifact_sha256: str
    sample_count: int
    payload: Mapping[str, torch.Tensor]
    payload_sha256: str

    @staticmethod
    def _payload_digest(payload: Mapping[str, torch.Tensor]) -> str:
        digest_payload = {
            name: {
                "shape": list(value.shape),
                "dtype": str(value.dtype),
                "values": value.detach().cpu().tolist(),
            }
            for name, value in sorted(payload.items())
        }
        return hashlib.sha256(json.dumps(digest_payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    @classmethod
    def create(
        cls,
        *,
        task_id: str,
        round_id: str,
        participant_id: str,
        model_version: str,
        graph_artifact_sha256: str,
        sample_count: int,
        payload: Mapping[str, torch.Tensor],
    ) -> "FederatedUpdate":
        digest = cls._payload_digest(payload)
        result = cls(task_id, round_id, participant_id, model_version, graph_artifact_sha256, sample_count, dict(payload), digest)
        result.validate()
        return result

    def validate(self, expected_spec: ModelSpec | None = None) -> None:
        if not self.task_id or not self.round_id or not self.participant_id or self.sample_count <= 0:
            raise ValueError("federated update identity and sample_count are required")
        if expected_spec is not None:
            if self.model_version != expected_spec.model_version:
                raise ValueError("federated update model_version mismatch")
            if self.graph_artifact_sha256 != expected_spec.graph_artifact_sha256:
                raise ValueError("federated update graph artifact mismatch")
        if not self.payload:
            raise ValueError("federated update payload cannot be empty")
        if any(not bool(torch.isfinite(value.detach().float()).all()) for value in self.payload.values()):
            raise ValueError("federated update payload must be finite")
        if self.payload_sha256 != self._payload_digest(self.payload):
            raise ValueError("federated update payload hash mismatch")


class FederatedModelAdapter(Protocol):
    def model_spec(self) -> ModelSpec: ...

    def state_dict(self) -> Mapping[str, torch.Tensor]: ...

    def load_state_dict(self, state: Mapping[str, torch.Tensor]) -> None: ...

    def train_local(self, local_data: LocalBatch, *, local_steps: int) -> LocalTrainResult: ...

    def build_update(self, *, task_id: str, round_id: str, participant_id: str, sample_count: int) -> FederatedUpdate: ...


def state_schema_hash(state: Mapping[str, torch.Tensor]) -> str:
    payload = [(name, list(value.shape), str(value.dtype)) for name, value in sorted(state.items())]
    return hashlib.sha256(repr(payload).encode("utf-8")).hexdigest()
