"""Graph construction and validation without PyG-specific dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np
import torch

from .contracts import GraphSnapshot
from .data.legacy import load_legacy_kg


def _numeric_features(entities: list[Any]) -> torch.Tensor:
    names = ["count", "fast_count", "slow_count", "area", "CBD", "dynamic_pricing", "station_max_power_kW", "grid_max_capacity_MW"]
    values = np.zeros((len(entities), len(names)), dtype=np.float32)
    for row, entity in enumerate(entities):
        attrs = dict(entity.attributes)
        for column, name in enumerate(names):
            try:
                values[row, column] = float(attrs.get(name, 0.0))
            except (TypeError, ValueError):
                values[row, column] = 0.0
    scale = np.maximum(np.nanmax(np.abs(values), axis=0), 1.0)
    return torch.from_numpy(np.nan_to_num(values / scale)).float()


def build_graph_snapshot() -> GraphSnapshot:
    raw = load_legacy_kg()
    snapshot = GraphSnapshot(
        node_ids=raw["node_ids"],
        node_types=raw["node_types"],
        edge_index=raw["edge_index"],
        edge_type=raw["edge_type"],
        edge_weight=raw["edge_weight"],
        relation_types=raw["relation_types"],
        node_features=_numeric_features(raw["entities"]),
        metadata=raw["metadata"],
    )
    validate_graph(snapshot)
    return snapshot


def validate_graph(snapshot: GraphSnapshot) -> None:
    node_count = len(snapshot.node_ids)
    if len(snapshot.node_types) != node_count:
        raise ValueError("node_ids and node_types length mismatch")
    if snapshot.edge_index.ndim != 2 or snapshot.edge_index.shape[0] != 2:
        raise ValueError("edge_index must have shape [2,E]")
    if snapshot.edge_type.shape != (snapshot.edge_index.shape[1],):
        raise ValueError("edge_type must contain one value per edge")
    if snapshot.edge_weight.shape != (snapshot.edge_index.shape[1],):
        raise ValueError("edge_weight must contain one value per edge")
    if snapshot.edge_index.numel():
        if int(snapshot.edge_index.min()) < 0 or int(snapshot.edge_index.max()) >= node_count:
            raise ValueError("edge index outside node table")
        if int(snapshot.edge_type.min()) < 0 or int(snapshot.edge_type.max()) >= len(snapshot.relation_types):
            raise ValueError("edge type outside relation table")
    if snapshot.node_features is not None and snapshot.node_features.shape[0] != node_count:
        raise ValueError("node_features and node table length mismatch")


def attach_station_nodes(graph: dict[str, Any], station_ids: Sequence[str]) -> tuple[dict[str, Any], list[int]]:
    """Attach data stations by explicit IDs; never map them by scenario heuristics."""
    result = dict(graph)
    node_ids = list(graph["node_ids"])
    node_types = list(graph["node_types"])
    node_features = graph.get("node_features")
    if node_features is None:
        node_features = torch.zeros(len(node_ids), 8)
    node_features = node_features.clone()
    indices: list[int] = []
    for station_id in station_ids:
        if station_id in node_ids:
            indices.append(node_ids.index(station_id))
            continue
        # A dataset station is a first-class node with an explicit source; it
        # is not silently assigned another station's embedding.
        indices.append(len(node_ids))
        node_ids.append(str(station_id))
        node_types.append("STATION_DATA")
        node_features = torch.cat([node_features, torch.zeros(1, node_features.shape[1])], dim=0)
    result["node_ids"] = node_ids
    result["node_types"] = node_types
    result["node_features"] = node_features
    result["metadata"] = {**graph.get("metadata", {}), "station_crosswalk": "explicit_id_or_new_station_node", "station_count": len(station_ids)}
    return result, indices
