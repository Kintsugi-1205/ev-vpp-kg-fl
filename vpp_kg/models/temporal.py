"""Causal Transformer temporal encoder used by KGv4."""

from __future__ import annotations

import math
from typing import Protocol

import torch
from torch import nn


class TemporalEncoder(Protocol):
    backend_id: str

    def forward(
        self,
        sequence: torch.Tensor,
        *,
        attention_mask: torch.Tensor | None = None,
        padding_mask: torch.Tensor | None = None,
    ) -> torch.Tensor: ...


class SinusoidalPositionEncoding(nn.Module):
    def __init__(self, hidden_dim: int, max_length: int = 4096):
        super().__init__()
        if hidden_dim <= 0:
            raise ValueError("hidden_dim must be positive")
        position = torch.arange(max_length, dtype=torch.float32).view(-1, 1)
        div = torch.exp(torch.arange(0, hidden_dim, 2, dtype=torch.float32) * (-math.log(10000.0) / hidden_dim))
        encoding = torch.zeros(max_length, hidden_dim, dtype=torch.float32)
        encoding[:, 0::2] = torch.sin(position * div)
        encoding[:, 1::2] = torch.cos(position * div[: encoding[:, 1::2].shape[1]])
        self.register_buffer("encoding", encoding.unsqueeze(0), persistent=False)

    def forward(self, value: torch.Tensor) -> torch.Tensor:
        if value.shape[1] > self.encoding.shape[1]:
            raise ValueError("sequence is longer than positional encoding capacity")
        return value + self.encoding[:, : value.shape[1]].to(value.device, value.dtype)


class TemporalTransformer(nn.Module):
    backend_id = "transformer"

    def __init__(self, input_dim: int, hidden_dim: int = 64, heads: int = 4, layers: int = 2, dropout: float = 0.1):
        super().__init__()
        if hidden_dim % heads != 0:
            raise ValueError("hidden_dim must be divisible by heads")
        self.input_projection = nn.Linear(input_dim, hidden_dim) if input_dim != hidden_dim else nn.Identity()
        encoder_layer = nn.TransformerEncoderLayer(
            d_model=hidden_dim,
            nhead=heads,
            dim_feedforward=hidden_dim * 4,
            dropout=dropout,
            activation="gelu",
            batch_first=True,
            norm_first=False,
        )
        self.position = SinusoidalPositionEncoding(hidden_dim)
        self.encoder = nn.TransformerEncoder(encoder_layer, num_layers=layers, norm=nn.LayerNorm(hidden_dim))
        self.hidden_dim = hidden_dim
        self.layers = layers
        self.heads = heads

    @staticmethod
    def causal_mask(length: int, *, device: torch.device) -> torch.Tensor:
        # Boolean masks avoid mixing a float attention mask with a boolean
        # padding mask in PyTorch's Transformer implementation.
        return torch.triu(torch.ones((length, length), dtype=torch.bool, device=device), diagonal=1)

    def forward(
        self,
        sequence: torch.Tensor,
        *,
        attention_mask: torch.Tensor | None = None,
        padding_mask: torch.Tensor | None = None,
        causal: bool = True,
    ) -> torch.Tensor:
        if sequence.ndim != 3:
            raise ValueError("sequence must have shape [B, T, F]")
        value = self.position(self.input_projection(sequence))
        mask = attention_mask
        if causal:
            causal_mask = self.causal_mask(value.shape[1], device=value.device)
            if mask is None:
                mask = causal_mask
            elif mask.dtype == torch.bool:
                mask = mask | causal_mask
            else:
                mask = mask + causal_mask.to(mask.dtype).masked_fill(causal_mask, float("-inf"))
        return self.encoder(value, mask=mask, src_key_padding_mask=padding_mask)
