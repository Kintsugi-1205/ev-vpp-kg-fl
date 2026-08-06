from __future__ import annotations

import torch

from ev_vpp.kg.models import HeteroTemporalKGModel, MultiModalAutoEncoder, SegmentGraphAttention, SpatioTemporalGNN


def test_segment_attention_is_finite_with_disconnected_targets():
    layer = SegmentGraphAttention(8, 8, heads=2)
    state = torch.randn(2, 4, 8)
    edges = torch.tensor([[0, 1, 2], [1, 1, 3]])
    output = layer(state, edges)
    assert output.shape == state.shape
    assert torch.isfinite(output).all()


def test_segment_attention_handles_single_node_and_empty_edges():
    layer = SegmentGraphAttention(8, 8, heads=2)
    state = torch.randn(2, 1, 8)
    output = layer(state, torch.empty((2, 0), dtype=torch.long))
    assert output.shape == state.shape
    assert torch.isfinite(output).all()


def test_flexibility_model_output_contract():
    model = HeteroTemporalKGModel(15, [5, 6, 4, 4, 5, 3], temporal_dim=6)
    result = model(torch.randn(3, 15), torch.zeros(3, 6, dtype=torch.long), torch.randn(3, 12, 6))
    assert set(result) == {"flexible_logit", "dispatchable_logit", "margin", "embedding"}
    assert result["embedding"].shape == (3, 64)


def test_spatiotemporal_model_multistep_shape():
    model = SpatioTemporalGNN(dynamic_dim=6, static_dim=5, hidden_dim=16, heads=4, horizon=3)
    dynamic = torch.randn(2, 12, 4, 6)
    static = torch.randn(4, 5)
    edges = torch.tensor([[0, 1, 2, 3], [0, 1, 2, 3]])
    output = model(dynamic, static, edges)
    assert output.shape == (2, 4, 3)


def test_multimodal_missing_mask_and_checkpoint_reload(tmp_path):
    model = MultiModalAutoEncoder({"event": 3, "carbon": 2}, latent_dim=8)
    inputs = {"event": torch.randn(4, 3), "carbon": torch.randn(4, 2)}
    masks = {"event": torch.tensor([1, 1, 0, 1]), "carbon": torch.tensor([1, 0, 1, 1])}
    encoded, decoded = model(inputs, masks)
    assert torch.count_nonzero(encoded["event"][2]) == 0
    assert decoded["carbon"].shape == inputs["carbon"].shape

    checkpoint = tmp_path / "model.pt"
    torch.save(model.state_dict(), checkpoint)
    restored = MultiModalAutoEncoder({"event": 3, "carbon": 2}, latent_dim=8)
    restored.load_state_dict(torch.load(checkpoint, weights_only=True))
    for key, value in model.state_dict().items():
        assert torch.equal(value, restored.state_dict()[key])
