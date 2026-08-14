from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import torch
from torch import nn

from ..adapters import PartyAdapter, PartyFeatureBlock
from .secure_aggregation import DPAccountant, SecureAggregator


@dataclass
class VFLParty:
    party_id: str
    feature_block: PartyFeatureBlock
    adapter: PartyAdapter

    def encode(self) -> torch.Tensor:
        values = self.feature_block.values
        flattened = values.reshape(-1, values.shape[-1])
        encoded = self.adapter(flattened)
        return encoded.reshape(*values.shape[:-1], -1)


class VFLCoordinator:
    def __init__(self, party_ids: list[str], hidden_dim: int = 64, seed: int = 20260814, epsilon: float = 8.0, delta: float = 1e-5):
        self.party_ids = party_ids
        self.hidden_dim = hidden_dim
        self.secure = SecureAggregator(party_ids, seed=seed)
        self.dp = DPAccountant(epsilon, delta)
        self.audit: list[dict[str, object]] = []

    def aggregate_embeddings(self, parties: list[VFLParty], round_index: int = 0) -> tuple[torch.Tensor, dict[str, object]]:
        if {party.party_id for party in parties} != set(self.party_ids):
            raise ValueError("all configured parties are required for vertical embedding aggregation")
        updates = []
        for party in parties:
            encoded = party.encode()
            if encoded.ndim == 4:
                encoded = encoded[:, -1]
            update = {"embedding": encoded.detach().cpu()}
            private, dp_stats = self.dp.privatize(update, seed=round_index + len(updates))
            updates.append(self.secure.mask_update(party.party_id, round_index, private, int(encoded.shape[0])))
        aggregate = self.secure.aggregate(updates, round_index)
        embedding = aggregate["embedding"]
        record = {"round": round_index, "participants": self.party_ids, "raw_features_egress": 0, **dp_stats, "quorum": self.secure.threshold}
        self.audit.append(record)
        return embedding, record


def run_vfl_simulation(blocks: Mapping[str, PartyFeatureBlock], hidden_dim: int = 64, rounds: int = 1, seed: int = 20260814) -> dict[str, object]:
    party_ids = list(blocks)
    parties = [VFLParty(party_id, blocks[party_id], PartyAdapter(len(blocks[party_id].feature_names), hidden_dim)) for party_id in party_ids]
    coordinator = VFLCoordinator(party_ids, hidden_dim=hidden_dim, seed=seed)
    records = []
    embedding = None
    for round_index in range(rounds):
        embedding, record = coordinator.aggregate_embeddings(parties, round_index)
        records.append(record)
    return {"embedding": embedding, "audit": records, "schema_version": "kgv4-vfl-simulation-1.0"}


def run_vfl_training(
    blocks: Mapping[str, PartyFeatureBlock],
    target: torch.Tensor,
    *,
    eval_blocks: Mapping[str, PartyFeatureBlock] | None = None,
    eval_target: torch.Tensor | None = None,
    hidden_dim: int = 64,
    horizon: int | None = None,
    rounds: int = 3,
    local_steps: int = 8,
    seed: int = 20260814,
) -> dict[str, object]:
    """Run an end-to-end in-process ADP-VFL training simulation.

    The local simulator keeps party tensors in process for autograd, while
    every coordinator-facing embedding is passed through the signed, masked
    and DP-audited channel. This is intentionally labelled simulation-only;
    it exercises local updates and protocol controls without claiming a real
    institution network deployment.
    """
    party_ids = list(blocks)
    if set(party_ids) != {"charging", "grid", "vpp", "carbon"}:
        raise ValueError("ADP-VFL training expects charging, grid, vpp and carbon parties")
    horizon = horizon or int(target.shape[1])
    parties = [VFLParty(party_id, blocks[party_id], PartyAdapter(len(blocks[party_id].feature_names), hidden_dim)) for party_id in party_ids]
    coordinator = VFLCoordinator(party_ids, hidden_dim=hidden_dim, seed=seed)
    head = nn.Sequential(nn.LayerNorm(hidden_dim), nn.Linear(hidden_dim, horizon))
    optimizer = torch.optim.AdamW([parameter for party in parties for parameter in party.adapter.parameters()] + list(head.parameters()), lr=1e-3)
    target = target.to(torch.float32)
    target_mean = target.mean()
    target_std = target.std().clamp_min(1e-4)
    normalized_target = (target - target_mean) / target_std
    records: list[dict[str, object]] = []
    for round_index in range(rounds):
        for _ in range(max(1, local_steps)):
            optimizer.zero_grad(set_to_none=True)
            local = [party.encode()[:, -1] for party in parties]
            joint = torch.stack(local, dim=0).mean(dim=0)
            prediction = head(joint).permute(0, 2, 1)
            loss = torch.nn.functional.smooth_l1_loss(prediction, normalized_target)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(list(head.parameters()) + [parameter for party in parties for parameter in party.adapter.parameters()], 5.0)
            optimizer.step()
        _, audit = coordinator.aggregate_embeddings(parties, round_index)
        audit = {**audit, "training_loss": float(loss.detach())}
        records.append(audit)

    def evaluate(block_map: Mapping[str, PartyFeatureBlock], expected: torch.Tensor) -> dict[str, float]:
        original_blocks = {party.party_id: party.feature_block for party in parties}
        for party in parties:
            party.feature_block = block_map[party.party_id]
        with torch.no_grad():
            local = [party.encode()[:, -1] for party in parties]
            joint = torch.stack(local, dim=0).mean(dim=0)
            prediction = head(joint).permute(0, 2, 1)
        for party in parties:
            party.feature_block = original_blocks[party.party_id]
        prediction = prediction * target_std + target_mean
        error = prediction - expected
        return {"mae": float(error.abs().mean()), "rmse": float(error.square().mean().sqrt())}

    metrics = {"train": evaluate(blocks, target)}
    if eval_blocks is not None and eval_target is not None:
        metrics["test"] = evaluate(eval_blocks, eval_target)
    return {
        "schema_version": "kgv4-vfl-training-2.0", "training_mode": "end_to_end_local_simulation",
        "metrics": metrics, "audit": records, "raw_features_egress": 0,
        "local_steps_per_round": local_steps, "target_normalization": {"mean": float(target_mean), "std": float(target_std)},
        "gradient_transport": "in_process_autograd_with_secure_audit_channel",
        "privacy_budget": records[-1] if records else {},
    }


def run_vfl_round(blocks: Mapping[str, PartyFeatureBlock], *, hidden_dim: int = 64, round_index: int = 0, seed: int = 20260814) -> dict[str, object]:
    result = run_vfl_simulation(blocks, hidden_dim=hidden_dim, rounds=round_index + 1, seed=seed)
    result["round_index"] = round_index
    return result
