import numpy as np
import torch

from vpp_kg.config import RuntimeConfig
from vpp_kg.data.stgnn import load_st_data, make_windows
from vpp_kg.graph import attach_station_nodes, build_graph_snapshot
from vpp_kg.models.fusion import KGv4Model
from vpp_kg.rules import ConstraintProjector


def test_fused_model_forward_and_rule_projection():
    config = RuntimeConfig.default()
    data = load_st_data(config)
    x_np, y_np, _ = make_windows(data, window=4, horizon=2, stride=100)
    snapshot = build_graph_snapshot()
    graph = {"node_ids": snapshot.node_ids, "node_types": snapshot.node_types, "edge_index": snapshot.edge_index, "edge_type": snapshot.edge_type, "edge_weight": snapshot.edge_weight, "relation_types": snapshot.relation_types, "node_features": snapshot.node_features}
    graph, stations = attach_station_nodes(graph, data.station_ids)
    tensors = {key: graph[key] for key in ("edge_index", "edge_type", "edge_weight", "node_features")}
    model = KGv4Model(len(graph["node_ids"]), len(graph["relation_types"]), x_np.shape[-1], stations, hidden_dim=8, horizon=2, node_feature_dim=8)
    output = model(torch.from_numpy(x_np[:1]), tensors, torch.from_numpy(data.edge_index), torch.from_numpy(data.edge_weight))
    assert output["load"].shape == (1, 2, len(data.station_ids))
    assert output["flexibility"].shape == (1, 2, len(data.station_ids), 2)
    assert torch.isfinite(output["load"]).all()
    raw = np.asarray([[-2.0, 20.0, 4.0]], dtype=np.float32)
    projected = ConstraintProjector().project(raw, np.asarray([[10.0, 10.0, 10.0]], dtype=np.float32))
    assert projected["valid"]
    assert np.all(np.asarray(projected["projected_power"]) >= 0)
    assert np.all(np.asarray(projected["projected_power"]) <= 10)
