from __future__ import annotations

import copy
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Any, Iterable

import numpy as np
import torch
from torch.utils.data import DataLoader

from ..adapters import build_party_feature_blocks
from ..data.stgnn import STData, TemporalWindowDataset, WindowScaler
from ..federation.protocol import run_vfl_simulation, run_vfl_training
from ..evaluation import evaluate_forecast
from .losses import multitask_loss


@dataclass
class TrainResult:
    losses: list[float]
    metrics: dict[str, float]


def _loss(outputs: dict[str, torch.Tensor], target: torch.Tensor) -> dict[str, torch.Tensor]:
    return multitask_loss(outputs, target)


def train_one_epoch(model, optimizer, x: torch.Tensor, target: torch.Tensor, graph: dict[str, torch.Tensor], station_edge_index: torch.Tensor, station_edge_weight: torch.Tensor | None = None) -> TrainResult:
    """Compatibility helper for small/full-batch callers and tests."""
    model.train()
    optimizer.zero_grad(set_to_none=True)
    outputs = model(x, graph, station_edge_index, station_edge_weight)
    losses = _loss(outputs, target)
    losses["total"].backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
    optimizer.step()
    return TrainResult([float(losses["total"].detach())], {name: float(value.detach()) for name, value in losses.items()})


def _autocast(device: torch.device, enabled: bool):
    if not enabled:
        return nullcontext()
    return torch.autocast(device_type=device.type, dtype=torch.float16)


def _amp_scaler(device: torch.device, enabled: bool):
    if not enabled:
        return None
    try:
        return torch.amp.GradScaler("cuda", enabled=True)
    except (AttributeError, TypeError):
        return torch.cuda.amp.GradScaler(enabled=True)


def _device_graph(graph: dict[str, torch.Tensor], device: torch.device) -> dict[str, torch.Tensor]:
    return {key: value.to(device) if isinstance(value, torch.Tensor) else value for key, value in graph.items()}


def _run_loader(model, loader: DataLoader, graph: dict[str, torch.Tensor], edge_index: torch.Tensor, edge_weight: torch.Tensor | None, device: torch.device, optimizer: torch.optim.Optimizer | None, amp: bool) -> dict[str, float]:
    training = optimizer is not None
    model.train(training)
    scaler_amp = _amp_scaler(device, amp) if training else None
    totals: dict[str, float] = {}
    batches = 0
    for x, target in loader:
        x = x.to(device, non_blocking=True)
        target = target.to(device, non_blocking=True)
        if training:
            optimizer.zero_grad(set_to_none=True)
        with _autocast(device, amp):
            outputs = model(x, graph, edge_index, edge_weight)
            losses = _loss(outputs, target)
        if training:
            if scaler_amp is not None:
                scaler_amp.scale(losses["total"]).backward()
                scaler_amp.unscale_(optimizer)
                torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
                scaler_amp.step(optimizer)
                scaler_amp.update()
            else:
                losses["total"].backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
                optimizer.step()
        for name, value in losses.items():
            totals[name] = totals.get(name, 0.0) + float(value.detach())
        batches += 1
    if batches == 0:
        raise ValueError("empty training or validation loader")
    return {name: value / batches for name, value in totals.items()}


@torch.no_grad()
def predict_loader(model, loader: DataLoader, graph: dict[str, torch.Tensor], edge_index: torch.Tensor, edge_weight: torch.Tensor | None, scaler: WindowScaler, device: torch.device) -> tuple[np.ndarray, np.ndarray]:
    model.eval()
    predictions: list[np.ndarray] = []
    targets: list[np.ndarray] = []
    for x, target in loader:
        x = x.to(device, non_blocking=True)
        output = model(x, graph, edge_index, edge_weight)["load"].detach().cpu().numpy()
        predictions.append(scaler.inverse_y(output))
        targets.append(scaler.inverse_y(target.numpy()))
    return np.concatenate(predictions, axis=0), np.concatenate(targets, axis=0)


