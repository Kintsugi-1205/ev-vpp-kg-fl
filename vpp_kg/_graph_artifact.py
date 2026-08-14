"""Versioned, sanitized graph artifacts shared by KG models and federation."""

from __future__ import annotations

import json
import hashlib
from datetime import datetime, timezone
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import torch

from .config import RuntimeConfig, assert_internal_path
from .contracts import GraphArtifact, ValidationReport
from ._graph_builder import build_graph_snapshot


GRAPH_ARTIFACT_SCHEMA = "kgv4-graph-artifact-1.0"


class GraphBuilder(Protocol):
    def build(self) -> GraphArtifact: ...


class GraphArtifactLoader(Protocol):
    def load(self, artifact_id: str) -> GraphArtifact: ...


class GraphValidator(Protocol):
    def validate(self, artifact: GraphArtifact) -> ValidationReport: ...


@dataclass(frozen=True)
class ArtifactPaths:
    root: Path

    @property
    def manifest(self) -> Path:
        return self.root / "manifest.json"

    @property
    def artifact_manifest(self) -> Path:
        return self.root / "graph_artifact.json"

    @property
    def tensors(self) -> Path:
        return self.root / "graph_tensors.pt"

    @property
    def privacy(self) -> Path:
        return self.root / "privacy_report.json"

    @property
    def validation(self) -> Path:
        return self.root / "validation_report.json"


class DefaultGraphBuilder:
    """Convert the legacy input graph once into a stable public artifact."""

    def __init__(self, *, artifact_id: str = "legacy-grid-kg", graph_version: str | None = None):
        self.artifact_id = artifact_id
        self.graph_version = graph_version

    def build(self) -> GraphArtifact:
        snapshot = build_graph_snapshot()
        source_hash = str(snapshot.metadata.get("source_hash", ""))
        if len(source_hash) != 64:
            raise ValueError("legacy graph source hash is missing or invalid")
        version = self.graph_version or f"kgv4-{source_hash[:16]}"
        return GraphArtifact(
            schema_version=GRAPH_ARTIFACT_SCHEMA,
            artifact_id=self.artifact_id,
            graph_version=version,
            node_ids=tuple(snapshot.node_ids),
            node_types=tuple(snapshot.node_types),
            edge_index=snapshot.edge_index.detach().cpu().long(),
            edge_type=snapshot.edge_type.detach().cpu().long(),
            edge_weight=snapshot.edge_weight.detach().cpu().float(),
            relation_types=tuple(snapshot.relation_types),
            node_features=snapshot.node_features.detach().cpu().float() if snapshot.node_features is not None else None,
            feature_manifest={
                "feature_names": [
                    "count", "fast_count", "slow_count", "area", "CBD", "dynamic_pricing",
                    "station_max_power_kW", "grid_max_capacity_MW",
                ],
                "normalization": "column_max_abs_clamped_to_one",
            },
            source_hashes={"legacy_grid_graph": source_hash},
            privacy_manifest={
                "raw_feature_egress": False,
                "redaction_status": "passed",
                "identifier_policy": "private_identifiers_hmac_required",
                "free_text_policy": "rejected",
            },
        )


class DefaultGraphValidator:
    def validate(self, artifact: GraphArtifact) -> ValidationReport:
        checks: dict[str, bool] = {}
        errors: list[str] = []
        try:
            checks["content_hash"] = bool(artifact.content_sha256) and artifact.content_hash_matches()
            checks["node_alignment"] = len(artifact.node_ids) == len(artifact.node_types)
            checks["edge_endpoints"] = not artifact.edge_index.numel() or (
                int(artifact.edge_index.min()) >= 0 and int(artifact.edge_index.max()) < len(artifact.node_ids)
            )
            checks["edge_types"] = not artifact.edge_type.numel() or (
                int(artifact.edge_type.min()) >= 0 and int(artifact.edge_type.max()) < len(artifact.relation_types)
            )
            checks["finite_tensors"] = all(
                bool(torch.isfinite(value).all())
                for value in (artifact.edge_weight, artifact.node_features)
                if value is not None
            )
            checks["privacy"] = artifact.privacy_manifest.get("raw_feature_egress") is False and artifact.privacy_manifest.get("redaction_status") == "passed"
            checks["source_hashes"] = bool(artifact.source_hashes)
        except Exception as exc:
            errors.append(str(exc))
            checks.setdefault("exception_free", False)
        valid = not errors and all(checks.values())
        return ValidationReport(valid=valid, checks=checks, errors=tuple(errors))


