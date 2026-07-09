"""Classification, regression, threshold-search, and business metrics."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

import numpy as np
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


@dataclass(frozen=True)
class ThresholdResult:
    threshold: float
    metric_name: str
    metric_value: float


def safe_auc(labels: np.ndarray, probs: np.ndarray) -> float:
    if len(np.unique(labels)) < 2:
        return float("nan")
    return float(roc_auc_score(labels, probs))


def safe_pr_auc(labels: np.ndarray, probs: np.ndarray) -> float:
    if len(np.unique(labels)) < 2:
        return float("nan")
    return float(average_precision_score(labels, probs))


def false_dispatch_rate(labels: np.ndarray, preds: np.ndarray) -> float:
    predicted_dispatchable = preds == 1
    if predicted_dispatchable.sum() == 0:
        return 0.0
    return float(((labels == 0) & predicted_dispatchable).sum() / predicted_dispatchable.sum())


def search_threshold(
    labels: np.ndarray,
    probs: np.ndarray,
    *,
    metric: str = "f1",
    thresholds: Iterable[float] | None = None,
) -> ThresholdResult:
    labels = np.asarray(labels).astype(int)
    probs = np.asarray(probs).astype(float)
    if thresholds is None:
        thresholds = np.linspace(0.05, 0.95, 19)

    best = ThresholdResult(threshold=0.5, metric_name=metric, metric_value=-math.inf)
    for threshold in thresholds:
        preds = (probs >= threshold).astype(int)
        if metric == "recall":
            value = recall_score(labels, preds, zero_division=0)
        elif metric == "precision":
            value = precision_score(labels, preds, zero_division=0)
        elif metric == "dispatchable_recall":
            value = recall_score(labels, preds, zero_division=0)
        else:
            value = f1_score(labels, preds, zero_division=0)
        if value > best.metric_value:
            best = ThresholdResult(float(threshold), metric, float(value))
    return best


def metrics_from_arrays(
    labels: np.ndarray,
    probs: np.ndarray,
    dispatch_labels: np.ndarray,
    dispatch_probs: np.ndarray,
    margins: np.ndarray,
    margin_preds: np.ndarray,
    *,
    flexible_threshold: float = 0.5,
    dispatchable_threshold: float = 0.5,
) -> dict[str, float]:
    labels = np.asarray(labels).astype(int)
    probs = np.asarray(probs).astype(float)
    dispatch_labels = np.asarray(dispatch_labels).astype(int)
    dispatch_probs = np.asarray(dispatch_probs).astype(float)
    margins = np.asarray(margins).astype(float)
    margin_preds = np.asarray(margin_preds).astype(float)

    preds = (probs >= flexible_threshold).astype(int)
    dispatch_preds = (dispatch_probs >= dispatchable_threshold).astype(int)
    return {
        "threshold": float(flexible_threshold),
        "dispatchable_threshold": float(dispatchable_threshold),
        "accuracy": float(accuracy_score(labels, preds)),
        "precision": float(precision_score(labels, preds, zero_division=0)),
        "recall": float(recall_score(labels, preds, zero_division=0)),
        "f1": float(f1_score(labels, preds, zero_division=0)),
        "roc_auc": safe_auc(labels, probs),
        "pr_auc": safe_pr_auc(labels, probs),
        "dispatchable_accuracy": float(accuracy_score(dispatch_labels, dispatch_preds)),
        "dispatchable_precision": float(precision_score(dispatch_labels, dispatch_preds, zero_division=0)),
        "dispatchable_recall": float(recall_score(dispatch_labels, dispatch_preds, zero_division=0)),
        "dispatchable_f1": float(f1_score(dispatch_labels, dispatch_preds, zero_division=0)),
        "dispatchable_roc_auc": safe_auc(dispatch_labels, dispatch_probs),
        "dispatchable_pr_auc": safe_pr_auc(dispatch_labels, dispatch_probs),
        "margin_mae": float(mean_absolute_error(margins, margin_preds)),
        "margin_rmse": float(np.sqrt(mean_squared_error(margins, margin_preds))),
        "margin_r2": float(r2_score(margins, margin_preds)) if len(margins) > 1 else float("nan"),
        "dispatchable_identification_rate": float(recall_score(dispatch_labels, dispatch_preds, zero_division=0)),
        "false_dispatch_rate": false_dispatch_rate(dispatch_labels, dispatch_preds),
        "aggregate_margin_error": float(abs(margin_preds.sum() - margins.sum())),
    }