def fit_model(model, train_loader: DataLoader, validation_loader: DataLoader, graph: dict[str, torch.Tensor], edge_index: torch.Tensor, edge_weight: torch.Tensor | None, scaler: WindowScaler, *, learning_rate: float = 1e-3, weight_decay: float = 0.0, epochs: int = 80, patience: int = 12, device: torch.device | None = None, amp: bool = True) -> dict[str, Any]:
    device = device or torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)
    graph = _device_graph(graph, device)
    edge_index = edge_index.to(device)
    edge_weight = edge_weight.to(device) if edge_weight is not None else None
    parameters = [parameter for parameter in model.parameters() if parameter.requires_grad]
    if not parameters:
        raise ValueError("no trainable model parameters")
    optimizer = torch.optim.AdamW(parameters, lr=learning_rate, weight_decay=weight_decay)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode="min", factor=0.5, patience=max(2, patience // 3))
    amp_enabled = bool(amp and device.type == "cuda")
    history: list[dict[str, float]] = []
    best_state: dict[str, torch.Tensor] | None = None
    best_mae = float("inf")
    stale = 0
    for epoch in range(1, epochs + 1):
        train_loss = _run_loader(model, train_loader, graph, edge_index, edge_weight, device, optimizer, amp_enabled)
        prediction, target = predict_loader(model, validation_loader, graph, edge_index, edge_weight, scaler, device)
        validation_metrics = evaluate_forecast(prediction, target)
        scheduler.step(validation_metrics["mae"])
        record = {"epoch": float(epoch), "lr": float(optimizer.param_groups[0]["lr"]), **{f"train_{key}": value for key, value in train_loss.items()}, **{f"validation_{key}": value for key, value in validation_metrics.items()}}
        history.append(record)
        if validation_metrics["mae"] < best_mae - 1e-7:
            best_mae = validation_metrics["mae"]
            best_state = {name: value.detach().cpu().clone() for name, value in model.state_dict().items()}
            stale = 0
        else:
            stale += 1
            if stale >= patience:
                break
    if best_state is None:
        raise RuntimeError("training completed without a best checkpoint")
    model.load_state_dict(best_state)
    prediction, target = predict_loader(model, validation_loader, graph, edge_index, edge_weight, scaler, device)
    return {"history": history, "best_epoch": int(min(history, key=lambda item: item["validation_mae"])["epoch"]), "best_validation": evaluate_forecast(prediction, target), "state_dict": best_state, "device": str(device), "amp": amp_enabled}


def train_kg_stgnn(model, optimizer, x: torch.Tensor, target: torch.Tensor, graph: dict[str, torch.Tensor], station_edge_index: torch.Tensor, station_edge_weight: torch.Tensor | None = None) -> TrainResult:
    return train_one_epoch(model, optimizer, x, target, graph, station_edge_index, station_edge_weight)


def train_relation_adapter(model, graph: dict[str, torch.Tensor], support_heads: torch.Tensor, support_tails: torch.Tensor, query_heads: torch.Tensor, query_tails: torch.Tensor) -> dict[str, float]:
    states = model.encode_kg(graph)
    relation = model.relation_adapter.prototype(states, support_heads, support_tails)
    scores = model.relation_adapter.score(states, query_heads, torch.arange(states.shape[0], device=states.device), relation)
    target_index = query_tails.to(scores.device)
    loss = torch.nn.functional.cross_entropy(scores, target_index)
    return {"loss": float(loss.detach()), "support_count": float(support_heads.numel()), "query_count": float(query_heads.numel())}


def train_vfl_sim(x: np.ndarray, feature_names: list[str], sample_keys: list[str], *, target: np.ndarray | None = None, eval_x: np.ndarray | None = None, eval_target: np.ndarray | None = None, hidden_dim: int = 64, rounds: int = 1, local_steps: int = 8, seed: int = 20260814) -> dict[str, object]:
    tensor = torch.as_tensor(x, dtype=torch.float32)
    blocks = build_party_feature_blocks(tensor, feature_names, sample_keys)
    if target is not None:
        target_tensor = torch.as_tensor(target, dtype=torch.float32)
        eval_blocks = None
        eval_target_tensor = None
        if eval_x is not None and eval_target is not None:
            eval_blocks = build_party_feature_blocks(torch.as_tensor(eval_x, dtype=torch.float32), feature_names, [f"eval|{index}" for index in range(len(eval_x))])
            eval_target_tensor = torch.as_tensor(eval_target, dtype=torch.float32)
        result = run_vfl_training(blocks, target_tensor, eval_blocks=eval_blocks, eval_target=eval_target_tensor, hidden_dim=hidden_dim, horizon=target_tensor.shape[1], rounds=rounds, local_steps=local_steps, seed=seed)
    else:
        result = run_vfl_simulation(blocks, hidden_dim=hidden_dim, rounds=rounds, seed=seed)
    result["feature_names"] = feature_names
    result["sample_count"] = len(sample_keys)
    return result


def persistence_forecast(data: STData, starts: Iterable[int], window: int, horizon: int, scaler: WindowScaler | None = None) -> tuple[np.ndarray, np.ndarray]:
    predictions: list[np.ndarray] = []
    targets: list[np.ndarray] = []
    for start in starts:
        last = data.occupancy[start + window - 1]
        predictions.append(np.broadcast_to(last[None, :], (horizon, data.occupancy.shape[1])))
        targets.append(data.occupancy[start + window:start + window + horizon])
    return np.stack(predictions).astype(np.float32), np.stack(targets).astype(np.float32)
