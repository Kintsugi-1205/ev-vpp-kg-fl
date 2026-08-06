"""Pure-PyTorch models migrated and corrected for KG v2."""

from __future__ import annotations

import torch
from torch import nn


class SegmentGraphAttention(nn.Module):
    """Multi-head attention with a numerically stable softmax per destination."""

    def __init__(self, in_dim: int, out_dim: int, heads: int = 4):
        super().__init__()
        if out_dim % heads:
            raise ValueError("out_dim must be divisible by heads")
        self.heads = heads
        self.head_dim = out_dim // heads
        self.self_proj = nn.Linear(in_dim, out_dim)
        self.neighbor_proj = nn.Linear(in_dim, out_dim)
        self.attn_src = nn.Parameter(torch.empty(heads, self.head_dim))
        self.attn_dst = nn.Parameter(torch.empty(heads, self.head_dim))
        nn.init.xavier_uniform_(self.attn_src)
        nn.init.xavier_uniform_(self.attn_dst)
        self.leaky_relu = nn.LeakyReLU(0.2)

    def forward(self, node_state, edge_index, edge_weight=None):
        batch, nodes, _ = node_state.shape
        source, target = edge_index
        if source.numel() == 0:
            return self.self_proj(node_state)
        projected = self.neighbor_proj(node_state).view(batch, nodes, self.heads, self.head_dim)
        src_state = projected.index_select(1, source)
        dst_state = projected.index_select(1, target)
        logits = self.leaky_relu(
            (src_state * self.attn_src).sum(-1) + (dst_state * self.attn_dst).sum(-1)
        )
        scatter_index = target.view(1, -1, 1).expand(batch, -1, self.heads)
        segment_max = torch.full(
            (batch, nodes, self.heads), -torch.inf, dtype=logits.dtype, device=logits.device
        )
        segment_max.scatter_reduce_(1, scatter_index, logits, reduce="amax", include_self=True)
        weights = (logits - segment_max.gather(1, scatter_index)).exp()
        if edge_weight is not None:
            weights = weights * edge_weight.view(1, -1, 1).clamp_min(0.0)
        denominator = torch.zeros((batch, nodes, self.heads), dtype=logits.dtype, device=logits.device)
        denominator.scatter_add_(1, scatter_index, weights)
        alpha = weights / denominator.gather(1, scatter_index).clamp_min(1e-9)
        messages = src_state * alpha.unsqueeze(-1)
        aggregate = torch.zeros_like(projected)
        message_index = target.view(1, -1, 1, 1).expand(batch, -1, self.heads, self.head_dim)
        aggregate.scatter_add_(1, message_index, messages)
        return self.self_proj(node_state) + aggregate.reshape(batch, nodes, -1)


class HeteroTemporalKGModel(nn.Module):
    """Episode multitask model using relation context, graph attention and GRU history."""

    def __init__(self, numeric_dim: int, relation_cardinalities: list[int], temporal_dim: int = 6, hidden_dim: int = 64, heads: int = 4):
        super().__init__()
        self.relation_embeddings = nn.ModuleList([nn.Embedding(size, hidden_dim) for size in relation_cardinalities])
        self.numeric_encoder = nn.Sequential(nn.Linear(numeric_dim, hidden_dim), nn.ReLU(), nn.LayerNorm(hidden_dim))
        self.temporal = nn.GRU(temporal_dim, hidden_dim, batch_first=True)
        self.graph_layers = nn.ModuleList([SegmentGraphAttention(hidden_dim, hidden_dim, heads) for _ in range(2)])
        self.norms = nn.ModuleList([nn.LayerNorm(hidden_dim) for _ in range(2)])
        # Three modality nodes: episode numeric, KG relation context, raw temporal history.
        self.register_buffer("modality_edges", torch.tensor([[0, 1, 2, 0, 1, 2], [0, 1, 2, 1, 2, 0]], dtype=torch.long))
        self.fusion = nn.Sequential(nn.Linear(hidden_dim * 3, hidden_dim), nn.ReLU(), nn.Dropout(0.1))
        self.flexible_head = nn.Linear(hidden_dim, 1)
        self.dispatchable_head = nn.Linear(hidden_dim, 1)
        self.margin_head = nn.Linear(hidden_dim, 1)

    def forward(self, numeric, relations, temporal):
        numeric_state = self.numeric_encoder(numeric)
        relation_states = [embedding(relations[:, idx]) for idx, embedding in enumerate(self.relation_embeddings)]
        relation_state = torch.stack(relation_states, dim=1).mean(dim=1)
        temporal_output, _ = self.temporal(temporal)
        temporal_state = temporal_output[:, -1]
        state = torch.stack([numeric_state, relation_state, temporal_state], dim=1)
        for layer, norm in zip(self.graph_layers, self.norms):
            state = state + torch.relu(norm(layer(state, self.modality_edges)))
        fused = self.fusion(state.reshape(state.shape[0], -1))
        return {
            "flexible_logit": self.flexible_head(fused).squeeze(-1),
            "dispatchable_logit": self.dispatchable_head(fused).squeeze(-1),
            "margin": self.margin_head(fused).squeeze(-1),
            "embedding": fused,
        }


