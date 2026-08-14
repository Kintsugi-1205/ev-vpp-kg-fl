import numpy as np
import torch

from vpp_kg.adapters import build_party_feature_blocks
from vpp_kg.data.stgnn import split_window_starts
from vpp_kg.federation.protocol import run_vfl_training


def test_temporal_split_has_horizon_gap_and_no_overlap():
    window, horizon = 12, 3
    splits = split_window_starts(240, window, horizon, stride=2)
    assert max(splits["train"]) + window + horizon <= min(splits["validation"])
    assert max(splits["validation"]) + window + horizon <= min(splits["test"])


def test_vfl_training_updates_private_adapters_without_raw_egress():
    torch.manual_seed(3)
    x = torch.randn(8, 4, 3, 6)
    target = torch.randn(8, 2, 3)
    names = ["occupancy", "price", "volume", "duration", "time_sin", "time_cos"]
    train = build_party_feature_blocks(x, names, [f"sample|{index}" for index in range(8)])
    result = run_vfl_training(train, target, hidden_dim=8, rounds=2, seed=3)
    assert result["training_mode"] == "end_to_end_local_simulation"
    assert result["raw_features_egress"] == 0
    assert result["metrics"]["train"]["mae"] >= 0
    assert result["audit"][-1]["epsilon_spent"] <= 8.0
