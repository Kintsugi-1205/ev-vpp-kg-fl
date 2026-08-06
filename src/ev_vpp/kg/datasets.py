"""Leakage-safe datasets for KG v2 multitask and spatiotemporal models."""

from __future__ import annotations

import json
from dataclasses import dataclass

import numpy as np
import pandas as pd
import torch
from sklearn.preprocessing import StandardScaler
from torch.utils.data import Dataset

from ev_vpp.kg.schema import SCENARIOS, TEST_DAYS, TRAIN_DAYS, VAL_DAYS, stable_id
from ev_vpp.paths import EPISODE_DIR, KG_DIR


NUMERIC_FEATURES = [
    "Battery_Capacity_kWh", "Initial_SOC_percent", "Final_SOC_percent", "Target_SOC_percent",
    "SOC_Gap_percent", "Rated_Power_kW", "Planned_Stay_h", "Actual_Stay_h", "Parking_Grace_h",
    "Overstay_h", "Energy_Actual_kWh", "Energy_Need_kWh", "Required_Charge_Time_h",
    "V2G_Available_Energy_kWh", "Human_Interference_Flag",
]
RELATION_FEATURES = ["Scenario", "Charger_ID", "Tariff_Period", "Charger_Type_Code", "Weather_Code", "DayType_Code"]
TEMPORAL_FEATURES = [
    "Power_kW", "Occupied", "SOC_percent", "Tariff_CNY_per_kWh", "Weather_Code",
    "Human_Interference_Flag", "Available",
]


@dataclass
class EpisodeBundle:
    frame: pd.DataFrame
    numeric: np.ndarray
    relations: np.ndarray
    temporal: np.ndarray
    relation_cardinalities: list[int]
    scaler: StandardScaler
    temporal_scaler: StandardScaler
    relation_maps: dict[str, dict[str, int]]


class EpisodeGraphDataset(Dataset):
    def __init__(self, bundle: EpisodeBundle, indices):
        idx = np.asarray(indices, dtype=np.int64)
        frame = bundle.frame.iloc[idx]
        self.items = {
            "numeric": torch.tensor(bundle.numeric[idx], dtype=torch.float32),
            "relations": torch.tensor(bundle.relations[idx], dtype=torch.long),
            "temporal": torch.tensor(bundle.temporal[idx], dtype=torch.float32),
            "flexible": torch.tensor(frame["Flexible_Label"].to_numpy(), dtype=torch.float32),
            "dispatchable": torch.tensor(frame["Dispatchable_Flexible_Label"].to_numpy(), dtype=torch.float32),
            "margin": torch.tensor(frame["Flex_Margin_h"].to_numpy(), dtype=torch.float32),
        }

    def __len__(self):
        return len(self.items["numeric"])

    def __getitem__(self, index):
        return {name: values[index] for name, values in self.items.items()}


def split_indices(frame: pd.DataFrame):
    days = frame["Day_ID"].astype(int)
    return (
        np.flatnonzero(days.isin(TRAIN_DAYS).to_numpy()),
        np.flatnonzero(days.isin(VAL_DAYS).to_numpy()),
        np.flatnonzero(days.isin(TEST_DAYS).to_numpy()),
    )


def _history_lookup(frame: pd.DataFrame, temporal: pd.DataFrame, window: int = 12) -> np.ndarray:
    lookup = {
        (str(row.Scenario), int(row.Day_ID), int(row.Charger_ID), int(row.Time_Bin)): np.asarray(
            [getattr(row, name) for name in TEMPORAL_FEATURES], dtype=np.float32
        )
        for row in temporal.itertuples(index=False)
    }
    histories = np.zeros((len(frame), window, len(TEMPORAL_FEATURES)), dtype=np.float32)
    for index, row in enumerate(frame.itertuples(index=False)):
        start_bin = int(float(row.Start_Hour) * 12)
        for offset, time_bin in enumerate(range(start_bin - window, start_bin)):
            if time_bin >= 0:
                histories[index, offset] = lookup.get(
                    (str(row.Scenario), int(row.Day_ID), int(row.Charger_ID), time_bin),
                    np.zeros(len(TEMPORAL_FEATURES), dtype=np.float32),
                )
    return histories


def load_episode_bundle() -> EpisodeBundle:
    frame = pd.read_csv(EPISODE_DIR / "episode_all.csv").reset_index(drop=True)
    temporal_frame = pd.read_csv(KG_DIR / "temporal_5min.csv")
    train_idx, _, _ = split_indices(frame)
    scaler = StandardScaler().fit(frame.iloc[train_idx][NUMERIC_FEATURES].astype(float))
    numeric = scaler.transform(frame[NUMERIC_FEATURES].astype(float)).astype(np.float32)
    histories = _history_lookup(frame, temporal_frame)
    # Keep the availability bit literal while all continuous/context features are fit on D01-D10 only.
    temporal_scaler = StandardScaler().fit(histories[train_idx, :, :-1].reshape(-1, histories.shape[-1] - 1))
    temporal = histories.copy()
    temporal[:, :, :-1] = temporal_scaler.transform(
        histories[:, :, :-1].reshape(-1, histories.shape[-1] - 1)
    ).reshape(histories.shape[0], histories.shape[1], histories.shape[2] - 1)
    temporal[:, :, -1] = histories[:, :, -1]
    temporal = temporal.astype(np.float32)

    relation_maps: dict[str, dict[str, int]] = {}
    relation_columns = []
    cardinalities = []
    for name in RELATION_FEATURES:
        train_values = sorted(frame.iloc[train_idx][name].astype(str).unique())
        mapping = {"<UNK>": 0, **{value: idx + 1 for idx, value in enumerate(train_values)}}
        relation_maps[name] = mapping
        relation_columns.append(frame[name].astype(str).map(mapping).fillna(0).astype(int).to_numpy())
        cardinalities.append(len(mapping))
    bundle = EpisodeBundle(
        frame=frame,
        numeric=numeric,
        relations=np.stack(relation_columns, axis=1).astype(np.int64),
        temporal=temporal,
        relation_cardinalities=cardinalities,
        scaler=scaler,
        temporal_scaler=temporal_scaler,
        relation_maps=relation_maps,
    )
    return bundle