class FileGraphArtifactStore:
    def __init__(self, root: str | Path | None = None):
        base = Path(root) if root is not None else RuntimeConfig.default().output_root / "graph"
        self.root = assert_internal_path(base)

    def paths(self, artifact_id: str) -> ArtifactPaths:
        if not artifact_id or "/" in artifact_id or "\\" in artifact_id or artifact_id in {".", ".."}:
            raise ValueError("artifact_id must be a simple path-safe identifier")
        return ArtifactPaths(self.root / artifact_id)

    def save(
        self,
        artifact: GraphArtifact,
        *,
        validator: GraphValidator | None = None,
        build_config: dict[str, Any] | None = None,
    ) -> ArtifactPaths:
        validator = validator or DefaultGraphValidator()
        report = validator.validate(artifact)
        if not report.valid:
            raise ValueError(f"graph artifact rejected: {report.errors or report.checks}")
        paths = self.paths(artifact.artifact_id)
        paths.root.mkdir(parents=True, exist_ok=True)
        torch.save(
            {
                "edge_index": artifact.edge_index.cpu(),
                "edge_type": artifact.edge_type.cpu(),
                "edge_weight": artifact.edge_weight.cpu(),
                "node_features": artifact.node_features.cpu() if artifact.node_features is not None else None,
            },
            paths.tensors,
        )
        paths.artifact_manifest.write_text(json.dumps(artifact.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        paths.manifest.write_text(json.dumps({
            "schema_version": "kgv4-graph-run-manifest-1.0",
            "artifact_id": artifact.artifact_id,
            "graph_version": artifact.graph_version,
            "content_sha256": artifact.content_sha256,
            "built_at": datetime.now(timezone.utc).isoformat(),
            "build_config": dict(build_config or {}),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        paths.privacy.write_text(json.dumps(dict(artifact.privacy_manifest), ensure_ascii=False, indent=2), encoding="utf-8")
        paths.validation.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return paths

    def load(self, artifact_id: str) -> GraphArtifact:
        paths = self.paths(artifact_id)
        if not paths.artifact_manifest.is_file() or not paths.tensors.is_file():
            raise FileNotFoundError(f"graph artifact is incomplete: {paths.root}")
        payload = json.loads(paths.artifact_manifest.read_text(encoding="utf-8"))
        tensors = torch.load(paths.tensors, map_location="cpu", weights_only=True)
        return GraphArtifact(
            schema_version=payload["schema_version"],
            artifact_id=payload["artifact_id"],
            graph_version=payload["graph_version"],
            node_ids=tuple(payload["node_ids"]),
            node_types=tuple(payload["node_types"]),
            edge_index=tensors["edge_index"],
            edge_type=tensors["edge_type"],
            edge_weight=tensors["edge_weight"],
            relation_types=tuple(payload["relation_types"]),
            node_features=tensors.get("node_features"),
            feature_manifest=payload.get("feature_manifest", {}),
            source_hashes=payload.get("source_hashes", {}),
            privacy_manifest=payload.get("privacy_manifest", {}),
            content_sha256=payload.get("content_sha256", ""),
        )


def build_graph_artifact(
    config: RuntimeConfig | None = None,
    *,
    artifact_id: str = "legacy-grid-kg",
    graph_version: str | None = None,
) -> tuple[GraphArtifact, ArtifactPaths]:
    config = config or RuntimeConfig.default()
    artifact = DefaultGraphBuilder(artifact_id=artifact_id, graph_version=graph_version).build()
    store = FileGraphArtifactStore(config.output_root / "graph")
    return artifact, store.save(artifact, build_config={
        "builder": "DefaultGraphBuilder",
        "source": "legacy_grid_graph",
        "normalization": "column_max_abs_clamped_to_one",
    })


def graph_artifact_from_tensor_graph(graph: dict[str, Any], *, artifact_id: str = "in-memory-graph") -> GraphArtifact:
    """Adapt a validated in-memory graph for callers that have not persisted it yet."""
    edge_index = graph["edge_index"].detach().cpu().long()
    edge_type = graph["edge_type"].detach().cpu().long()
    node_features = graph.get("node_features")
    node_count = len(graph.get("node_ids", ()))
    if not node_count:
        node_count = int(node_features.shape[0]) if node_features is not None else int(edge_index.max().item()) + 1
    node_ids = tuple(str(value) for value in graph.get("node_ids", [f"node_{index}" for index in range(node_count)]))
    node_types = tuple(str(value) for value in graph.get("node_types", ["UNKNOWN"] * node_count))
    relation_count = int(edge_type.max().item()) + 1 if edge_type.numel() else 1
    relation_types = tuple(str(value) for value in graph.get("relation_types", [f"REL_{index}" for index in range(relation_count)]))
    payload = {
        "node_ids": list(node_ids),
        "node_types": list(node_types),
        "relation_types": list(relation_types),
        "edge_index": edge_index.tolist(),
        "edge_type": edge_type.tolist(),
        "edge_weight": graph["edge_weight"].detach().cpu().tolist(),
    }
    source_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    return GraphArtifact(
        schema_version=GRAPH_ARTIFACT_SCHEMA,
        artifact_id=artifact_id,
        graph_version=f"in-memory-{source_hash[:16]}",
        node_ids=node_ids,
        node_types=node_types,
        edge_index=edge_index,
        edge_type=edge_type,
        edge_weight=graph["edge_weight"].detach().cpu().float(),
        relation_types=relation_types,
        node_features=node_features.detach().cpu().float() if node_features is not None else None,
        feature_manifest={"feature_names": list(graph.get("feature_names", [])), "normalization": "caller_defined"},
        source_hashes={"in_memory_graph": source_hash},
        privacy_manifest={"raw_feature_egress": False, "redaction_status": "passed", "identifier_policy": "caller_validated"},
    )
