"""Torch implementation of the model/federation boundary."""

from __future__ import annotations

from typing import Callable, Mapping

import torch
from torch import nn

from ..contracts import ModelSpec
from ..training.losses import multitask_loss
from .contracts import FederatedUpdate, LocalBatch, LocalTrainResult, state_schema_hash


class TorchFederatedModelAdapter:
    def __init__(
        self,
        model: nn.Module,
        spec: ModelSpec,
        optimizer: torch.optim.Optimizer,
        *,
        loss_fn: Callable[[dict[str, torch.Tensor], torch.Tensor], torch.Tensor] | None = None,
    ):
        self.model = model
        self.spec = spec
        self.optimizer = optimizer
        self.loss_fn = loss_fn
        self._round_base: dict[str, torch.Tensor] | None = None
        current = self._parameter_state()
        if state_schema_hash(current) != spec.parameter_schema_sha256:
            raise ValueError("model parameter schema does not match ModelSpec")

    def _parameter_state(self) -> dict[str, torch.Tensor]:
        return {name: parameter.detach().clone() for name, parameter in self.model.named_parameters()}

    def model_spec(self) -> ModelSpec:
        return self.spec

    def state_dict(self) -> Mapping[str, torch.Tensor]:
        return self._parameter_state()

    def load_state_dict(self, state: Mapping[str, torch.Tensor]) -> None:
        current = self._parameter_state()
        if set(current) != set(state):
            raise ValueError("model parameter names differ from federated state")
        for name, parameter in self.model.named_parameters():
            value = state[name]
            if value.shape != parameter.shape:
                raise ValueError(f"model parameter shape mismatch: {name}")
            parameter.data.copy_(value.to(parameter.device, parameter.dtype))

    def begin_round(self) -> None:
        self._round_base = {name: value.cpu().clone() for name, value in self._parameter_state().items()}

    def train_local(self, local_data: LocalBatch, *, local_steps: int) -> LocalTrainResult:
        if local_steps < 1:
            raise ValueError("local_steps must be positive")
        if self._round_base is None:
            self.begin_round()
        self.model.train()
        losses: list[float] = []
        for _ in range(local_steps):
            self.optimizer.zero_grad(set_to_none=True)
            outputs = self.model(local_data.x, local_data.graph, local_data.edge_index, local_data.edge_weight)
            if self.loss_fn is None:
                loss = multitask_loss(outputs, local_data.target)["total"]
            else:
                loss = self.loss_fn(outputs, local_data.target)
            if not torch.isfinite(loss):
                raise ValueError("local training produced a non-finite loss")
            loss.backward()
            torch.nn.utils.clip_grad_norm_(self.model.parameters(), 5.0)
            self.optimizer.step()
            losses.append(float(loss.detach().cpu()))
        return LocalTrainResult(steps=local_steps, losses=tuple(losses), sample_count=int(local_data.x.shape[0]))

    def build_update(self, *, task_id: str, round_id: str, participant_id: str, sample_count: int) -> FederatedUpdate:
        if self._round_base is None:
            raise RuntimeError("begin_round or train_local must run before build_update")
        current = self._parameter_state()
        delta = {name: current[name].cpu() - self._round_base[name] for name in current}
        return FederatedUpdate.create(
            task_id=task_id,
            round_id=round_id,
            participant_id=participant_id,
            model_version=self.spec.model_version,
            graph_artifact_sha256=self.spec.graph_artifact_sha256,
            sample_count=sample_count,
            payload=delta,
        )