@dataclass
class ForecastBundle:
    panels: np.ndarray
    static: np.ndarray
    edge_index: np.ndarray
    edge_weight: np.ndarray
    days: np.ndarray
    charger_ids: list[str]
    feature_names: list[str]
    mean: np.ndarray
    std: np.ndarray


class ForecastWindowDataset(Dataset):
    def __init__(self, bundle: ForecastBundle, allowed_days, window=12, horizon=3):
        self.bundle = bundle
        self.window = window
        self.horizon = horizon
        self.indices = [
            (day_index, start)
            for day_index, day in enumerate(bundle.days)
            if int(day) in set(allowed_days)
            for start in range(0, 288 - window - horizon + 1)
            if bundle.panels[day_index, start + window:start + window + horizon, :, -1].any()
        ]

    def __len__(self):
        return len(self.indices)

    def __getitem__(self, index):
        day, start = self.indices[index]
        end = start + self.window
        future = self.bundle.panels[day, end:end + self.horizon]
        return (
            torch.tensor(self.bundle.panels[day, start:end], dtype=torch.float32),
            torch.tensor(future[:, :, 0].T, dtype=torch.float32),
            torch.tensor(future[:, :, -1].T, dtype=torch.float32),
        )


def load_forecast_bundle() -> ForecastBundle:
    temporal = pd.read_csv(KG_DIR / "temporal_5min.csv")
    chargers = [stable_id("Charger", scenario, f"{charger:02d}") for scenario in SCENARIOS for charger in range(1, 21)]
    charger_index = {value: idx for idx, value in enumerate(chargers)}
    features = TEMPORAL_FEATURES
    panels = np.zeros((14, 288, len(chargers), len(features)), dtype=np.float32)
    for row in temporal.itertuples(index=False):
        node = stable_id("Charger", row.Scenario, f"{int(row.Charger_ID):02d}")
        idx = charger_index.get(node)
        if idx is None:
            continue
        panels[int(row.Day_ID) - 1, int(row.Time_Bin), idx] = [getattr(row, name) for name in features]
    train = panels[np.asarray(TRAIN_DAYS) - 1]
    available = train[..., -1] > 0.5
    train_observed = train[available]
    mean = train_observed.mean(axis=0)
    std = train_observed.std(axis=0)
    std[std == 0] = 1.0
    normalized = panels.copy()
    normalized[..., :-1] = (panels[..., :-1] - mean[:-1]) / std[:-1]
    normalized[..., :-1] *= panels[..., -1:]
    normalized[..., -1] = panels[..., -1]
    panels = normalized.astype(np.float32)

    episode = pd.read_csv(EPISODE_DIR / "episode_all.csv")
    episode = episode[episode["Day_ID"].isin(TRAIN_DAYS)]
    rated = episode.groupby(["Scenario", "Charger_ID"])["Rated_Power_kW"].max()
    static = np.zeros((len(chargers), 5), dtype=np.float32)
    for scenario_index, scenario in enumerate(SCENARIOS):
        for charger in range(1, 21):
            idx = charger_index[stable_id("Charger", scenario, f"{charger:02d}")]
            static[idx, scenario_index] = 1.0
            static[idx, 4] = float(rated.get((scenario, charger), 0.0))
    if static[:, 4].max() > 0:
        static[:, 4] /= static[:, 4].max()

    correlations = pd.read_csv(KG_DIR / "correlation_edges.csv")
    source, target, weights = [], [], []
    for idx in range(len(chargers)):
        source.append(idx); target.append(idx); weights.append(1.0)
    for row in correlations.itertuples(index=False):
        if row.source in charger_index and row.target in charger_index:
            a, b = charger_index[row.source], charger_index[row.target]
            source.extend([a, b]); target.extend([b, a]); weights.extend([float(row.weight), float(row.weight)])
    return ForecastBundle(
        panels=panels,
        static=static,
        edge_index=np.asarray([source, target], dtype=np.int64),
        edge_weight=np.asarray(weights, dtype=np.float32),
        days=np.arange(1, 15),
        charger_ids=chargers,
        feature_names=features,
        mean=mean,
        std=std,
    )


def preprocessing_manifest(bundle: EpisodeBundle) -> dict:
    source_hashes = json.loads((KG_DIR / "source_hashes.json").read_text(encoding="utf-8"))
    return {
        "numeric_features": NUMERIC_FEATURES,
        "temporal_features": TEMPORAL_FEATURES,
        "relation_features": RELATION_FEATURES,
        "numeric_scaler": {"mean": bundle.scaler.mean_.tolist(), "scale": bundle.scaler.scale_.tolist()},
        "temporal_scaler": {"mean": bundle.temporal_scaler.mean_.tolist(), "scale": bundle.temporal_scaler.scale_.tolist()},
        "relation_maps": bundle.relation_maps,
        "fit_days": list(TRAIN_DAYS),
        "validation_days": list(VAL_DAYS),
        "test_days": list(TEST_DAYS),
        "graph_version": "2.0",
        "raw_file_hashes": source_hashes,
    }
