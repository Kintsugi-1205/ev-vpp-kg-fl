from __future__ import annotations

import torch
from torch import nn

from .layers import BottleneckAdapter
from .fusion_layers import FusionAdapter
from .temporal import TemporalTransformer


class GraphConv(nn.Module):
    def __init__(self, input_dim: int, hidden_dim: int):
        super().__init__()
        self.self_projection = nn.Linear(input_dim, hidden_dim)
        self.neighbor_projection = nn.Linear(input_dim, hidden_dim)
        self.norm = nn.LayerNorm(hidden_dim)

    def forward(self, state: torch.Tensor, edge_index: torch.Tensor, edge_weight: torch.Tensor | None = None) -> torch.Tensor:
        # state is [B,T,N,F]; graph propagation is vectorized across B*T.
        batch, steps, nodes, _ = state.shape
        source, target = edge_index.to(state.device)
        flat = state.reshape(batch * steps, nodes, -1)
        neighbor = torch.zeros(batch * steps, nodes, flat.shape[-1], device=state.device, dtype=state.dtype)
        message = flat.index_select(1, source)
        if edge_weight is not None:
            message = message * edge_weight.to(state.device, state.dtype).view(1, -1, 1)
        neighbor.scatter_add_(1, target.view(1, -1, 1).expand(flat.shape[0], -1, flat.shape[-1]), message)
        degree = torch.zeros(nodes, device=state.device, dtype=state.dtype)
        degree.scatter_add_(0, target, torch.ones_like(target, dtype=state.dtype))
        neighbor = neighbor / degree.clamp_min(1.0).view(1, -1, 1)
        result = self.self_projection(flat) + self.neighbor_projection(neighbor)
        return torch.nn.functional.gelu(self.norm(result)).reshape(batch, steps, nodes, -1)


class SpatioTemporalGNN(nn.Module):
    def __init__(
        self,
        input_dim: int,
        hidden_dim: int = 64,
        horizon: int = 6,
        dropout: float = 0.1,
        adapter_bottleneck: int | None = None,
        use_adapter: bool = True,
        temporal_heads: int = 4,
        temporal_layers: int = 2,
        temporal_causal: bool = True,
    ):
        super().__init__()
        self.horizon = horizon
        self.input_projection = nn.Linear(input_dim, hidden_dim)
        self.spatial = GraphConv(hidden_dim, hidden_dim)
        self.use_adapter = use_adapter
        self.station_adapter = BottleneckAdapter(hidden_dim, bottleneck=adapter_bottleneck or max(8, hidden_dim // 4))
        self.temporal = TemporalTransformer(hidden_dim, hidden_dim, heads=temporal_heads, layers=temporal_layers, dropout=dropout)
        self.temporal_causal = temporal_causal
        self.context_fusion = FusionAdapter(hidden_dim, hidden_dim, hidden_dim)
        self.dropout = nn.Dropout(dropout)
        self.forecast_head = nn.Linear(hidden_dim, horizon)
        self.flexibility_head = nn.Linear(hidden_dim, horizon * 2)
        self.uncertainty_head = nn.Linear(hidden_dim, horizon)

    def forward(self, x: torch.Tensor, edge_index: torch.Tensor, edge_weight: torch.Tensor | None = None, kg_context: torch.Tensor | None = None) -> dict[str, torch.Tensor]:
        if x.ndim != 4:
            raise ValueError("x must have shape [B,T,N,F]")
        state = self.input_projection(x)
        state = self.spatial(state, edge_index, edge_weight)
        if self.use_adapter:
            state = self.station_adapter(state)
        temporal = state.permute(0, 2, 1, 3).reshape(x.shape[0] * x.shape[2], x.shape[1], -1)
        encoded = self.temporal(temporal, causal=self.temporal_causal)
        last = self.dropout(encoded[:, -1]).reshape(x.shape[0], x.shape[2], -1)
        if kg_context is not None:
            if kg_context.shape != (x.shape[2], last.shape[-1]):
                raise ValueError("kg_context must have shape [N,H]")
            last = self.context_fusion(last, kg_context)
        load = self.forecast_head(last).permute(0, 2, 1)
        flexibility = self.flexibility_head(last).view(x.shape[0], x.shape[2], self.horizon, 2).permute(0, 2, 1, 3)
        flexibility = torch.nn.functional.softplus(flexibility)
        uncertainty = torch.nn.functional.softplus(self.uncertainty_head(last)).permute(0, 2, 1)
        return {"load": load, "flexibility": flexibility, "uncertainty": uncertainty, "hidden": last}