class MultiModalAutoEncoder(nn.Module):
    def __init__(self, input_dims: dict[str, int], latent_dim: int = 64):
        super().__init__()
        self.modalities = tuple(input_dims)
        self.encoders = nn.ModuleDict({
            name: nn.Sequential(nn.Linear(size, latent_dim), nn.ReLU(), nn.LayerNorm(latent_dim))
            for name, size in input_dims.items()
        })
        self.decoders = nn.ModuleDict({name: nn.Linear(latent_dim, size) for name, size in input_dims.items()})

    def forward(self, inputs: dict[str, torch.Tensor], masks: dict[str, torch.Tensor] | None = None):
        encoded, decoded = {}, {}
        for name in self.modalities:
            latent = self.encoders[name](inputs[name])
            if masks is not None:
                latent = latent * masks[name].view(-1, 1)
            encoded[name] = latent
            decoded[name] = self.decoders[name](latent)
        return encoded, decoded


class SpatioTemporalGNN(nn.Module):
    def __init__(self, dynamic_dim: int, static_dim: int, hidden_dim: int = 64, heads: int = 4, horizon: int = 3):
        super().__init__()
        self.horizon = horizon
        self.input_projection = nn.Linear(dynamic_dim + static_dim, hidden_dim)
        self.graph_layers = nn.ModuleList([SegmentGraphAttention(hidden_dim, hidden_dim, heads) for _ in range(2)])
        self.norms = nn.ModuleList([nn.LayerNorm(hidden_dim) for _ in range(2)])
        self.gru = nn.GRU(hidden_dim, hidden_dim, batch_first=True)
        self.head = nn.Sequential(nn.LayerNorm(hidden_dim), nn.Linear(hidden_dim, hidden_dim // 2), nn.ReLU(), nn.Linear(hidden_dim // 2, horizon))

    def forward(self, dynamic, static, edge_index, edge_weight=None):
        batch, window, nodes, _ = dynamic.shape
        static_expanded = static.view(1, 1, nodes, -1).expand(batch, window, nodes, -1)
        state = self.input_projection(torch.cat([dynamic, static_expanded], dim=-1)).reshape(batch * window, nodes, -1)
        for layer, norm in zip(self.graph_layers, self.norms):
            state = state + torch.relu(norm(layer(state, edge_index, edge_weight)))
        state = state.reshape(batch, window, nodes, -1).permute(0, 2, 1, 3).reshape(batch * nodes, window, -1)
        output, _ = self.gru(state)
        delta = self.head(output[:, -1]).view(batch, nodes, self.horizon)
        return dynamic[:, -1, :, 0].unsqueeze(-1) + delta


class LSTMBaseline(nn.Module):
    def __init__(self, dynamic_dim: int, static_dim: int, hidden_dim: int = 64, horizon: int = 3):
        super().__init__()
        self.horizon = horizon
        self.input_projection = nn.Linear(dynamic_dim + static_dim, hidden_dim)
        self.lstm = nn.LSTM(hidden_dim, hidden_dim, batch_first=True)
        self.head = nn.Linear(hidden_dim, horizon)

    def forward(self, dynamic, static, edge_index=None, edge_weight=None):
        batch, window, nodes, _ = dynamic.shape
        static_expanded = static.view(1, 1, nodes, -1).expand(batch, window, nodes, -1)
        state = self.input_projection(torch.cat([dynamic, static_expanded], dim=-1))
        state = state.permute(0, 2, 1, 3).reshape(batch * nodes, window, -1)
        output, _ = self.lstm(state)
        return self.head(output[:, -1]).view(batch, nodes, self.horizon)


class RecommendationRanker(nn.Module):
    def __init__(self, input_dim: int = 5, hidden_dim: int = 32):
        super().__init__()
        self.scorer = nn.Sequential(nn.Linear(input_dim, hidden_dim), nn.ReLU(), nn.Linear(hidden_dim, 1))

    def forward(self, candidates):
        return self.scorer(candidates).squeeze(-1)


def multitask_loss(outputs, batch, flexible_pos_weight=None, dispatchable_pos_weight=None):
    flex = nn.functional.binary_cross_entropy_with_logits(outputs["flexible_logit"], batch["flexible"], pos_weight=flexible_pos_weight)
    dispatch = nn.functional.binary_cross_entropy_with_logits(outputs["dispatchable_logit"], batch["dispatchable"], pos_weight=dispatchable_pos_weight)
    margin = nn.functional.mse_loss(outputs["margin"], batch["margin"])
    return flex + 0.5 * dispatch + 0.2 * margin


def change_weighted_loss(prediction, target, base, mask=None, beta: float = 4.0, trend_weight: float = 0.3):
    element = nn.functional.smooth_l1_loss(prediction, target, reduction="none")
    weighted = element * (1.0 + beta * (target - base).abs())
    if mask is None:
        main = weighted.mean()
    else:
        main = (weighted * mask).sum() / mask.sum().clamp_min(1.0)
    pred_diff = torch.diff(torch.cat([base, prediction], dim=-1), dim=-1)
    true_diff = torch.diff(torch.cat([base, target], dim=-1), dim=-1)
    trend = (pred_diff - true_diff) ** 2
    if mask is not None:
        trend = (trend * mask).sum() / mask.sum().clamp_min(1.0)
    else:
        trend = trend.mean()
    return main + trend_weight * trend
