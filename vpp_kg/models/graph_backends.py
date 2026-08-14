"""Pluggable KG graph encoders with a stable canonical output contract."""

from __future__ import annotations

import hashlib
from typing import Any, Mapping, Protocol

import torch
from torch import nn

from ..contracts import GraphArtifact, GraphEmbedding
from .layers import BasisRGCNLayer


class GraphEncoder(Protocol):
    backend_id: str

    def encode(self, artifact: GraphArtifact, *, canonical_dim: int) -> GraphEmbedding: ...

    def model_spec(self) -> Mapping[str, Any]: ...


def _graph_state(artifact: GraphArtifact, embedding: nn.Embedding, feature_projection: nn.Module | None) -> torch.Tensor:
    state = embedding.weight
    if feature_projection is not None:
        if artifact.node_features is None:
            raise ValueError("graph artifact requires node_features for this encoder")
        state = state + feature_projection(artifact.node_features.to(state.device, state.dtype))
    return state


class GraphEncoderBase(nn.Module):
    backend_id = "base"

    def __init__(self, node_count: int, relation_count: int, feature_dim: int, hidden_dim: int, canonical_dim: int):
        super().__init__()
        if min(node_count, relation_count, hidden_dim, canonical_dim) <= 0:
            raise ValueError("graph encoder dimensions must be positive")
        self.node_count = node_count
        self.relation_count = relation_count
        self.feature_dim = feature_dim
        self.hidden_dim = hidden_dim
        self.canonical_dim = canonical_dim
        self.embedding = nn.Embedding(node_count, hidden_dim)
        self.feature_projection = nn.Linear(feature_dim, hidden_dim) if feature_dim else None
        self.output_projection = nn.Sequential(nn.LayerNorm(hidden_dim), nn.Linear(hidden_dim, canonical_dim))
        nn.init.normal_(self.embedding.weight, std=0.02)

    def _encode_states(self, artifact: GraphArtifact) -> torch.Tensor:
        raise NotImplementedError

    def encode(self, artifact: GraphArtifact, *, canonical_dim: int | None = None) -> GraphEmbedding:
        if len(artifact.node_ids) != self.node_count or len(artifact.relation_types) != self.relation_count:
            raise ValueError("graph artifact shape does not match encoder")
        if canonical_dim is not None and canonical_dim != self.canonical_dim:
            raise ValueError("encoder canonical_dim is fixed at construction time")
        state = self.output_projection(self._encode_states(artifact))
        return GraphEmbedding(
            values=state,
            node_ids=tuple(artifact.node_ids),
            node_mask=torch.ones(len(artifact.node_ids), dtype=torch.bool, device=state.device),
            backend_id=self.backend_id,
            canonical_dim=self.canonical_dim,
            graph_artifact_sha256=artifact.content_sha256,
        )

    def model_spec(self) -> dict[str, Any]:
        return {
            "backend_id": self.backend_id,
            "hidden_dim": self.hidden_dim,
            "canonical_dim": self.canonical_dim,
            "node_count": self.node_count,
            "relation_count": self.relation_count,
        }


class RGCNGraphEncoder(GraphEncoderBase):
    backend_id = "rgcn"

    def __init__(self, node_count: int, relation_count: int, feature_dim: int, hidden_dim: int = 128, canonical_dim: int = 64, bases: int = 4):
        super().__init__(node_count, relation_count, feature_dim, hidden_dim, canonical_dim)
        self.layers = nn.ModuleList([
            BasisRGCNLayer(hidden_dim, hidden_dim, relation_count, bases),
            BasisRGCNLayer(hidden_dim, hidden_dim, relation_count, bases),
        ])
        self.norms = nn.ModuleList([nn.LayerNorm(hidden_dim), nn.LayerNorm(hidden_dim)])

    def _encode_states(self, artifact: GraphArtifact) -> torch.Tensor:
        state = _graph_state(artifact, self.embedding, self.feature_projection)
        for layer, norm in zip(self.layers, self.norms):
            state = torch.nn.functional.gelu(norm(layer(state, artifact.edge_index, artifact.edge_type, artifact.edge_weight)))
        return state


class _MeanGraphLayer(nn.Module):
    def __init__(self, input_dim: int, output_dim: int):
        super().__init__()
        self.self_projection = nn.Linear(input_dim, output_dim)
        self.neighbor_projection = nn.Linear(input_dim, output_dim)
        self.norm = nn.LayerNorm(output_dim)

    def forward(self, state: torch.Tensor, edge_index: torch.Tensor, edge_weight: torch.Tensor) -> torch.Tensor:
        source, target = edge_index.to(state.device)
        messages = state.index_select(0, source)
        messages = messages * edge_weight.to(state.device, state.dtype).view(-1, 1)
        aggregate = torch.zeros_like(state)
        aggregate.scatter_add_(0, target.view(-1, 1).expand(-1, state.shape[-1]), messages)
        degree = torch.zeros(state.shape[0], device=state.device, dtype=state.dtype)
        degree.scatter_add_(0, target, edge_weight.to(state.device, state.dtype))
        aggregate = aggregate / degree.clamp_min(1.0).view(-1, 1)
        return torch.nn.functional.gelu(self.norm(self.self_projection(state) + self.neighbor_projection(aggregate)))


