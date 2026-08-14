import dataclasses

import pytest
import torch

from vpp_kg.contracts import GraphArtifact, ModelSpec, stable_private_identifier
from vpp_kg.federation.contracts import FederatedUpdate
from vpp_kg.federation.contracts import LocalBatch, state_schema_hash
from vpp_kg.federation.model_adapter import TorchFederatedModelAdapter
from vpp_kg.federation.rounds import FederationCoordinator
from vpp_kg.federation.secure_aggregation import SecureAggregator
from vpp_kg.models.graph_backends import build_graph_encoder
from vpp_kg.models.temporal import TemporalTransformer


def _artifact() -> GraphArtifact:
    return GraphArtifact(
        schema_version="kgv4-graph-artifact-1.0",
        artifact_id="test-graph",
        graph_version="test-v1",
        node_ids=("station-a", "station-b", "grid-a", "vpp-a"),
        node_types=("STATION", "STATION", "GRID", "VPP"),
        edge_index=torch.tensor([[0, 1, 2, 3], [1, 0, 3, 2]], dtype=torch.long),
        edge_type=torch.tensor([0, 0, 1, 1], dtype=torch.long),
        edge_weight=torch.ones(4),
        relation_types=("CONNECTED", "SUPPORTS"),
        node_features=torch.randn(4, 3),
        feature_manifest={"feature_names": ["load", "capacity", "carbon_factor"]},
        source_hashes={"test": "a" * 64},
        privacy_manifest={"raw_feature_egress": False, "redaction_status": "passed"},
    )


def test_private_identifier_is_keyed_and_not_accepted_raw():
    assert stable_private_identifier("VIN-123", b"test-key") == stable_private_identifier("VIN-123", b"test-key")
    assert stable_private_identifier("VIN-123", b"test-key") != stable_private_identifier("VIN-123", b"other-key")
    with pytest.raises(ValueError, match="private identifiers"):
        GraphArtifact(
            schema_version="kgv4-graph-artifact-1.0",
            artifact_id="private-test",
            graph_version="v1",
            node_ids=("vehicle_VIN-123",),
            node_types=("VEHICLE",),
            edge_index=torch.empty((2, 0), dtype=torch.long),
            edge_type=torch.empty((0,), dtype=torch.long),
            edge_weight=torch.empty((0,)),
            relation_types=("CONNECTED",),
            node_features=torch.zeros(1, 1),
            source_hashes={"test": "a" * 64},
            privacy_manifest={"raw_feature_egress": False, "redaction_status": "passed"},
        )


@pytest.mark.parametrize("backend", ["rgcn", "gat", "graphsage"])
def test_graph_encoder_backends_share_canonical_contract(backend: str):
    artifact = _artifact()
    encoder = build_graph_encoder(
        backend,
        node_count=4,
        relation_count=2,
        feature_dim=3,
        hidden_dim=5,
        canonical_dim=4,
    )
    with torch.no_grad():
        embedding = encoder.encode(artifact, canonical_dim=4)
    assert embedding.values.shape == (4, 4)
    assert embedding.node_ids == artifact.node_ids
    assert embedding.backend_id == backend
    assert embedding.graph_artifact_sha256 == artifact.content_sha256
    assert torch.isfinite(embedding.values).all()


def test_temporal_transformer_is_causal_and_mask_aware():
    encoder = TemporalTransformer(input_dim=3, hidden_dim=4, heads=2, layers=1, dropout=0.0).eval()
    sequence = torch.randn(1, 4, 3)
    changed_future = sequence.clone()
    changed_future[:, 1:] += 100.0
    with torch.no_grad():
        first = encoder(sequence)
        second = encoder(changed_future)
    assert first.shape == (1, 4, 4)
    assert torch.allclose(first[:, 0], second[:, 0], atol=1e-5)
    padded = encoder(sequence, padding_mask=torch.tensor([[False, False, True, True]]))
    assert padded.shape == (1, 4, 4)
    assert torch.isfinite(padded).all()


