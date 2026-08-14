"""Canonical dataset entry point used by CLI and downstream integrations."""

from __future__ import annotations

from typing import Any

from ..config import RuntimeConfig
from ..graph import attach_station_nodes, build_graph_snapshot
from .stgnn import STData, load_st_data


def canonicalize_dataset(config: RuntimeConfig | None = None, dataset_name: str = "ST-EVCDP") -> dict[str, Any]:
    config = config or RuntimeConfig.default()
    data: STData = load_st_data(config, dataset_name)
    graph = build_graph_snapshot()
    graph_dict = {
        "node_ids": graph.node_ids,
        "node_types": graph.node_types,
        "edge_index": graph.edge_index,
        "edge_type": graph.edge_type,
        "edge_weight": graph.edge_weight,
        "relation_types": graph.relation_types,
        "node_features": graph.node_features,
        "metadata": graph.metadata,
    }
    graph_dict, station_node_ids = attach_station_nodes(graph_dict, data.station_ids)
    return {"data": data, "graph": graph_dict, "station_node_ids": station_node_ids, "schema_version": "kgv4-canonical-1.0"}
