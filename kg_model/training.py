"""Training and evaluation helpers."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import torch
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    r2_score,
    recall_score,
    roc_auc_score,
)
from torch.utils.data import DataLoader

from kg_model.models import EpisodeKGModel, multitask_loss


def train_one_epoch(
    model: EpisodeKGModel,
    loader: DataLoader,
    optimizer: torch.optim.Optimizer,
    device: torch.device,
) -> float:
    model.train()
    total_loss = 0.0
    total_items = 0
    for batch in loader:
        batch = {key: value.to(device) for key, value in batch.items()}
        optimizer.zero_grad()
        outputs = model(batch["numeric"], batch["relations"])
        loss = multitask_loss(outputs, batch)
        loss.backward()
        optimizer.step()
        total_loss += float(loss.item()) * len(batch["flexible"])
        total_items += len(batch["flexible"])
    return total_loss / max(1, total_items)


@torch.no_grad()
def evaluate(model: EpisodeKGModel, loader: DataLoader, device: torch.device) -> dict[str, float]:
    model.eval()
    labels = []
    probs = []
    dispatch_labels = []
    dispatch_probs = []
    margins = []
    margin_preds = []

    for batch in loader:
        batch = {key: value.to(device) for key, value in batch.items()}
        outputs = model(batch["numeric"], batch["relations"])
        labels.extend(batch["flexible"].cpu().numpy())
        probs.extend(torch.sigmoid(outputs["flexible_logit"]).cpu().numpy())
        dispatch_labels.extend(batch["dispatchable"].cpu().numpy())
        dispatch_probs.extend(torch.sigmoid(outputs["dispatchable_logit"]).cpu().numpy())
        margins.extend(batch["margin"].cpu().numpy())
        margin_preds.extend(outputs["margin"].cpu().numpy())

    labels_arr = np.asarray(labels)
    probs_arr = np.asarray(probs)
    preds_arr = (probs_arr >= 0.5).astype(int)
    dispatch_labels_arr = np.asarray(dispatch_labels)
    dispatch_probs_arr = np.asarray(dispatch_probs)
    dispatch_preds_arr = (dispatch_probs_arr >= 0.5).astype(int)
    margins_arr = np.asarray(margins)
    margin_preds_arr = np.asarray(margin_preds)

    metrics = {
        "accuracy": float(accuracy_score(labels_arr, preds_arr)),
        "precision": float(precision_score(labels_arr, preds_arr, zero_division=0)),
        "recall": float(recall_score(labels_arr, preds_arr, zero_division=0)),
        "f1": float(f1_score(labels_arr, preds_arr, zero_division=0)),
        "dispatchable_accuracy": float(accuracy_score(dispatch_labels_arr, dispatch_preds_arr)),
        "dispatchable_precision": float(precision_score(dispatch_labels_arr, dispatch_preds_arr, zero_division=0)),
        "dispatchable_recall": float(recall_score(dispatch_labels_arr, dispatch_preds_arr, zero_division=0)),
        "dispatchable_f1": float(f1_score(dispatch_labels_arr, dispatch_preds_arr, zero_division=0)),
        "margin_mae": float(mean_absolute_error(margins_arr, margin_preds_arr)),
        "margin_rmse": float(np.sqrt(mean_squared_error(margins_arr, margin_preds_arr))),
        "margin_r2": float(r2_score(margins_arr, margin_preds_arr)),
        "dispatchable_identification_rate": float(recall_score(dispatch_labels_arr, dispatch_preds_arr, zero_division=0)),
        "false_dispatch_rate": _false_dispatch_rate(dispatch_labels_arr, dispatch_preds_arr),
        "aggregate_margin_error": float(abs(margin_preds_arr.sum() - margins_arr.sum())),
    }
    metrics["roc_auc"] = _safe_auc(labels_arr, probs_arr)
    metrics["dispatchable_roc_auc"] = _safe_auc(dispatch_labels_arr, dispatch_probs_arr)
    metrics["pr_auc"] = _safe_pr_auc(labels_arr, probs_arr)
    metrics["dispatchable_pr_auc"] = _safe_pr_auc(dispatch_labels_arr, dispatch_probs_arr)
    return metrics


@torch.no_grad()
def evaluate_loss(model: EpisodeKGModel, loader: DataLoader, device: torch.device) -> float:
    model.eval()
    total_loss = 0.0
    total_items = 0
    for batch in loader:
        batch = {key: value.to(device) for key, value in batch.items()}
        outputs = model(batch["numeric"], batch["relations"])
        loss = multitask_loss(outputs, batch)
        total_loss += float(loss.item()) * len(batch["flexible"])
        total_items += len(batch["flexible"])
    return total_loss / max(1, total_items)


def _safe_auc(labels: np.ndarray, probs: np.ndarray) -> float:
    if len(np.unique(labels)) < 2:
        return float("nan")
    return float(roc_auc_score(labels, probs))


def _safe_pr_auc(labels: np.ndarray, probs: np.ndarray) -> float:
    if len(np.unique(labels)) < 2:
        return float("nan")
    return float(average_precision_score(labels, probs))


def _false_dispatch_rate(labels: np.ndarray, preds: np.ndarray) -> float:
    predicted_dispatchable = preds == 1
    if predicted_dispatchable.sum() == 0:
        return 0.0
    false_positive = ((labels == 0) & predicted_dispatchable).sum()
    return float(false_positive / predicted_dispatchable.sum())


def save_json(payload: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_json_safe(payload), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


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


def state_dict_weighted_average(weighted_states: list[tuple[dict[str, torch.Tensor], int]]) -> dict[str, torch.Tensor]:
    total_weight = sum(weight for _, weight in weighted_states)
    if total_weight <= 0:
        raise ValueError("total client weight must be positive")

    averaged = {}
    first_state = weighted_states[0][0]
    for key in first_state:
        averaged[key] = sum(
            state[key].detach().cpu() * (weight / total_weight)
            for state, weight in weighted_states
        )
    return averaged
