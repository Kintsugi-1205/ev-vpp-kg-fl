from __future__ import annotations

from dataclasses import dataclass

import torch
from torch import nn

from .contracts import PartyManifest
from .models.layers import BottleneckAdapter


class PartyAdapter(nn.Module):
    def __init__(self, input_dim: int, hidden_dim: int = 64):
        super().__init__()
        self.encoder = nn.Sequential(nn.Linear(input_dim, hidden_dim), nn.LayerNorm(hidden_dim), nn.GELU())
        self.adapter = BottleneckAdapter(hidden_dim)

    def forward(self, value: torch.Tensor) -> torch.Tensor:
        return self.adapter(self.encoder(value))


@dataclass
class PartyFeatureBlock:
    party_id: str
    feature_names: list[str]
    values: torch.Tensor
    manifest: PartyManifest


def build_party_feature_blocks(x: torch.Tensor, feature_names: list[str], sample_keys: list[str]) -> dict[str, PartyFeatureBlock]:
    groups = {
        "charging": ["occupancy", "volume", "duration"],
        "grid": ["price"],
        "vpp": ["time_sin"],
        "carbon": ["time_cos"],
    }
    blocks: dict[str, PartyFeatureBlock] = {}
    for party_id, requested in groups.items():
        selected = [feature_names.index(name) for name in requested if name in feature_names]
        if not selected:
            selected = [0]
        values = x[..., selected]
        expanded_keys = tuple(key for key in sample_keys for _ in range(x.shape[2]))
        manifest = PartyManifest(party_id, tuple(feature_names[index] for index in selected), expanded_keys)
        blocks[party_id] = PartyFeatureBlock(party_id, list(manifest.feature_names), values, manifest)
    return blocks
