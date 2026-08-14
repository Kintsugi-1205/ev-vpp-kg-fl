"""Dataset adapters and leakage-safe temporal windows for KGv4.

The loader keeps the data contract deliberately small: matrices are keyed by
their explicit station IDs and all external paths are validated by
``RuntimeConfig``. Both ST-EVCDP and UrbanEV are normalized into ``STData``;
the latter has no adjacency file, so its graph is explicitly self-loop only.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np
import torch
from torch.utils.data import Dataset

from ..config import RuntimeConfig


STATIC_FEATURE_NAMES = (
    "count", "fast_count", "slow_count", "area", "CBD", "dynamic_pricing",
    "station_max_power_kW", "grid_max_capacity_MW",
)


@dataclass
class STData:
    station_ids: list[str]
    feature_names: list[str]
    x: np.ndarray
    occupancy: np.ndarray
    edge_index: np.ndarray
    edge_weight: np.ndarray
    static: np.ndarray
    timestamps: list[str]
    metadata: dict[str, object]


@dataclass
class WindowScaler:
    feature_mean: np.ndarray
    feature_std: np.ndarray
    target_mean: float
    target_std: float

    @classmethod
    def fit(cls, data: STData, train_end: int) -> "WindowScaler":
        if train_end <= 0 or train_end > data.x.shape[0]:
            raise ValueError("train_end must be inside the dataset")
        source = np.nan_to_num(data.x[:train_end], nan=0.0, posinf=0.0, neginf=0.0)
        feature_mean = source.mean(axis=(0, 1)).astype(np.float32)
        feature_std = np.maximum(source.std(axis=(0, 1)), 1e-4).astype(np.float32)
        target = np.nan_to_num(data.occupancy[:train_end], nan=0.0, posinf=0.0, neginf=0.0)
        return cls(feature_mean, feature_std, float(target.mean()), max(float(target.std()), 1e-4))

    def transform_x(self, value: np.ndarray) -> np.ndarray:
        result = (np.nan_to_num(value, nan=0.0, posinf=0.0, neginf=0.0) - self.feature_mean) / self.feature_std
        return result.astype(np.float32)

    def transform_y(self, value: np.ndarray) -> np.ndarray:
        return ((np.nan_to_num(value, nan=0.0, posinf=0.0, neginf=0.0) - self.target_mean) / self.target_std).astype(np.float32)

    def inverse_y(self, value: np.ndarray) -> np.ndarray:
        return (np.asarray(value, dtype=np.float32) * self.target_std + self.target_mean).astype(np.float32)

    def to_dict(self) -> dict[str, object]:
        return {"feature_mean": self.feature_mean.tolist(), "feature_std": self.feature_std.tolist(), "target_mean": self.target_mean, "target_std": self.target_std}


def _parse_float(value: str | None) -> float:
    if value is None or value.strip() in {"", "null", "None", "nan", "NaN"}:
        return 0.0
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return 0.0
    return parsed if math.isfinite(parsed) else 0.0


def _matrix(path: Path, *, first_column: bool = True) -> tuple[np.ndarray, list[str], list[str]]:
    """Read a timestamp-by-station matrix without materializing CSV strings."""
    if not path.exists():
        raise FileNotFoundError(path)
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            header = [cell.strip() for cell in next(reader)]
        except StopIteration as exc:
            raise ValueError(f"empty dataset file: {path}") from exc
        ids = header[1:] if first_column else header
        timestamps: list[str] = []
        values: list[list[float]] = []
        for row in reader:
            if not row:
                continue
            timestamps.append(row[0].strip() if first_column else str(len(values)))
            cells = row[1:] if first_column else row
            values.append([_parse_float(cells[index] if index < len(cells) else None) for index in range(len(ids))])
    if not values:
        raise ValueError(f"dataset file has no data rows: {path}")
    return np.asarray(values, dtype=np.float32), [str(value) for value in ids], timestamps


def _matrix_rows_with_timestamps(path: Path, station_ids: Sequence[str]) -> tuple[np.ndarray, list[str]]:
    """Read a headerless CSV shard using IDs from its first shard."""
    timestamps: list[str] = []
    values: list[list[float]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        for row in reader:
            if not row:
                continue
            timestamps.append(row[0].strip())
            cells = row[1:]
            values.append([_parse_float(cells[index] if index < len(cells) else None) for index in range(len(station_ids))])
    if not values:
        raise ValueError(f"dataset shard has no data rows: {path}")
    return np.asarray(values, dtype=np.float32), timestamps


def _matrix_rows(path: Path, station_ids: Sequence[str]) -> np.ndarray:
    values, _ = _matrix_rows_with_timestamps(path, station_ids)
    return values


def _shard_paths(root: Path, name: str) -> list[Path] | None:
    source = Path(name)
    suffix = source.suffix or ".csv"
    pattern = f"{source.stem}.part-*.{suffix.lstrip('.')}"
    parts = sorted(
        root.glob(pattern),
        key=lambda path: int(path.name.rsplit(".part-", 1)[1].rsplit(".", 1)[0]),
    )
    if not parts:
        return None
    expected_names = [f"{source.stem}.part-{index:03d}{suffix}" for index in range(1, len(parts) + 1)]
    actual_names = [part.name for part in parts]
    if actual_names != expected_names:
        raise ValueError(f"dataset shards for {name} must be contiguous: {actual_names}")
    return parts


def _matrix_with_shards(root: Path, name: str) -> tuple[np.ndarray, list[str], list[str]] | None:
    """Load a normal CSV or its row-preserving ``name.part-NNN.csv`` set.

    The first shard contains the original header and subsequent shards contain
    data rows only. Concatenating the shard bytes in numeric order reproduces
    the original CSV exactly, while the loader keeps the original matrix API.
    """
    path = root / name
    if path.exists():
        return _matrix(path)
    parts = _shard_paths(root, name)
    if not parts:
        return None
    first, station_ids, timestamps = _matrix(parts[0])
    values = [first]
    for part in parts[1:]:
        chunk, chunk_timestamps = _matrix_rows_with_timestamps(part, station_ids)
        values.append(chunk)
        timestamps.extend(chunk_timestamps)
    return np.concatenate(values, axis=0), station_ids, timestamps


def _sharded_matrix(root: Path, name: str) -> tuple[np.ndarray, list[str]] | None:
    loaded = _matrix_with_shards(root, name)
    if loaded is None:
        return None
    value, station_ids, _ = loaded
    return value, station_ids


def _static(path: Path, station_ids: Sequence[str]) -> np.ndarray:
    result = np.zeros((len(station_ids), len(STATIC_FEATURE_NAMES)), dtype=np.float32)
    if not path.exists():
        return result
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            header = [cell.strip() for cell in next(reader)]
        except StopIteration:
            return result
        index = {name: position for position, name in enumerate(header)}
        station_index = {station: row for row, station in enumerate(station_ids)}
        aliases = {"count": ("count", "pile_count"), "station_max_power_kW": ("station_max_power_kW", "max_power")}
        for row in reader:
            if not row:
                continue
            values = {name: row[position] for name, position in index.items() if position < len(row)}
            station = str(values.get("station_id", values.get("grid", row[0]))).strip()
            if station not in station_index:
                continue
            target = station_index[station]
            for column, name in enumerate(STATIC_FEATURE_NAMES):
                candidates = aliases.get(name, (name,))
                result[target, column] = next((_parse_float(values.get(candidate)) for candidate in candidates if candidate in values), 0.0)
    scale = np.maximum(np.nanmax(np.abs(result), axis=0), 1.0)
    return np.nan_to_num(result / scale).astype(np.float32)


def _time_features(timestamps: Sequence[str]) -> np.ndarray:
    result = np.zeros((len(timestamps), 2), dtype=np.float32)
    for row, value in enumerate(timestamps):
        hour = float(row % 24)
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            hour = parsed.hour + parsed.minute / 60.0 + parsed.second / 3600.0
        except (TypeError, ValueError):
            pass
        phase = 2.0 * np.pi * (hour % 24.0) / 24.0
        result[row] = (np.sin(phase), np.cos(phase))
    return result


def _self_loops(station_ids: Sequence[str]) -> tuple[np.ndarray, np.ndarray]:
    indices = np.arange(len(station_ids), dtype=np.int64)
    return np.stack([indices, indices]), np.ones(len(station_ids), dtype=np.float32)


def _edges(path: Path, station_ids: Sequence[str]) -> tuple[np.ndarray, np.ndarray, str]:
    if not path.exists():
        edge_index, edge_weight = _self_loops(station_ids)
        return edge_index, edge_weight, "self_loop_missing_dataset_topology"
    matrix, columns, _ = _matrix(path)
    column_index = {station: index for index, station in enumerate(columns)}
    station_index = {station: index for index, station in enumerate(station_ids)}
    src: list[int] = []
    dst: list[int] = []
    weight: list[float] = []
    for row_index, row in enumerate(matrix):
        if row_index >= len(columns):
            break
        source_id = columns[row_index]
        if source_id not in station_index:
            continue
        for target_id, target_column in column_index.items():
            if target_id not in station_index or target_column >= row.shape[0]:
                continue
            value = float(row[target_column])
            if value > 0:
                src.append(station_index[source_id])
                dst.append(station_index[target_id])
                weight.append(value)
    if not src:
        edge_index, edge_weight = _self_loops(station_ids)
        return edge_index, edge_weight, "self_loop_empty_dataset_topology"
    return np.asarray([src, dst], dtype=np.int64), np.asarray(weight, dtype=np.float32), "dataset_adjacency"


def _aligned_matrix(root: Path, names: Iterable[str], reference: np.ndarray, station_ids: list[str]) -> tuple[np.ndarray, str]:
    for name in names:
        loaded = _matrix_with_shards(root, name)
        if loaded is not None:
            value, ids, _ = loaded
            if ids != station_ids:
                raise ValueError(f"station IDs differ between occupancy.csv and {name} shards")
            source = f"{name} shards" if not (root / name).exists() else name
            return value[:reference.shape[0]], source
    return np.zeros_like(reference), "derived_zero"


def load_st_data(config: RuntimeConfig | None = None, dataset_name: str = "ST-EVCDP") -> STData:
    config = config or RuntimeConfig.default()
    root = config.dataset("source", "shenzhen", dataset_name)
    occupancy_data = _matrix_with_shards(root, "occupancy.csv")
    if occupancy_data is None:
        raise FileNotFoundError(root / "occupancy.csv")
    occupancy, station_ids, timestamps = occupancy_data
    price, price_source = _aligned_matrix(root, ("price.csv", "e_price.csv"), occupancy, station_ids)
    volume, volume_source = _aligned_matrix(root, ("volume.csv",), occupancy, station_ids)
    duration, duration_source = _aligned_matrix(root, ("duration.csv",), occupancy, station_ids)
    length = min(occupancy.shape[0], price.shape[0], volume.shape[0], duration.shape[0])
    occupancy, price, volume, duration = (value[:length] for value in (occupancy, price, volume, duration))
    timestamps = timestamps[:length]
    time = _time_features(timestamps)
    static_name = "inf.csv" if (root / "inf.csv").exists() else "information.csv"
    static = _static(root / static_name, station_ids)
    edge_index, edge_weight, topology_source = _edges(root / "adj.csv", station_ids)
    features = [occupancy, price, volume]
    feature_names = ["occupancy", "price", "volume"]
    if duration_source != "derived_zero" or dataset_name != "ST-EVCDP":
        features.append(duration)
        feature_names.append("duration")
    repeated_time = np.broadcast_to(time[:, None, :], (length, len(station_ids), 2))
    features.extend([repeated_time[..., 0], repeated_time[..., 1]])
    feature_names.extend(["time_sin", "time_cos"])
    x = np.stack(features, axis=-1).astype(np.float32)
    return STData(
        station_ids=[str(value) for value in station_ids],
        feature_names=feature_names,
        x=np.nan_to_num(x),
        occupancy=np.nan_to_num(occupancy.astype(np.float32)),
        edge_index=edge_index,
        edge_weight=np.nan_to_num(edge_weight.astype(np.float32)),
        static=static,
        timestamps=timestamps,
        metadata={
            "dataset": dataset_name,
            "rows": length,
            "stations": len(station_ids),
            "topology_source": topology_source,
            "static_source": static_name,
            "price_source": price_source,
            "volume_source": volume_source,
            "duration_source": duration_source,
            "timestamp_start": timestamps[0] if timestamps else "",
            "timestamp_end": timestamps[-1] if timestamps else "",
        },
    )


def make_window_starts(data_length: int, window: int, horizon: int, stride: int = 1) -> list[int]:
    if window <= 0 or horizon <= 0 or stride <= 0:
        raise ValueError("window, horizon and stride must be positive")
    last = data_length - window - horizon + 1
    if last <= 0:
        raise ValueError("dataset is shorter than window + horizon")
    return list(range(0, last, stride))


def split_window_starts(data_length: int, window: int, horizon: int, stride: int = 1, *, train_fraction: float = 0.7, validation_fraction: float = 0.15) -> dict[str, list[int]]:
    if not 0 < train_fraction < 1 or not 0 < validation_fraction < 1 or train_fraction + validation_fraction >= 1:
        raise ValueError("invalid temporal split fractions")
    train_boundary = int(data_length * train_fraction)
    validation_boundary = int(data_length * (train_fraction + validation_fraction))
    max_start = data_length - window - horizon

    def bounded(start: int, end: int) -> list[int]:
        return list(range(max(0, start), min(max_start, end) + 1, stride))

    result = {
        "train": bounded(0, train_boundary - horizon - window),
        "validation": bounded(train_boundary + horizon, validation_boundary - horizon - window),
        "test": bounded(validation_boundary + horizon, max_start),
    }
    if any(not value for value in result.values()):
        raise ValueError(f"temporal split has an empty partition: { {key: len(value) for key, value in result.items()} }")
    return result


class TemporalWindowDataset(Dataset[tuple[torch.Tensor, torch.Tensor]]):
    def __init__(self, data: STData, starts: Sequence[int], window: int, horizon: int, scaler: WindowScaler):
        self.data = data
        self.starts = list(starts)
        self.window = window
        self.horizon = horizon
        self.scaler = scaler

    def __len__(self) -> int:
        return len(self.starts)

    def __getitem__(self, index: int) -> tuple[torch.Tensor, torch.Tensor]:
        start = self.starts[index]
        x = self.scaler.transform_x(self.data.x[start:start + self.window])
        y = self.scaler.transform_y(self.data.occupancy[start + self.window:start + self.window + self.horizon])
        return torch.from_numpy(x), torch.from_numpy(y)

    def sample_keys(self) -> list[str]:
        return [f"station-set|{self.data.timestamps[start]}|{self.horizon}" for start in self.starts]


def make_windows(data: STData, window: int = 24, horizon: int = 6, stride: int = 1) -> tuple[np.ndarray, np.ndarray, list[str]]:
    starts = make_window_starts(data.x.shape[0], window, horizon, stride)
    xs = [data.x[start:start + window] for start in starts]
    ys = [data.occupancy[start + window:start + window + horizon].T for start in starts]
    keys = [f"station-set|{data.timestamps[start]}|{horizon}" for start in starts]
    return np.stack(xs).astype(np.float32), np.stack(ys).astype(np.float32), keys
