"""Federated aggregation strategies."""

from __future__ import annotations

from typing import Mapping

import torch


def client_weight(
    *,
    strategy: str,
    sample_count: int,
    positive_count: int = 0,
    positive_lambda: float = 5.0,
) -> float:
    if strategy == "sample":
        return float(sample_count)
    if strategy == "uniform":
        return 1.0
    if strategy == "positive":
        return float(sample_count + positive_lambda * positive_count)
    raise ValueError(f"unknown aggregation strategy: {strategy}")


def state_dict_weighted_average(
    weighted_states: list[tuple[Mapping[str, torch.Tensor], float]]
) -> dict[str, torch.Tensor]:
    total_weight = sum(float(weight) for _, weight in weighted_states)
    if total_weight <= 0:
        raise ValueError("total client weight must be positive")

    first_state = weighted_states[0][0]
    return {
        key: sum(state[key].detach().cpu() * (float(weight) / total_weight) for state, weight in weighted_states)
        for key in first_state
    }
