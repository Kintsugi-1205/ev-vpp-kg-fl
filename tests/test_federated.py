import torch

from vpp_kg.federation.secure_aggregation import SecureAggregator


def test_secure_aggregation_and_dropout_recovery():
    aggregator = SecureAggregator(["charging", "grid", "carbon"], seed=11)
    first = aggregator.mask_update("charging", 0, {"delta": torch.ones(2)}, 1)
    second = aggregator.mask_update("grid", 0, {"delta": torch.full((2,), 3.0)}, 1)
    result = aggregator.aggregate([first, second], 0)
    assert torch.allclose(result["delta"], torch.tensor([2.0, 2.0]), atol=1e-5)
