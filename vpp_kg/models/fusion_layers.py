"""Shape-stable fusion layers shared by temporal and KG branches."""

from __future__ import annotations

import torch
from torch import nn


class FusionAdapter(nn.Module):
    def __init__(self, temporal_dim: int, graph_dim: int, output_dim: int, static_dim: int = 0):
        super().__init__()
        self.static_projection = nn.Linear(static_dim, output_dim) if static_dim else None
        input_dim = temporal_dim + graph_dim + (output_dim if static_dim else 0)
        self.network = nn.Sequential(
            nn.LayerNorm(input_dim),
            nn.Linear(input_dim, output_dim),
            nn.GELU(),
            nn.LayerNorm(output_dim),
        )

    def forward(
        self,
        temporal_state: torch.Tensor,
        graph_embedding: torch.Tensor,
        static_features: torch.Tensor | None = None,
    ) -> torch.Tensor:
        if temporal_state.ndim != 3 or graph_embedding.ndim != 2:
            raise ValueError("temporal_state must be [B,N,D] and graph_embedding must be [N,D]")
        if temporal_state.shape[1] != graph_embedding.shape[0]:
            raise ValueError("temporal and graph node counts differ")
        graph = graph_embedding.to(temporal_state.device, temporal_state.dtype).unsqueeze(0).expand(temporal_state.shape[0], -1, -1)
        values = [temporal_state, graph]
        if self.static_projection is not None:
            if static_features is None or static_features.ndim != 3:
                raise ValueError("static_features must be [B,N,F] when configured")
            values.append(self.static_projection(static_features.to(temporal_state.device, temporal_state.dtype)))
        return self.network(torch.cat(values, dim=-1))
