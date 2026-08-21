"""ST-GNN 时空图数据加载器（适配项目）。

从深圳 ST-EVCDP 数据构造时空图数据集，供 SpatioTemporalGNN 训练与推理。
基于 VirtualPowerGrid/st_gnn/data_loader.py，适配项目路径并持久化归一化常量。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]  # ev_charging/forecasting → AI4S
DATA_DIR = ROOT / "data" / "shenzhen_st_evcdp"


def _read_matrix_csv(path: Path) -> tuple[np.ndarray, list[str]]:
    """读 [T, N] 或 [N, N] 矩阵 CSV，首列时间/站ID 为索引。"""
    df = pd.read_csv(path, index_col=0)
    ids = [str(x) for x in df.columns]
    return df.values.astype(np.float32), ids


def _time_encoding(time_csv: Path, num_steps: int) -> np.ndarray:
    """从 time.csv 的 hour/minute 列生成日周期编码 [T, 2]。"""
    df = pd.read_csv(time_csv)
    # 找 hour/minute 列
    hour_col = "hour" if "hour" in df.columns else df.columns[3]
    minute_col = "minute" if "minute" in df.columns else df.columns[4]
    hours = df[hour_col].values[:num_steps].astype(float)
    minutes = df[minute_col].values[:num_steps].astype(float)
    h = hours + minutes / 60.0
    return np.stack([np.sin(2 * np.pi * h / 24), np.cos(2 * np.pi * h / 24)], axis=1).astype(np.float32)


def build_static_features(info_csv: Path, station_ids: list[str]) -> tuple[np.ndarray, list[str]]:
    """从 information.csv 构造站静态属性 [N, 6]。"""
    df = pd.read_csv(info_csv)
    # 按 grid 列对齐 station_ids
    df["grid"] = df["grid"].astype(str)
    df = df.set_index("grid")

    cols = ["count", "fast_count", "slow_count", "area", "CBD", "dynamic_pricing"]
    static = np.zeros((len(station_ids), len(cols)), dtype=np.float32)
    for i, sid in enumerate(station_ids):
        if sid in df.index:
            row = df.loc[sid]
            for j, c in enumerate(cols):
                val = row.get(c, 0)
                static[i, j] = float(val) if pd.notna(val) else 0.0
    # 按各列 max 归一化
    maxs = static.max(axis=0)
    maxs[maxs == 0] = 1.0
    static = static / maxs
    return static, cols


@dataclass
class SpatioTemporalData:
    """时空图数据集。"""
    x_train: np.ndarray   # [B, W, N, F]
    y_train: np.ndarray   # [B, N, horizon]
    x_val: np.ndarray
    y_val: np.ndarray
    x_test: np.ndarray
    y_test: np.ndarray
    static: np.ndarray    # [N, S]
    edge_index: np.ndarray  # [2, E]
    edge_weight: np.ndarray  # [E]
    station_ids: list[str]
    occ_mean: float
    occ_std: float
    norm_stats: dict  # 所有归一化常量，供推理用


def build_spatiotemporal_dataset(
    window: int = 24,
    horizon: int = 6,
    max_steps: int | None = 5000,
    data_dir: Path | None = None,
) -> SpatioTemporalData:
    """构造时空图数据集。

    Args:
        window: 输入历史步数
        horizon: 预测跨度
        max_steps: 只用前多少个时刻
        data_dir: 数据目录
    """
    d = data_dir or DATA_DIR

    occupancy, station_ids = _read_matrix_csv(d / "occupancy.csv")
    price, _ = _read_matrix_csv(d / "price.csv")
    adj, adj_ids = _read_matrix_csv(d / "adj.csv")
    volume, _ = _read_matrix_csv(d / "volume.csv")
    duration, _ = _read_matrix_csv(d / "duration.csv")
    distance, _ = _read_matrix_csv(d / "distance.csv")

    T_all, N = occupancy.shape
    T = min(max_steps, T_all) if max_steps else T_all
    occupancy = occupancy[:T]
    price = price[:T]
    volume = volume[:T]
    duration = duration[:T]

    time_enc = _time_encoding(d / "time.csv", T)
    static, static_cols = build_static_features(d / "information.csv", station_ids)

    # ── 归一化 ──
    occ_mean = float(occupancy.mean())
    occ_std = float(occupancy.std() + 1e-6)
    occ_norm = (occupancy - occ_mean) / occ_std

    price_mean, price_std = float(price.mean()), float(price.std() + 1e-6)
    vol_mean, vol_std = float(volume.mean()), float(volume.std() + 1e-6)
    dur_mean, dur_std = float(duration.mean()), float(duration.std() + 1e-6)

    price_norm = (price - price_mean) / price_std
    vol_norm = (volume - vol_mean) / vol_std
    dur_norm = (duration - dur_mean) / dur_std

    # 差分特征
    occ_delta = np.zeros_like(occ_norm)
    occ_delta[1:] = occ_norm[1:] - occ_norm[:-1]
    occ_delta_std = float(occ_delta.std() + 1e-6)
    occ_delta = occ_delta / occ_delta_std

    vol_delta = np.zeros_like(vol_norm)
    vol_delta[1:] = vol_norm[1:] - vol_norm[:-1]
    vol_delta_std = float(vol_delta.std() + 1e-6)
    vol_delta = vol_delta / vol_delta_std

    # 动态特征 [T, N, 8]
    F_dyn = 8
    dyn = np.zeros((T, N, F_dyn), dtype=np.float32)
    dyn[:, :, 0] = occ_norm
    dyn[:, :, 1] = price_norm
    dyn[:, :, 2] = vol_norm
    dyn[:, :, 3] = dur_norm
    dyn[:, :, 4] = time_enc[:, 0:1].repeat(N, axis=1) if time_enc.shape[1] > 0 else 0
    dyn[:, :, 5] = time_enc[:, 1:2].repeat(N, axis=1) if time_enc.shape[1] > 1 else 0
    dyn[:, :, 6] = occ_delta
    dyn[:, :, 7] = vol_delta

    # ── 图结构 ──
    # adj 非零即连边
    src, dst = np.where(adj != 0)
    # 加自环
    self_loops = np.arange(N)
    edge_src = np.concatenate([src, self_loops])
    edge_dst = np.concatenate([dst, self_loops])
    edge_index = np.stack([edge_src, edge_dst]).astype(np.int64)

    # 距离高斯核权重
    sigma2 = float(np.mean(distance[distance > 0] ** 2)) if (distance > 0).any() else 1.0
    edge_weight_dist = np.exp(-distance[src, dst] ** 2 / sigma2)
    edge_weight = np.concatenate([edge_weight_dist, np.ones(N)]).astype(np.float32)

    # ── 滑动窗口构造样本 ──
    samples_x, samples_y = [], []
    for start in range(T - window - horizon + 1):
        x = dyn[start : start + window]  # [W, N, F]
        y = occ_norm[start + window : start + window + horizon]  # [horizon, N]
        samples_x.append(x)
        samples_y.append(y.T)  # [N, horizon]

    x_all = np.array(samples_x, dtype=np.float32)
    y_all = np.array(samples_y, dtype=np.float32)

    # 时间序列切分 0.7/0.15/0.15
    n_total = len(x_all)
    n_train = int(n_total * 0.7)
    n_val = int(n_total * 0.15)

    norm_stats = {
        "occ_mean": occ_mean,
        "occ_std": occ_std,
        "price_mean": price_mean, "price_std": price_std,
        "vol_mean": vol_mean, "vol_std": vol_std,
        "dur_mean": dur_mean, "dur_std": dur_std,
        "occ_delta_std": occ_delta_std,
        "vol_delta_std": vol_delta_std,
        "static_maxs": maxs.tolist() if 'maxs' in dir() else [1.0] * len(static_cols),
        "static_cols": static_cols,
        "station_ids": station_ids,
        "N": N,
        "window": window,
        "horizon": horizon,
        "F_dyn": F_dyn,
        "static_dim": len(static_cols),
    }

    return SpatioTemporalData(
        x_train=x_all[:n_train], y_train=y_all[:n_train],
        x_val=x_all[n_train : n_train + n_val], y_val=y_all[n_train : n_train + n_val],
        x_test=x_all[n_train + n_val :], y_test=y_all[n_train + n_val :],
        static=static.astype(np.float32),
        edge_index=edge_index,
        edge_weight=edge_weight,
        station_ids=station_ids,
        occ_mean=occ_mean,
        occ_std=occ_std,
        norm_stats=norm_stats,
    )
