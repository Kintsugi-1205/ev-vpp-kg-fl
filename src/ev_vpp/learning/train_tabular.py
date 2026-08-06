"""Tabular MLP baseline for EV-VPP flexibility prediction."""

from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd
import torch
from sklearn.preprocessing import StandardScaler
from torch import nn
from torch.utils.data import DataLoader, Dataset

from ev_vpp.learning.metrics import metrics_from_arrays, search_threshold
from ev_vpp.kg.datasets import split_indices
from ev_vpp.paths import EPISODE_DIR, MODEL_DIR, ensure_runtime_dirs

EPISODE_PATH = EPISODE_DIR / "episode_all.csv"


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
    "V2G_Available_Energy_kWh",
    "Human_Interference_Flag",
]
CATEGORICAL_FEATURES = ["Scenario", "Zone_ID", "Tariff_Period", "Charger_Type_Code", "DayType_Code", "Weather_Code", "Holiday_Flag"]


class TabularDataset(Dataset):
    def __init__(self, x, flexible, dispatchable, margin):
        self.x = torch.tensor(x, dtype=torch.float32)
        self.flexible = torch.tensor(flexible, dtype=torch.float32)
        self.dispatchable = torch.tensor(dispatchable, dtype=torch.float32)
        self.margin = torch.tensor(margin, dtype=torch.float32)

    def __len__(self) -> int:
        return len(self.x)

    def __getitem__(self, idx: int) -> dict[str, torch.Tensor]:
        return {"x": self.x[idx], "flexible": self.flexible[idx], "dispatchable": self.dispatchable[idx], "margin": self.margin[idx]}


class TabularMLP(nn.Module):
    def __init__(self, input_dim: int, hidden_dim: int = 64):
        super().__init__()
        self.encoder = nn.Sequential(nn.Linear(input_dim, hidden_dim), nn.ReLU(), nn.Dropout(0.1), nn.Linear(hidden_dim, hidden_dim), nn.ReLU())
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
    return parser.parse_args()


def build_features(frame: pd.DataFrame, train_idx):
    numeric = frame[NUMERIC_FEATURES].astype(float)
    categorical = pd.get_dummies(frame[CATEGORICAL_FEATURES].astype(str), dtype=float)
    features = pd.concat([numeric, categorical], axis=1)
    scaler = StandardScaler().fit(features.iloc[train_idx])
    return scaler.transform(features).astype(np.float32), features.columns.tolist()


def save_json(payload: dict, path) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def loss_fn(outputs: dict[str, torch.Tensor], batch: dict[str, torch.Tensor]) -> torch.Tensor:
    bce = nn.BCEWithLogitsLoss()
    mse = nn.MSELoss()
    return bce(outputs["flexible_logit"], batch["flexible"]) + 0.5 * bce(outputs["dispatchable_logit"], batch["dispatchable"]) + 0.2 * mse(outputs["margin"], batch["margin"])


def train_one_epoch(model, loader, optimizer, device) -> float:
    model.train()
    total_loss = 0.0
    total_items = 0
    for batch in loader:
        batch = {key: value.to(device) for key, value in batch.items()}
        optimizer.zero_grad()
        loss = loss_fn(model(batch["x"]), batch)
        loss.backward()
        optimizer.step()
        total_loss += float(loss.item()) * len(batch["x"])
        total_items += len(batch["x"])
    return total_loss / max(1, total_items)


@torch.no_grad()
def evaluate(model, loader, device, flexible_threshold: float = 0.5, dispatchable_threshold: float = 0.5) -> dict[str, float]:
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
def collect_outputs(model, loader, device) -> dict[str, np.ndarray]:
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
    return {
        "labels": np.asarray(labels),
        "probs": np.asarray(probs),
        "dispatch_labels": np.asarray(dispatch_labels),
        "dispatch_probs": np.asarray(dispatch_probs),
        "margins": np.asarray(margins),
        "margin_preds": np.asarray(margin_preds),
    }


def main() -> None:
    ensure_runtime_dirs()
    args = parse_args()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    frame = pd.read_csv(EPISODE_PATH)
    train_idx, val_idx, test_idx = split_indices(frame)
    x, feature_names = build_features(frame, train_idx)
    labels = frame["Flexible_Label"].to_numpy(dtype=np.float32)
    dispatchable = frame["Dispatchable_Flexible_Label"].to_numpy(dtype=np.float32)
    margin = frame["Flex_Margin_h"].to_numpy(dtype=np.float32)

    train_loader = DataLoader(TabularDataset(x[train_idx], labels[train_idx], dispatchable[train_idx], margin[train_idx]), batch_size=args.batch_size, shuffle=True)
    val_loader = DataLoader(TabularDataset(x[val_idx], labels[val_idx], dispatchable[val_idx], margin[val_idx]), batch_size=args.batch_size)
    test_loader = DataLoader(TabularDataset(x[test_idx], labels[test_idx], dispatchable[test_idx], margin[test_idx]), batch_size=args.batch_size)
    model = TabularMLP(x.shape[1], hidden_dim=args.hidden_dim).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr)
    history = []
    for epoch in range(1, args.epochs + 1):
        history.append({"epoch": epoch, "train_loss": train_one_epoch(model, train_loader, optimizer, device), **evaluate(model, val_loader, device)})
    val_arrays = collect_outputs(model, val_loader, device)
    flexible_threshold = search_threshold(val_arrays["labels"], val_arrays["probs"], metric="f1")
    dispatchable_threshold = search_threshold(val_arrays["dispatch_labels"], val_arrays["dispatch_probs"], metric="recall")
    thresholds = {
        "threshold": flexible_threshold.threshold,
        "dispatchable_threshold": dispatchable_threshold.threshold,
        "threshold_metric": flexible_threshold.metric_name,
        "dispatchable_threshold_metric": dispatchable_threshold.metric_name,
    }
    payload = {
        "feature_names": feature_names,
        "best_thresholds": thresholds,
        "val": evaluate(model, val_loader, device, thresholds["threshold"], thresholds["dispatchable_threshold"]),
        "test": evaluate(model, test_loader, device, thresholds["threshold"], thresholds["dispatchable_threshold"]),
        "history": history,
    }
    torch.save(model.state_dict(), MODEL_DIR / "tabular_baseline_model.pt")
    save_json(payload, MODEL_DIR / "tabular_baseline_metrics.json")
if __name__ == "__main__":
    main()
