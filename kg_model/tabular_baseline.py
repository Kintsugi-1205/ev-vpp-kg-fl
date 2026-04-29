"""Tabular baseline for EV-VPP flexibility prediction."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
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
from sklearn.preprocessing import StandardScaler
from torch import nn
from torch.utils.data import DataLoader, Dataset

from kg_model.data import EPISODE_PATH, scenario_chronological_splits
from kg_model.training import save_json


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "output_viz" / "kg_model"

NUMERIC_FEATURES = [
    "Day_ID",
    "Start_Hour",
    "End_Hour",
    "Battery_Capacity_kWh",
    "Initial_SOC_percent",
    "Final_SOC_percent",
    "Target_SOC_percent",
    "SOC_Gap_percent",
    "Rated_Power_kW",
    "Charger_Voltage_Class_V",
    "Planned_Stay_h",
    "Actual_Stay_h",
    "Parking_Grace_h",
    "Avg_Tariff_CNY_per_kWh",
    "Overstay_h",
    "Energy_Need_kWh",
    "Required_Charge_Time_h",
    "Human_Interference_Flag",
]

CATEGORICAL_FEATURES = [
    "Scenario",
    "Zone_ID",
    "Tariff_Period",
    "Charger_Type_Code",
    "DayType_Code",
    "Weather_Code",
    "Holiday_Flag",
]


class TabularDataset(Dataset):
    def __init__(self, x, flexible, dispatchable, margin):
        self.x = torch.tensor(x, dtype=torch.float32)
        self.flexible = torch.tensor(flexible, dtype=torch.float32)
        self.dispatchable = torch.tensor(dispatchable, dtype=torch.float32)
        self.margin = torch.tensor(margin, dtype=torch.float32)

    def __len__(self) -> int:
        return len(self.x)

    def __getitem__(self, idx: int) -> dict[str, torch.Tensor]:
        return {
            "x": self.x[idx],
            "flexible": self.flexible[idx],
            "dispatchable": self.dispatchable[idx],
            "margin": self.margin[idx],
        }


class TabularMLP(nn.Module):
    def __init__(self, input_dim: int, hidden_dim: int = 64, dropout: float = 0.1):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Linear(input_dim, hidden_dim),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(),
        )
        self.flexible_head = nn.Linear(hidden_dim, 1)
        self.dispatchable_head = nn.Linear(hidden_dim, 1)
        self.margin_head = nn.Linear(hidden_dim, 1)

    def forward(self, x: torch.Tensor) -> dict[str, torch.Tensor]:
        h = self.encoder(x)
        return {
            "flexible_logit": self.flexible_head(h).squeeze(1),
            "dispatchable_logit": self.dispatchable_head(h).squeeze(1),
            "margin": self.margin_head(h).squeeze(1),
        }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train tabular EV-VPP baseline model.")
    parser.add_argument("--epochs", type=int, default=80)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--hidden-dim", type=int, default=64)
    parser.add_argument("--patience", type=int, default=15)
    return parser.parse_args()


def build_features(frame: pd.DataFrame):
    numeric = frame[NUMERIC_FEATURES].astype(float)
    categorical = pd.get_dummies(frame[CATEGORICAL_FEATURES].astype(str), dtype=float)
    features = pd.concat([numeric, categorical], axis=1)
    scaler = StandardScaler()
    x = scaler.fit_transform(features).astype(np.float32)
    return x, features.columns.tolist()


def loss_fn(outputs: dict[str, torch.Tensor], batch: dict[str, torch.Tensor]) -> torch.Tensor:
    bce = nn.BCEWithLogitsLoss()
    mse = nn.MSELoss()
    return (
        bce(outputs["flexible_logit"], batch["flexible"])
        + 0.5 * bce(outputs["dispatchable_logit"], batch["dispatchable"])
        + 0.2 * mse(outputs["margin"], batch["margin"])
    )


def train_one_epoch(model, loader, optimizer, device) -> float:
    model.train()
    total_loss = 0.0
    total_items = 0
    for batch in loader:
        batch = {key: value.to(device) for key, value in batch.items()}
        optimizer.zero_grad()
        outputs = model(batch["x"])
        loss = loss_fn(outputs, batch)
        loss.backward()
        optimizer.step()
        total_loss += float(loss.item()) * len(batch["x"])
        total_items += len(batch["x"])
    return total_loss / max(1, total_items)


@torch.no_grad()
def evaluate_loss(model, loader, device) -> float:
    model.eval()
    total_loss = 0.0
    total_items = 0
    for batch in loader:
        batch = {key: value.to(device) for key, value in batch.items()}
        outputs = model(batch["x"])
        loss = loss_fn(outputs, batch)
        total_loss += float(loss.item()) * len(batch["x"])
        total_items += len(batch["x"])
    return total_loss / max(1, total_items)


@torch.no_grad()
def evaluate(model, loader, device) -> dict[str, float]:
    model.eval()
    labels, probs, dispatch_labels, dispatch_probs, margins, margin_preds = [], [], [], [], [], []
    for batch in loader:
        batch = {key: value.to(device) for key, value in batch.items()}
        outputs = model(batch["x"])
        labels.extend(batch["flexible"].cpu().numpy())
        probs.extend(torch.sigmoid(outputs["flexible_logit"]).cpu().numpy())
        dispatch_labels.extend(batch["dispatchable"].cpu().numpy())
        dispatch_probs.extend(torch.sigmoid(outputs["dispatchable_logit"]).cpu().numpy())
        margins.extend(batch["margin"].cpu().numpy())
        margin_preds.extend(outputs["margin"].cpu().numpy())

    return metrics_from_arrays(
        np.asarray(labels),
        np.asarray(probs),
        np.asarray(dispatch_labels),
        np.asarray(dispatch_probs),
        np.asarray(margins),
        np.asarray(margin_preds),
    )


def metrics_from_arrays(labels, probs, dispatch_labels, dispatch_probs, margins, margin_preds) -> dict[str, float]:
    preds = (probs >= 0.5).astype(int)
    dispatch_preds = (dispatch_probs >= 0.5).astype(int)
    return {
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
        "margin_r2": float(r2_score(margins, margin_preds)),
        "dispatchable_identification_rate": float(recall_score(dispatch_labels, dispatch_preds, zero_division=0)),
        "false_dispatch_rate": false_dispatch_rate(dispatch_labels, dispatch_preds),
        "aggregate_margin_error": float(abs(margin_preds.sum() - margins.sum())),
    }


def safe_auc(labels, probs) -> float:
    if len(np.unique(labels)) < 2:
        return float("nan")
    return float(roc_auc_score(labels, probs))


def safe_pr_auc(labels, probs) -> float:
    if len(np.unique(labels)) < 2:
        return float("nan")
    return float(average_precision_score(labels, probs))


def false_dispatch_rate(labels, preds) -> float:
    predicted_dispatchable = preds == 1
    if predicted_dispatchable.sum() == 0:
        return 0.0
    return float(((labels == 0) & predicted_dispatchable).sum() / predicted_dispatchable.sum())


def main() -> None:
    args = parse_args()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    frame = pd.read_csv(EPISODE_PATH)
    x, feature_names = build_features(frame)
    client_train_indices, val_idx, test_idx = scenario_chronological_splits(frame)
    train_idx = np.concatenate(list(client_train_indices.values()))

    labels = frame["Flexible_Label"].to_numpy(dtype=np.float32)
    dispatchable = frame["Dispatchable_Flexible_Label"].to_numpy(dtype=np.float32)
    margin = frame["Flex_Margin_h"].to_numpy(dtype=np.float32)

    train_loader = DataLoader(TabularDataset(x[train_idx], labels[train_idx], dispatchable[train_idx], margin[train_idx]), batch_size=args.batch_size, shuffle=True)
    val_loader = DataLoader(TabularDataset(x[val_idx], labels[val_idx], dispatchable[val_idx], margin[val_idx]), batch_size=args.batch_size)
    test_loader = DataLoader(TabularDataset(x[test_idx], labels[test_idx], dispatchable[test_idx], margin[test_idx]), batch_size=args.batch_size)

    model = TabularMLP(x.shape[1], hidden_dim=args.hidden_dim).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr)

    best_val = float("inf")
    best_state = None
    stale_epochs = 0
    history = []
    for epoch in range(1, args.epochs + 1):
        train_loss = train_one_epoch(model, train_loader, optimizer, device)
        val_loss = evaluate_loss(model, val_loader, device)
        val_metrics = evaluate(model, val_loader, device)
        history.append({"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss, **val_metrics})
        print(
            f"[tabular] epoch={epoch:03d} "
            f"train_loss={train_loss:.4f} val_loss={val_loss:.4f} val_margin_mae={val_metrics['margin_mae']:.4f}"
        )
        if val_metrics["margin_mae"] < best_val:
            best_val = val_metrics["margin_mae"]
            best_state = {key: value.detach().cpu().clone() for key, value in model.state_dict().items()}
            stale_epochs = 0
        else:
            stale_epochs += 1
            if stale_epochs >= args.patience:
                break

    if best_state is not None:
        model.load_state_dict(best_state)

    payload = {
        "model": "tabular_mlp_baseline",
        "feature_count": int(x.shape[1]),
        "features": feature_names,
        "train_size": int(len(train_idx)),
        "val_size": int(len(val_idx)),
        "test_size": int(len(test_idx)),
        "val": evaluate(model, val_loader, device),
        "test": evaluate(model, test_loader, device),
        "history": history,
    }

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), OUTPUT_DIR / "tabular_baseline_model.pt")
    save_json(payload, OUTPUT_DIR / "tabular_baseline_metrics.json")
    print(f"[tabular] saved metrics to {OUTPUT_DIR / 'tabular_baseline_metrics.json'}")


if __name__ == "__main__":
    main()
