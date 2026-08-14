"""Small typed graph and Adapter layers implemented with plain PyTorch."""

from __future__ import annotations

import torch
from torch import nn


class BasisRGCNLayer(nn.Module):
    def __init__(self, input_dim: int, output_dim: int, relation_count: int, bases: int = 4):
        super().__init__()
        if min(input_dim, output_dim, relation_count, bases) <= 0:
            raise ValueError("graph dimensions must be positive")
        self.relation_count = relation_count
        self.bases = nn.Parameter(torch.empty(bases, input_dim, output_dim))
        self.coefficients = nn.Parameter(torch.empty(relation_count, bases))
        self.self_loop = nn.Linear(input_dim, output_dim, bias=False)
        self.bias = nn.Parameter(torch.zeros(output_dim))
        nn.init.xavier_uniform_(self.bases)
        nn.init.xavier_uniform_(self.coefficients)

    def forward(self, states: torch.Tensor, edge_index: torch.Tensor, edge_type: torch.Tensor, edge_weight: torch.Tensor | None = None) -> torch.Tensor:
        squeeze = states.ndim == 2
        if squeeze:
            states = states.unsqueeze(0)
        if states.ndim != 3:
            raise ValueError("states must have shape [N,D] or [B,N,D]")
        source, target = edge_index.to(states.device)
        edge_type = edge_type.to(states.device)
        if source.numel() != edge_type.numel():
            raise ValueError("one relation type is required per edge")
        result = self.self_loop(states)
        if source.numel():
            weights = torch.einsum("rb,bio->rio", self.coefficients, self.bases).index_select(0, edge_type)
            messages = torch.einsum("bei,eio->beo", states.index_select(1, source), weights)
            messages = messages.to(result.dtype)
            if edge_weight is not None:
                messages = messages * edge_weight.to(states.device, result.dtype).view(1, -1, 1)
                degree_values = edge_weight.to(states.device, result.dtype)
            else:
                degree_values = torch.ones(source.numel(), device=states.device, dtype=result.dtype)
            aggregate = torch.zeros_like(result)
            aggregate.scatter_add_(1, target.view(1, -1, 1).expand(states.shape[0], -1, result.shape[-1]), messages)
            degree = torch.zeros(states.shape[1], device=states.device, dtype=result.dtype)
            degree.scatter_add_(0, target, degree_values)
            result = result + aggregate / degree.clamp_min(1.0).view(1, -1, 1)
        return (result + self.bias).squeeze(0) if squeeze else result + self.bias


class BottleneckAdapter(nn.Module):
    def __init__(self, hidden_dim: int, bottleneck: int = 32, scale: float = 1.0):
        super().__init__()
        self.scale = scale
        self.norm = nn.LayerNorm(hidden_dim)
        self.down = nn.Linear(hidden_dim, bottleneck)
        self.up = nn.Linear(bottleneck, hidden_dim)
        nn.init.zeros_(self.up.weight)
        nn.init.zeros_(self.up.bias)

    def forward(self, value: torch.Tensor) -> torch.Tensor:
        return value + self.scale * self.up(torch.nn.functional.gelu(self.down(self.norm(value))))


class RelationAdapter(nn.Module):
    """Few-shot relation adapter based on support head-tail differences."""

    def __init__(self, hidden_dim: int, bottleneck: int = 32):
        super().__init__()
        self.adapter = BottleneckAdapter(hidden_dim, bottleneck)
        self.attention = nn.Sequential(nn.LayerNorm(hidden_dim), nn.Linear(hidden_dim, 1))

    def prototype(self, states: torch.Tensor, support_heads: torch.Tensor, support_tails: torch.Tensor) -> torch.Tensor:
        if support_heads.numel() == 0 or support_heads.shape != support_tails.shape:
            raise ValueError("support heads and tails must be non-empty and aligned")
        delta = states.index_select(0, support_tails) - states.index_select(0, support_heads)
        weights = torch.softmax(self.attention(delta).squeeze(-1), dim=0)
        return self.adapter((weights.unsqueeze(-1) * delta).sum(0))

    def score(self, states: torch.Tensor, heads: torch.Tensor, candidates: torch.Tensor, relation: torch.Tensor) -> torch.Tensor:
        projected = states.index_select(0, heads) + relation
        tails = states.index_select(0, candidates)
        return -torch.cdist(projected, tails) + 0.1 * torch.nn.functional.cosine_similarity(projected.unsqueeze(1), tails.unsqueeze(0), dim=-1)
