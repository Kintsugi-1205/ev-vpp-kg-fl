"""Validated import boundary for independent public vehicle-domain knowledge."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_EXAMPLE = Path(__file__).resolve().parent / "assets" / "vehicle_knowledge_example.json"


def canonical_key(value: object) -> str:
    text = re.sub(r"[^0-9A-Za-z_]+", "_", str(value).strip())
    return re.sub(r"_+", "_", text).strip("_").lower()


def normalize_properties(properties: dict[str, Any]) -> dict[str, Any]:
    normalized = {}
    for key, value in properties.items():
        canonical = canonical_key(key)
        if not canonical:
            raise ValueError(f"vehicle knowledge property has an empty canonical key: {key!r}")
        if isinstance(value, dict):
            value = normalize_properties(value)
        elif isinstance(value, list):
            value = [normalize_properties(item) if isinstance(item, dict) else item for item in value]
        normalized[canonical] = value
    return normalized


@dataclass(frozen=True)
class VehicleKnowledgeGraph:
    graph_name: str
    version: str
    node_types: tuple[str, ...]
    edge_types: tuple[str, ...]
    nodes: tuple[dict[str, Any], ...]
    edges: tuple[dict[str, Any], ...]
    public_example: bool


def load_vehicle_knowledge(path: str | Path | None = None) -> VehicleKnowledgeGraph:
    """Load and normalize an explicitly supplied vehicle graph or the public example.

    This graph is intentionally separate from inferred vehicle classes: imported
    brands/models are never assigned to repository sessions without observed evidence.
    """
    source = Path(path) if path is not None else DEFAULT_EXAMPLE
    payload = json.loads(source.read_text(encoding="utf-8"))
    node_types = tuple(str(value) for value in payload.get("node_type_definition", []))
    edge_types = tuple(str(value) for value in payload.get("edge_type_definition", []))
    if not node_types or not edge_types:
        raise ValueError("vehicle knowledge type definitions are required")

    nodes = []
    node_ids = set()
    for raw in payload.get("nodes", []):
        node_id = str(raw.get("id", "")).strip()
        node_type = str(raw.get("type", "")).strip()
        if not node_id or node_id in node_ids:
            raise ValueError(f"duplicate or empty vehicle knowledge node id: {node_id!r}")
        if node_type not in node_types:
            raise ValueError(f"unknown vehicle knowledge node type: {node_type}")
        node_ids.add(node_id)
        nodes.append({
            "id": node_id,
            "type": node_type,
            "name": str(raw.get("name", "")).strip(),
            "properties": normalize_properties(dict(raw.get("properties", {}))),
        })

    edges = []
    edge_ids = set()
    for raw in payload.get("edges", []):
        edge_id = str(raw.get("id", "")).strip()
        relation = str(raw.get("type", "")).strip()
        source_id = str(raw.get("source", "")).strip()
        target_id = str(raw.get("target", "")).strip()
        if not edge_id or edge_id in edge_ids:
            raise ValueError(f"duplicate or empty vehicle knowledge edge id: {edge_id!r}")
        if relation not in edge_types:
            raise ValueError(f"unknown vehicle knowledge edge type: {relation}")
        if source_id not in node_ids or target_id not in node_ids:
            raise ValueError(f"dangling vehicle knowledge edge: {edge_id}")
        edge_ids.add(edge_id)
        edges.append({
            "id": edge_id, "type": relation, "source": source_id, "target": target_id,
            "properties": normalize_properties(dict(raw.get("properties", {}))),
        })

    return VehicleKnowledgeGraph(
        graph_name=str(payload.get("graph_name", source.stem)),
        version=str(payload.get("version", "1.0")),
        node_types=node_types,
        edge_types=edge_types,
        nodes=tuple(nodes),
        edges=tuple(edges),
        public_example=source.resolve() == DEFAULT_EXAMPLE.resolve(),
    )
