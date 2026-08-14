"""Stable contracts shared by data, model, federation and business layers."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
import hashlib
import hmac
import json
import math
import re
from typing import Any, Iterator, Mapping

import torch


@dataclass(frozen=True)
class CanonicalEntity:
    entity_id: str
    entity_type: str
    owner: str = "public"
    attributes: Mapping[str, Any] = field(default_factory=dict)
    source_hash: str = ""


@dataclass(frozen=True)
class CanonicalRelation:
    relation_id: int | str
    source_id: str
    target_id: str
    relation_type: str
    owner: str = "public"
    valid_time: str | None = None
    source_hash: str = ""


@dataclass(frozen=True)
class CanonicalEvent:
    event_id: str
    station_id: str
    event_time: str
    event_type: str
    values: Mapping[str, float] = field(default_factory=dict)
    owner: str = "charging"
    source_hash: str = ""


@dataclass(frozen=True)
class SampleKey:
    station_id: str
    window_start: str
    horizon: int

    def as_string(self) -> str:
        return f"{self.station_id}|{self.window_start}|{self.horizon}"


@dataclass(frozen=True)
class PartyManifest:
    party_id: str
    feature_names: tuple[str, ...]
    sample_keys: tuple[str, ...]
    schema_version: str = "kgv4-party-1.0"


@dataclass
class GraphSnapshot:
    node_ids: list[str]
    node_types: list[str]
    edge_index: Any
    edge_type: Any
    edge_weight: Any
    relation_types: list[str]
    node_features: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "kgv4-graph-1.0",
            "node_count": len(self.node_ids),
            "edge_count": int(self.edge_index.shape[1]),
            "node_ids": self.node_ids,
            "node_types": self.node_types,
            "relation_types": self.relation_types,
            "metadata": self.metadata,
        }


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


_PRIVATE_FIELD_PATTERN = re.compile(
    r"(?:^|[_\-.])(raw|private|secret|token|password|passwd|vin|plate|license|user|customer|phone|email|free|text|path|file)(?:$|[_\-.])",
    re.IGNORECASE,
)
_PRIVATE_ID_PATTERN = re.compile(r"(?:^|[_\-.])(vin|plate|license|user|customer|phone|email|vehicle)(?:$|[_\-.])", re.IGNORECASE)


def stable_private_identifier(raw_identifier: str, key: bytes, *, namespace: str = "id") -> str:
    """Return a stable non-reversible identifier for a private entity.

    The raw identifier is intentionally accepted only as an in-memory input;
    callers must persist and exchange the returned HMAC-derived value.
    """
    if not raw_identifier or not key or not namespace:
        raise ValueError("raw_identifier, key and namespace are required")
    digest = hmac.new(key, raw_identifier.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{namespace}_{digest[:32]}"


def _assert_public_mapping(name: str, value: Mapping[str, Any]) -> None:
    control_fields = {"raw_feature_egress", "redaction_status", "identifier_policy", "free_text_policy"}
    for key, item in value.items():
        key_text = str(key)
        if key_text in control_fields:
            continue
        if _PRIVATE_FIELD_PATTERN.search(key_text):
            raise ValueError(f"{name} contains a private field: {key_text}")
        if isinstance(item, Mapping):
            _assert_public_mapping(f"{name}.{key_text}", item)
        elif isinstance(item, str) and _PRIVATE_FIELD_PATTERN.search(item):
            raise ValueError(f"{name} contains a private marker")


@dataclass(frozen=True)
class ValidationReport:
    valid: bool
    checks: Mapping[str, bool]
    errors: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"valid": self.valid, "checks": dict(self.checks), "errors": list(self.errors)}


@dataclass(frozen=True)
class GraphArtifact:
    """Immutable, sanitized graph input shared by model backends.

    The artifact intentionally contains tensors and public metadata only.  Raw
    party data and credentials are kept outside this contract and therefore
    cannot accidentally cross the KG/model or federation boundary.
    """

    schema_version: str
    artifact_id: str
    graph_version: str
    node_ids: tuple[str, ...]
    node_types: tuple[str, ...]
    edge_index: torch.Tensor
    edge_type: torch.Tensor
    edge_weight: torch.Tensor
    relation_types: tuple[str, ...]
    node_features: torch.Tensor | None = None
    feature_manifest: Mapping[str, Any] = field(default_factory=dict)
    source_hashes: Mapping[str, str] = field(default_factory=dict)
    privacy_manifest: Mapping[str, Any] = field(default_factory=dict)
    content_sha256: str = ""

    def __post_init__(self) -> None:
        if not self.schema_version or not self.artifact_id or not self.graph_version:
            raise ValueError("schema_version, artifact_id and graph_version are required")
        if len(self.node_ids) != len(self.node_types) or len(set(self.node_ids)) != len(self.node_ids):
            raise ValueError("node_ids and node_types must be aligned and unique")
        if any(not str(value).strip() for value in self.node_ids):
            raise ValueError("node_ids cannot be empty")
        if any(_PRIVATE_ID_PATTERN.search(str(value)) for value in self.node_ids):
            raise ValueError("private identifiers must be replaced with keyed HMAC IDs")
        if len(set(self.relation_types)) != len(self.relation_types):
            raise ValueError("relation_types must be unique")
        if self.edge_index.ndim != 2 or tuple(self.edge_index.shape[:1]) != (2,):
            raise ValueError("edge_index must have shape [2, E]")
        edge_count = int(self.edge_index.shape[1])
        if self.edge_type.ndim != 1 or int(self.edge_type.shape[0]) != edge_count:
            raise ValueError("edge_type must have one value per edge")
        if self.edge_weight.ndim != 1 or int(self.edge_weight.shape[0]) != edge_count:
            raise ValueError("edge_weight must have one value per edge")
        tensors = (self.edge_index, self.edge_type, self.edge_weight)
        if self.node_features is not None:
            if self.node_features.ndim != 2 or int(self.node_features.shape[0]) != len(self.node_ids):
                raise ValueError("node_features must have shape [N, F]")
            tensors = (*tensors, self.node_features)
        if any(not bool(torch.isfinite(value.to(torch.float32)).all()) for value in tensors if value.is_floating_point()):
            raise ValueError("graph tensors must contain finite values")
        if edge_count:
            if int(self.edge_index.min()) < 0 or int(self.edge_index.max()) >= len(self.node_ids):
                raise ValueError("edge endpoint is outside node table")
            if int(self.edge_type.min()) < 0 or int(self.edge_type.max()) >= len(self.relation_types):
                raise ValueError("edge type is outside relation table")
            edge_ids = {
                (int(source), int(target), int(relation))
                for source, target, relation in zip(
                    self.edge_index[0].tolist(), self.edge_index[1].tolist(), self.edge_type.tolist()
                )
            }
            if len(edge_ids) != edge_count:
                raise ValueError("duplicate graph edge IDs")
        for name, digest in self.source_hashes.items():
            if not re.fullmatch(r"[0-9a-f]{64}", str(digest)):
                raise ValueError(f"source hash for {name} must be a lowercase SHA-256 digest")
        _assert_public_mapping("feature_manifest", self.feature_manifest)
        _assert_public_mapping("privacy_manifest", self.privacy_manifest)
        if self.privacy_manifest.get("raw_feature_egress") is not False:
            raise ValueError("privacy_manifest.raw_feature_egress must be false")
        if self.privacy_manifest.get("redaction_status") != "passed":
            raise ValueError("privacy_manifest.redaction_status must be passed")
        expected = _sha256(self._hash_payload())
        if self.content_sha256 and self.content_sha256 != expected:
            raise ValueError("content_sha256 mismatch")
        object.__setattr__(self, "content_sha256", expected)

    def _hash_payload(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "artifact_id": self.artifact_id,
            "graph_version": self.graph_version,
            "node_ids": list(self.node_ids),
            "node_types": list(self.node_types),
            "edge_index": self.edge_index.detach().cpu().tolist(),
            "edge_type": self.edge_type.detach().cpu().tolist(),
            "edge_weight": self.edge_weight.detach().cpu().tolist(),
            "relation_types": list(self.relation_types),
            "node_features": self.node_features.detach().cpu().tolist() if self.node_features is not None else None,
            "feature_manifest": dict(self.feature_manifest),
            "source_hashes": dict(self.source_hashes),
            "privacy_manifest": dict(self.privacy_manifest),
        }

    def content_hash_matches(self) -> bool:
        return self.content_sha256 == _sha256(self._hash_payload())

    def to_dict(self) -> dict[str, Any]:
        return {
            **{key: value for key, value in self._hash_payload().items() if key not in {"edge_index", "edge_type", "edge_weight", "node_features"}},
            "node_count": len(self.node_ids),
            "edge_count": int(self.edge_index.shape[1]),
            "edge_index_shape": list(self.edge_index.shape),
            "edge_type_shape": list(self.edge_type.shape),
            "edge_weight_shape": list(self.edge_weight.shape),
            "node_features_shape": list(self.node_features.shape) if self.node_features is not None else None,
            "content_sha256": self.content_sha256,
        }


@dataclass(frozen=True)
class GraphEmbedding:
    values: torch.Tensor
    node_ids: tuple[str, ...]
    node_mask: torch.Tensor
    backend_id: str
    canonical_dim: int
    graph_artifact_sha256: str

    def __post_init__(self) -> None:
        if self.values.ndim != 2 or self.values.shape[0] != len(self.node_ids):
            raise ValueError("graph embedding must have shape [N, D]")
        if self.values.shape[1] != self.canonical_dim or self.canonical_dim <= 0:
            raise ValueError("graph embedding canonical dimension mismatch")
        if self.node_mask.ndim != 1 or self.node_mask.shape[0] != len(self.node_ids):
            raise ValueError("node_mask must have shape [N]")
        if not bool(torch.isfinite(self.values).all()):
            raise ValueError("graph embedding must be finite")


@dataclass(frozen=True)
class ModelSpec:
    schema_version: str
    model_version: str
    graph_backend: str
    temporal_backend: str
    canonical_dim: int
    graph_artifact_sha256: str
    task_heads: tuple[str, ...]
    parameter_schema_sha256: str

    def __post_init__(self) -> None:
        if self.canonical_dim <= 0 or not self.graph_backend or not self.temporal_backend:
            raise ValueError("invalid model specification")
        if not re.fullmatch(r"[0-9a-f]{64}", self.graph_artifact_sha256) or not re.fullmatch(r"[0-9a-f]{64}", self.parameter_schema_sha256):
            raise ValueError("model hashes must be SHA-256 digests")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ModelOutput(Mapping[str, Any]):
    load: torch.Tensor
    flexibility: torch.Tensor
    uncertainty: torch.Tensor
    business: torch.Tensor | None = None
    relation_scores: torch.Tensor | None = None
    model_version: str = ""
    hidden: torch.Tensor | None = None
    kg_state: torch.Tensor | None = None

    def as_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "load": self.load,
            "flexibility": self.flexibility,
            "uncertainty": self.uncertainty,
        }
        if self.business is not None:
            result["business"] = self.business
        if self.relation_scores is not None:
            result["relation_scores"] = self.relation_scores
        if self.hidden is not None:
            result["hidden"] = self.hidden
        if self.kg_state is not None:
            result["kg_state"] = self.kg_state
        result["model_version"] = self.model_version
        return result

    def __getitem__(self, key: str) -> Any:
        return self.as_dict()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self.as_dict())

    def __len__(self) -> int:
        return len(self.as_dict())


def dataclass_dict(value: Any) -> dict[str, Any]:
    return asdict(value)
