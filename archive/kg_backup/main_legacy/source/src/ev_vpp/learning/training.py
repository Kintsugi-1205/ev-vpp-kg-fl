"""Shared training and evaluation helpers."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader

from ev_vpp.learning.metrics import metrics_from_arrays, search_threshold
from ev_vpp.learning.models import EpisodeKGModel, multitask_loss


def class_pos_weight(labels: np.ndarray | list[float]) -> float:
    values = np.asarray(labels).astype(float)
    positives = float((values > 0.5).sum())
    negatives = float(len(values) - positives)
    if positives <= 0:
        return 1.0
    return max(1.0, negatives / positives)


def train_one_epoch(
    model: EpisodeKGModel,
    loader: DataLoader,
    optimizer: torch.optim.Optimizer,
    device: torch.device,
    *,
    flexible_pos_weight: float | None = None,
    dispatchable_pos_weight: float | None = None,
    focal_gamma: float | None = None,
) -> float:
    model.train()
    total_loss = 0.0
    total_items = 0
    flex_weight = _weight_tensor(flexible_pos_weight, device)
    dispatch_weight = _weight_tensor(dispatchable_pos_weight, device)
    for batch in loader:
        batch = {key: value.to(device) for key, value in batch.items()}
        optimizer.zero_grad()
        outputs = model(batch["numeric"], batch["relations"])
        loss = multitask_loss(
            outputs,
            batch,
            flexible_pos_weight=flex_weight,
            dispatchable_pos_weight=dispatch_weight,
            focal_gamma=focal_gamma,
        )
        loss.backward()
        optimizer.step()
        total_loss += float(loss.item()) * len(batch["flexible"])
        total_items += len(batch["flexible"])
    return total_loss / max(1, total_items)


@torch.no_grad()
def collect_outputs(model: EpisodeKGModel, loader: DataLoader, device: torch.device) -> dict[str, np.ndarray]:
    model.eval()
    labels, probs, dispatch_labels, dispatch_probs, margins, margin_preds = [], [], [], [], [], []
    for batch in loader:
        batch = {key: value.to(device) for key, value in batch.items()}
        outputs = model(batch["numeric"], batch["relations"])
        labels.extend(batch["flexible"].cpu().numpy())
        probs.extend(torch.sigmoid(outputs["flexible_logit"]).cpu().numpy())
        dispatch_labels.extend(batch["dispatchable"].cpu().numpy())
        dispatch_probs.extend(torch.sigmoid(outputs["dispatchable_logit"]).cpu().numpy())
        margins.extend(batch["margin"].cpu().numpy())
        margin_preds.extend(outputs["margin"].cpu().numpy())
    return {
        "labels": np.asarray(labels),
        "probs": np.asarray(probs),
        "dispatch_labels": np.asarray(dispatch_labels),
        "dispatch_probs": np.asarray(dispatch_probs),
        "margins": np.asarray(margins),
        "margin_preds": np.asarray(margin_preds),
    }


@torch.no_grad()
def evaluate(
    model: EpisodeKGModel,
    loader: DataLoader,
    device: torch.device,
    *,
    flexible_threshold: float = 0.5,
    dispatchable_threshold: float = 0.5,
) -> dict[str, float]:
    arrays = collect_outputs(model, loader, device)
    return metrics_from_arrays(
        arrays["labels"],
        arrays["probs"],
        arrays["dispatch_labels"],
        arrays["dispatch_probs"],
        arrays["margins"],
        arrays["margin_preds"],
        flexible_threshold=flexible_threshold,
        dispatchable_threshold=dispatchable_threshold,
    )


@torch.no_grad()
def evaluate_loss(
    model: EpisodeKGModel,
    loader: DataLoader,
    device: torch.device,
    *,
    flexible_pos_weight: float | None = None,
    dispatchable_pos_weight: float | None = None,
    focal_gamma: float | None = None,
) -> float:
    model.eval()
    total_loss = 0.0
    total_items = 0
    flex_weight = _weight_tensor(flexible_pos_weight, device)
    dispatch_weight = _weight_tensor(dispatchable_pos_weight, device)
    for batch in loader:
        batch = {key: value.to(device) for key, value in batch.items()}
        outputs = model(batch["numeric"], batch["relations"])
        loss = multitask_loss(
            outputs,
            batch,
            flexible_pos_weight=flex_weight,
            dispatchable_pos_weight=dispatch_weight,
            focal_gamma=focal_gamma,
        )
        total_loss += float(loss.item()) * len(batch["flexible"])
        total_items += len(batch["flexible"])
    return total_loss / max(1, total_items)


def tune_thresholds(model: EpisodeKGModel, loader: DataLoader, device: torch.device) -> dict[str, float]:
    arrays = collect_outputs(model, loader, device)
    flexible = search_threshold(arrays["labels"], arrays["probs"], metric="f1")
    dispatchable = search_threshold(arrays["dispatch_labels"], arrays["dispatch_probs"], metric="recall")
    return {
        "threshold": flexible.threshold,
        "threshold_metric": flexible.metric_name,
        "threshold_metric_value": flexible.metric_value,
        "dispatchable_threshold": dispatchable.threshold,
        "dispatchable_threshold_metric": dispatchable.metric_name,
        "dispatchable_threshold_metric_value": dispatchable.metric_value,
    }


def model_selection_score(metrics: dict[str, float]) -> tuple[float, float, float, float]:
    """Higher tuple is better; MAE is negated as a secondary objective."""
    return (
        float(metrics.get("dispatchable_recall", 0.0)),
        float(metrics.get("dispatchable_f1", 0.0)),
        _nan_to_low(metrics.get("dispatchable_pr_auc", 0.0)),
        -float(metrics.get("margin_mae", math.inf)),
    )


def save_json(payload: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_json_safe(payload), ensure_ascii=False, indent=2), encoding="utf-8")


def _weight_tensor(value: float | None, device: torch.device) -> torch.Tensor | None:
    if value is None:
        return None
    return torch.tensor(float(value), dtype=torch.float32, device=device)


def _nan_to_low(value: float | None) -> float:
    if value is None:
        return -1.0
    value = float(value)
    return -1.0 if math.isnan(value) else value


def _json_safe(value):
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, tuple):
        return [_json_safe(item) for item in value]
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        value = float(value)
    if isinstance(value, float) and math.isnan(value):
        return None
    return value