class GraphSAGEGraphEncoder(GraphEncoderBase):
    backend_id = "graphsage"

    def __init__(self, node_count: int, relation_count: int, feature_dim: int, hidden_dim: int = 128, canonical_dim: int = 64):
        super().__init__(node_count, relation_count, feature_dim, hidden_dim, canonical_dim)
        self.layers = nn.ModuleList([_MeanGraphLayer(hidden_dim, hidden_dim), _MeanGraphLayer(hidden_dim, hidden_dim)])

    def _encode_states(self, artifact: GraphArtifact) -> torch.Tensor:
        state = _graph_state(artifact, self.embedding, self.feature_projection)
        for layer in self.layers:
            state = layer(state, artifact.edge_index, artifact.edge_weight)
        return state


class _GATLayer(nn.Module):
    def __init__(self, input_dim: int, output_dim: int):
        super().__init__()
        self.projection = nn.Linear(input_dim, output_dim, bias=False)
        self.attention = nn.Parameter(torch.empty(2 * output_dim))
        self.norm = nn.LayerNorm(output_dim)
        nn.init.xavier_uniform_(self.attention.view(1, -1))

    def forward(self, state: torch.Tensor, edge_index: torch.Tensor, edge_weight: torch.Tensor) -> torch.Tensor:
        source, target = edge_index.to(state.device)
        projected = self.projection(state)
        if source.numel() == 0:
            return torch.nn.functional.gelu(self.norm(projected))
        pair = torch.cat([projected.index_select(0, source), projected.index_select(0, target)], dim=-1)
        logits = torch.nn.functional.leaky_relu((pair * self.attention).sum(-1), negative_slope=0.2)
        logits = logits + torch.log(edge_weight.to(state.device, logits.dtype).clamp_min(1e-6))
        max_per_target = torch.full((state.shape[0],), float("-inf"), device=state.device, dtype=logits.dtype)
        max_per_target.scatter_reduce_(0, target, logits, reduce="amax", include_self=True)
        exp_logits = torch.exp(logits - max_per_target.index_select(0, target))
        denominator = torch.zeros(state.shape[0], device=state.device, dtype=logits.dtype)
        denominator.scatter_add_(0, target, exp_logits)
        attention = exp_logits / denominator.index_select(0, target).clamp_min(1e-12)
        messages = projected.index_select(0, source) * attention.view(-1, 1)
        aggregate = torch.zeros_like(projected)
        aggregate.scatter_add_(0, target.view(-1, 1).expand(-1, projected.shape[-1]), messages)
        return torch.nn.functional.gelu(self.norm(projected + aggregate))


class GATGraphEncoder(GraphEncoderBase):
    backend_id = "gat"

    def __init__(self, node_count: int, relation_count: int, feature_dim: int, hidden_dim: int = 128, canonical_dim: int = 64):
        super().__init__(node_count, relation_count, feature_dim, hidden_dim, canonical_dim)
        self.layers = nn.ModuleList([_GATLayer(hidden_dim, hidden_dim), _GATLayer(hidden_dim, hidden_dim)])

    def _encode_states(self, artifact: GraphArtifact) -> torch.Tensor:
        state = _graph_state(artifact, self.embedding, self.feature_projection)
        for layer in self.layers:
            state = layer(state, artifact.edge_index, artifact.edge_weight)
        return state


GRAPH_ENCODER_REGISTRY = {
    "rgcn": RGCNGraphEncoder,
    "gat": GATGraphEncoder,
    "graphsage": GraphSAGEGraphEncoder,
}


def build_graph_encoder(
    backend: str,
    *,
    node_count: int,
    relation_count: int,
    feature_dim: int,
    hidden_dim: int = 128,
    canonical_dim: int = 64,
) -> GraphEncoderBase:
    try:
        encoder_type = GRAPH_ENCODER_REGISTRY[backend.lower()]
    except KeyError as exc:
        raise ValueError(f"unknown graph encoder backend: {backend}") from exc
    return encoder_type(node_count, relation_count, feature_dim, hidden_dim, canonical_dim)


def parameter_schema_hash(module: nn.Module) -> str:
    payload = [(name, list(value.shape), str(value.dtype)) for name, value in module.named_parameters()]
    return hashlib.sha256(repr(payload).encode("utf-8")).hexdigest()
