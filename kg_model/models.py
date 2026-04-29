"""PyTorch models for EV-VPP KG learning."""

from __future__ import annotations

import torch
from torch import nn


class EpisodeKGModel(nn.Module):
    """Small heterogeneous KG model using relation-neighbor embeddings.

    The model is intentionally dependency-light and does not require PyG/DGL.
    It consumes numeric Episode attributes plus categorical neighbor IDs
    extracted from KG edges.
    """

    def __init__(
        self,
        numeric_dim: int,
        relation_cardinalities: list[int],
        embedding_dim: int = 8,
        hidden_dim: int = 64,
        dropout: float = 0.1,
    ):
        super().__init__()
        self.embeddings = nn.ModuleList(
            [nn.Embedding(cardinality, embedding_dim) for cardinality in relation_cardinalities]
        )
        input_dim = numeric_dim + embedding_dim * len(relation_cardinalities)
        self.encoder = nn.Sequential(
            nn.Linear(input_dim, hidden_dim),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(),
        )
        self.flexible_head = nn.Linear(hidden_dim, 1)
        self.dispatchable_head = nn.Linear(hidden_dim, 1)
        self.margin_head = nn.Linear(hidden_dim, 1)

    def forward(self, numeric: torch.Tensor, relations: torch.Tensor) -> dict[str, torch.Tensor]:
        embeds = [
            embedding(relations[:, relation_idx])
            for relation_idx, embedding in enumerate(self.embeddings)
        ]
        x = torch.cat([numeric, *embeds], dim=1)
        h = self.encoder(x)
        return {
            "flexible_logit": self.flexible_head(h).squeeze(1),
            "dispatchable_logit": self.dispatchable_head(h).squeeze(1),
            "margin": self.margin_head(h).squeeze(1),
            "embedding": h,
        }


def multitask_loss(
    outputs: dict[str, torch.Tensor],
    batch: dict[str, torch.Tensor],
    dispatch_weight: float = 0.5,
    margin_weight: float = 0.2,
) -> torch.Tensor:
    bce = nn.BCEWithLogitsLoss()
    mse = nn.MSELoss()
    return (
        bce(outputs["flexible_logit"], batch["flexible"])
        + dispatch_weight * bce(outputs["dispatchable_logit"], batch["dispatchable"])
        + margin_weight * mse(outputs["margin"], batch["margin"])
    )

