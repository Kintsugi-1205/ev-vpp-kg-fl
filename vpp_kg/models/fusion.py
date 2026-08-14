from __future__ import annotations

from typing import Any

import torch
from torch import nn

from ..contracts import GraphArtifact, ModelOutput, ModelSpec
from ..graph import graph_artifact_from_tensor_graph
from .graph_backends import GraphEncoderBase, build_graph_encoder, parameter_schema_hash
from .layers import RelationAdapter
from .stgnn import SpatioTemporalGNN


class KGv4Model(nn.Module):
    """KG-GNN + spatial GNN + causal Transformer with a stable model contract."""

    def __init__(
        self,
        node_count: int,
        relation_count: int,
        input_dim: int,
        station_node_ids: list[int],
        *,
        hidden_dim: int = 64,
        horizon: int = 6,
        node_feature_dim: int = 0,
        adapter_bottleneck: int | None = None,
        dropout: float = 0.1,
        use_kg_context: bool = True,
        use_adapters: bool = True,
        graph_backend: str = "rgcn",
        graph_hidden_dim: int | None = None,
        canonical_dim: int | None = None,
        temporal_heads: int = 4,
        temporal_layers: int = 2,
        temporal_causal: bool = True,
    ):
        super().__init__()
        self.hidden_dim = hidden_dim
        self.horizon = horizon
        self.station_node_ids = list(station_node_ids)
        self.use_kg_context = use_kg_context
        self.use_adapters = use_adapters
        self.graph_backend = graph_backend
        self.canonical_dim = canonical_dim or hidden_dim
        self.graph_encoder: GraphEncoderBase = build_graph_encoder(
            graph_backend,
            node_count=node_count,
            relation_count=relation_count,
            feature_dim=node_feature_dim,
            hidden_dim=graph_hidden_dim or hidden_dim,
            canonical_dim=self.canonical_dim,
        )
        self.kg_projection = nn.Linear(self.canonical_dim, hidden_dim)
        self.stgnn = SpatioTemporalGNN(
            input_dim,
            hidden_dim,
            horizon,
            dropout=dropout,
            adapter_bottleneck=adapter_bottleneck,
            use_adapter=use_adapters,
            temporal_heads=temporal_heads,
            temporal_layers=temporal_layers,
            temporal_causal=temporal_causal,
        )
        self.relation_adapter = RelationAdapter(hidden_dim, bottleneck=adapter_bottleneck or max(8, hidden_dim // 4))
        self.business_head = nn.Sequential(nn.LayerNorm(hidden_dim), nn.Linear(hidden_dim, 4))
        self._model_version = f"kgv4-{graph_backend}-transformer-unbound"

    @property
    def kg_encoder(self) -> GraphEncoderBase:
        """Compatibility name; callers receive the backend, not a fixed RGCN."""
        return self.graph_encoder

    def _artifact(self, graph: GraphArtifact | dict[str, Any]) -> GraphArtifact:
        if isinstance(graph, GraphArtifact):
            return graph
        if isinstance(graph.get("artifact"), GraphArtifact):
            return graph["artifact"]
        return graph_artifact_from_tensor_graph(graph)

    def encode_kg_embedding(self, graph: GraphArtifact | dict[str, Any]):
        artifact = self._artifact(graph)
        return self.graph_encoder.encode(artifact, canonical_dim=self.canonical_dim)

    def encode_kg(self, graph: GraphArtifact | dict[str, Any]) -> torch.Tensor:
        embedding = self.encode_kg_embedding(graph)
        return self.kg_projection(embedding.values)

    def model_spec(self, graph_artifact_sha256: str) -> ModelSpec:
        parameter_hash = parameter_schema_hash(self)
        model_version = f"kgv4-{self.graph_backend}-transformer-{graph_artifact_sha256[:12]}-{parameter_hash[:12]}"
        self._model_version = model_version
        return ModelSpec(
            schema_version="kgv4-model-spec-1.0",
            model_version=model_version,
            graph_backend=self.graph_backend,
            temporal_backend="transformer",
            canonical_dim=self.canonical_dim,
            graph_artifact_sha256=graph_artifact_sha256,
            task_heads=("load", "flexibility", "uncertainty", "business"),
            parameter_schema_sha256=parameter_hash,
        )

    def forward(
        self,
        x: torch.Tensor,
        graph: GraphArtifact | dict[str, Any],
        edge_index: torch.Tensor,
        edge_weight: torch.Tensor | None = None,
    ) -> ModelOutput:
        artifact = self._artifact(graph)
        if self.use_kg_context:
            embedding = self.graph_encoder.encode(artifact, canonical_dim=self.canonical_dim)
            kg_state = self.kg_projection(embedding.values)
            station_ids = torch.as_tensor(self.station_node_ids, dtype=torch.long, device=kg_state.device)
            context = kg_state.index_select(0, station_ids)
        else:
            kg_state = torch.zeros((len(artifact.node_ids), self.hidden_dim), device=x.device, dtype=x.dtype)
            context = None
        outputs = self.stgnn(x, edge_index, edge_weight, context)
        return ModelOutput(
            load=outputs["load"],
            flexibility=outputs["flexibility"],
            uncertainty=outputs["uncertainty"],
            business=self.business_head(outputs["hidden"]),
            model_version=self._model_version,
            hidden=outputs["hidden"],
            kg_state=kg_state,
        )

    def relation_scores(
        self,
        graph_state: torch.Tensor,
        heads: torch.Tensor,
        candidates: torch.Tensor,
        support_heads: torch.Tensor,
        support_tails: torch.Tensor,
    ) -> torch.Tensor:
        relation = self.relation_adapter.prototype(graph_state, support_heads, support_tails)
        return self.relation_adapter.score(graph_state, heads, candidates, relation)

    def set_train_mode(self, mode: str = "adapter_only") -> None:
        if mode not in {"full", "adapter_only", "relation_adapter_only", "no_adapter"}:
            raise ValueError("mode must be full, adapter_only, relation_adapter_only or no_adapter")
        for parameter in self.parameters():
            parameter.requires_grad = mode == "full"
        if mode in {"adapter_only", "relation_adapter_only"}:
            for module in [self.stgnn.station_adapter, self.relation_adapter]:
                for parameter in module.parameters():
                    parameter.requires_grad = True
        if mode == "adapter_only":
            for module in [self.stgnn.forecast_head, self.stgnn.flexibility_head, self.stgnn.uncertainty_head, self.stgnn.context_fusion, self.business_head]:
                for parameter in module.parameters():
                    parameter.requires_grad = True
        if mode == "no_adapter":
            for module in [self.stgnn.station_adapter, self.relation_adapter, self.stgnn.context_fusion]:
                for parameter in module.parameters():
                    parameter.requires_grad = False

    def trainable_parameter_names(self) -> list[str]:
        return [name for name, value in self.named_parameters() if value.requires_grad]
