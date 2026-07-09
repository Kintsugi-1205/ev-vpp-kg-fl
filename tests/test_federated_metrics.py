from __future__ import annotations

import numpy as np
import torch

from ev_vpp.learning.aggregation import client_weight, state_dict_weighted_average
from ev_vpp.learning.metrics import metrics_from_arrays, search_threshold


def test_metrics_include_pr_auc_and_threshold_search():
    labels = np.array([0, 0, 1, 1])
    probs = np.array([0.1, 0.2, 0.35, 0.8])
    metrics = metrics_from_arrays(labels, probs, labels, probs, np.array([0, 1, 2, 3]), np.array([0, 1, 2, 3]))
    threshold = search_threshold(labels, probs, metric="recall")

    assert "recall" in metrics
    assert "f1" in metrics
    assert "pr_auc" in metrics
    assert threshold.threshold < 0.5


def test_aggregation_strategies():
    assert client_weight(strategy="sample", sample_count=10, positive_count=2) == 10
    assert client_weight(strategy="uniform", sample_count=10, positive_count=2) == 1
    assert client_weight(strategy="positive", sample_count=10, positive_count=2, positive_lambda=5) == 20

    averaged = state_dict_weighted_average(
        [
            ({"w": torch.tensor([1.0])}, 1.0),
            ({"w": torch.tensor([3.0])}, 3.0),
        ]
    )
    assert torch.allclose(averaged["w"], torch.tensor([2.5]))
