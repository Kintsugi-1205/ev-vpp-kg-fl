"""Shared data utilities for centralized and federated KG learning."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from sklearn.preprocessing import StandardScaler
from torch.utils.data import Dataset


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EPISODE_PATH = PROJECT_ROOT / "data" / "episode" / "episode_all.csv"
KG_DIR = PROJECT_ROOT / "data" / "kg"

INPUT_RELATIONS = [
    "uses_charger",
    "located_in",
    "occurs_on",
    "occurs_at",
    "has_tariff_period",
    "has_charger_type",
    "has_initial_soc_level",
    "has_weather",
    "has_day_type",
]

NUMERIC_FEATURES = [
    "Day_ID",
    "Battery_Capacity_kWh",
    "Initial_SOC_percent",
    "Final_SOC_percent",
    "Target_SOC_percent",
    "SOC_Gap_percent",
    "Rated_Power_kW",
    "Planned_Stay_h",
    "Actual_Stay_h",
    "Parking_Grace_h",
    "Overstay_h",
    "Energy_Need_kWh",
    "Required_Charge_Time_h",
    "Human_Interference_Flag",
]


@dataclass
class KGDataBundle:
    frame: pd.DataFrame
    numeric_features: np.ndarray
    relation_features: np.ndarray
    flexible_label: np.ndarray
    dispatchable_label: np.ndarray
    flex_margin: np.ndarray
    relation_cardinalities: list[int]
    numeric_dim: int
    scaler: StandardScaler
    relation_maps: dict[str, dict[str, int]]


class EpisodeKGDataset(Dataset):
    def __init__(self, bundle: KGDataBundle, indices: np.ndarray | list[int]):
        self.indices = np.asarray(indices, dtype=np.int64)
        self.numeric = torch.tensor(bundle.numeric_features[self.indices], dtype=torch.float32)
        self.relations = torch.tensor(bundle.relation_features[self.indices], dtype=torch.long)
        self.flexible = torch.tensor(bundle.flexible_label[self.indices], dtype=torch.float32)
        self.dispatchable = torch.tensor(bundle.dispatchable_label[self.indices], dtype=torch.float32)
        self.margin = torch.tensor(bundle.flex_margin[self.indices], dtype=torch.float32)

    def __len__(self) -> int:
        return len(self.indices)

    def __getitem__(self, idx: int) -> dict[str, torch.Tensor]:
        return {
            "numeric": self.numeric[idx],
            "relations": self.relations[idx],
            "flexible": self.flexible[idx],
            "dispatchable": self.dispatchable[idx],
            "margin": self.margin[idx],
        }


def _episode_node_id(episode_key: str) -> str:
    return f"Episode_{episode_key}"


def _load_relation_targets(edges: pd.DataFrame, episode_keys: pd.Series) -> pd.DataFrame:
    rows = pd.DataFrame({"Episode_Key": episode_keys})
    rows["source"] = rows["Episode_Key"].map(_episode_node_id)

    for relation in INPUT_RELATIONS:
        relation_edges = edges[edges["relation"] == relation][["source", "target"]]
        relation_edges = relation_edges.drop_duplicates("source")
        rows = rows.merge(
            relation_edges.rename(columns={"target": relation}),
            on="source",
            how="left",
        )
        rows[relation] = rows[relation].fillna(f"{relation}_UNKNOWN")

    return rows[INPUT_RELATIONS]


def load_kg_data() -> KGDataBundle:
    episode_df = pd.read_csv(EPISODE_PATH)
    edges = pd.read_csv(KG_DIR / "edges.csv")
    relation_targets = _load_relation_targets(edges, episode_df["Episode_Key"])

    relation_maps: dict[str, dict[str, int]] = {}
    relation_arrays = []
    cardinalities = []
    for relation in INPUT_RELATIONS:
        values = sorted(relation_targets[relation].astype(str).unique())
        mapping = {value: idx for idx, value in enumerate(values)}
        relation_maps[relation] = mapping
        relation_arrays.append(relation_targets[relation].astype(str).map(mapping).to_numpy())
        cardinalities.append(len(mapping))

    scaler = StandardScaler()
    numeric = scaler.fit_transform(episode_df[NUMERIC_FEATURES].astype(float)).astype(np.float32)
    relations = np.stack(relation_arrays, axis=1).astype(np.int64)

    return KGDataBundle(
        frame=episode_df,
        numeric_features=numeric,
        relation_features=relations,
        flexible_label=episode_df["Flexible_Label"].to_numpy(dtype=np.float32),
        dispatchable_label=episode_df["Dispatchable_Flexible_Label"].to_numpy(dtype=np.float32),
        flex_margin=episode_df["Flex_Margin_h"].to_numpy(dtype=np.float32),
        relation_cardinalities=cardinalities,
        numeric_dim=numeric.shape[1],
        scaler=scaler,
        relation_maps=relation_maps,
    )


def chronological_split(frame: pd.DataFrame, train_ratio: float = 0.7, val_ratio: float = 0.15):
    ordered = frame.sort_values(["Day_ID", "Episode_ID", "Scenario"]).index.to_numpy()
    n_total = len(ordered)
    n_train = int(n_total * train_ratio)
    n_val = int(n_total * val_ratio)
    train_idx = ordered[:n_train]
    val_idx = ordered[n_train : n_train + n_val]
    test_idx = ordered[n_train + n_val :]
    return train_idx, val_idx, test_idx


def scenario_client_indices(frame: pd.DataFrame) -> dict[str, np.ndarray]:
    return {
        scenario: group.index.to_numpy(dtype=np.int64)
        for scenario, group in frame.groupby("Scenario", sort=True)
    }


def scenario_chronological_splits(
    frame: pd.DataFrame,
    train_ratio: float = 0.7,
    val_ratio: float = 0.15,
) -> tuple[dict[str, np.ndarray], np.ndarray, np.ndarray]:
    client_train: dict[str, np.ndarray] = {}
    val_parts = []
    test_parts = []

    for scenario, group in frame.groupby("Scenario", sort=True):
        ordered = group.sort_values(["Day_ID", "Episode_ID"]).index.to_numpy(dtype=np.int64)
        n_total = len(ordered)
        n_train = max(1, int(n_total * train_ratio))
        n_val = max(1, int(n_total * val_ratio)) if n_total >= 3 else 0
        client_train[scenario] = ordered[:n_train]
        val_parts.append(ordered[n_train : n_train + n_val])
        test_parts.append(ordered[n_train + n_val :])

    val_idx = np.concatenate([part for part in val_parts if len(part) > 0])
    test_idx = np.concatenate([part for part in test_parts if len(part) > 0])
    return client_train, val_idx, test_idx