def test_federated_update_rejects_payload_tampering():
    update = FederatedUpdate.create(
        task_id="task",
        round_id="round-1",
        participant_id="charging",
        model_version="model-v1",
        graph_artifact_sha256="a" * 64,
        sample_count=2,
        payload={"weight": torch.ones(2)},
    )
    tampered = dataclasses.replace(update, payload={"weight": torch.zeros(2)})
    with pytest.raises(ValueError, match="payload hash"):
        tampered.validate()


def test_model_adapter_exposes_architecture_neutral_update():
    class TinyModel(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.weight = torch.nn.Parameter(torch.zeros(2, 1))

        def forward(self, x, graph, edge_index, edge_weight=None):
            return {"load": x @ self.weight}

    model = TinyModel()
    spec = ModelSpec(
        schema_version="kgv4-model-spec-1.0",
        model_version="kgv4-test-model",
        graph_backend="rgcn",
        temporal_backend="transformer",
        canonical_dim=4,
        graph_artifact_sha256="d" * 64,
        task_heads=("load",),
        parameter_schema_sha256=state_schema_hash({"weight": model.weight.detach()}),
    )
    adapter = TorchFederatedModelAdapter(model, spec, torch.optim.SGD(model.parameters(), lr=0.1))
    batch = LocalBatch(
        x=torch.ones(3, 2),
        target=torch.ones(3, 1),
        graph=None,
        edge_index=torch.empty((2, 0), dtype=torch.long),
    )
    result = adapter.train_local(batch, local_steps=1)
    update = adapter.build_update(task_id="task", round_id="round", participant_id="party", sample_count=3)
    assert result.steps == 1
    assert update.model_version == spec.model_version
    assert set(update.payload) == {"weight"}


def test_coordinator_commits_only_after_quorum_and_binds_model_identity(tmp_path):
    party_ids = ["charging", "grid", "vpp"]
    local_secure = SecureAggregator(party_ids, threshold=2, seed=19)
    coordinator = FederationCoordinator(threshold=2, seed=19, state_path=tmp_path / "rounds")
    for party_id in party_ids:
        coordinator.register_party(party_id, signing_public_key=local_secure.public_key_hex(party_id))
    spec = ModelSpec(
        schema_version="kgv4-model-spec-1.0",
        model_version="kgv4-rgcn-transformer-test",
        graph_backend="rgcn",
        temporal_backend="transformer",
        canonical_dim=4,
        graph_artifact_sha256="b" * 64,
        task_heads=("load",),
        parameter_schema_sha256="c" * 64,
    )
    round_state = coordinator.start_round(
        task_id="task",
        round_id="round-1",
        round_index=0,
        spec=spec,
        party_ids=party_ids,
        base_state={"weight": torch.zeros(2)},
    )
    messages = []
    for party_id, value in (("charging", 1.0), ("grid", 3.0)):
        update = FederatedUpdate.create(
            task_id="task",
            round_id="round-1",
            participant_id=party_id,
            model_version=spec.model_version,
            graph_artifact_sha256=spec.graph_artifact_sha256,
            sample_count=1,
            payload={"weight": torch.full((2,), value)},
        )
        messages.append(local_secure.mask_update(
            party_id,
            0,
            update.payload,
            1,
            task_id="task",
            round_id="round-1",
            model_version=spec.model_version,
            graph_artifact_sha256=spec.graph_artifact_sha256,
            payload_sha256=update.payload_sha256,
        ))
    for message in messages:
        coordinator.upload(message)
    result = coordinator.commit("round-1")
    assert result["status"]["state"] == "committed"
    assert torch.allclose(result["state"]["weight"], torch.full((2,), 2.0), atol=1e-5)
    assert round_state.state == "committed"
    assert '"state": "committed"' in (tmp_path / "rounds" / "round-1.json").read_text(encoding="utf-8")

    with pytest.raises(RuntimeError, match="round is not open"):
        coordinator.commit("round-1")
