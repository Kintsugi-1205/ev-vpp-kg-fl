from __future__ import annotations

import torch
from torch import nn

from .layers import BasisRGCNLayer, BottleneckAdapter


class HeteroKGEncoder(nn.Module):
    def __init__(self, node_count: int, relation_count: int, feature_dim: int = 0, hidden_dim: int = 64, bases: int = 4):
        super().__init__()
        self.embedding = nn.Embedding(node_count, hidden_dim)
        self.feature_projection = nn.Linear(feature_dim, hidden_dim) if feature_dim else None
        self.layers = nn.ModuleList([
            BasisRGCNLayer(hidden_dim, hidden_dim, relation_count, bases),
            BasisRGCNLayer(hidden_dim, hidden_dim, relation_count, bases),
        ])
        self.norms = nn.ModuleList([nn.LayerNorm(hidden_dim), nn.LayerNorm(hidden_dim)])
        self.adapters = nn.ModuleList([BottleneckAdapter(hidden_dim), BottleneckAdapter(hidden_dim)])
        nn.init.normal_(self.embedding.weight, std=0.02)

    def forward(self, edge_index: torch.Tensor, edge_type: torch.Tensor, edge_weight: torch.Tensor | None = None, node_features: torch.Tensor | None = None) -> torch.Tensor:
        state = self.embedding.weight
        if self.feature_projection is not None:
            if node_features is None or node_features.shape != (state.shape[0], self.feature_projection.in_features):
                raise ValueError("node_features does not match configured KG feature dimension")
            state = state + self.feature_projection(node_features.to(state.device, state.dtype))
        for layer, norm, adapter in zip(self.layers, self.norms, self.adapters):
            update = torch.nn.functional.gelu(norm(layer(state, edge_index, edge_type, edge_weight)))
            state = adapter(state + update)
        return state
