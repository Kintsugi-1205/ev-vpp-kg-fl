"""充电站占用率预测器（ST-GNN 推理服务）。

加载训练好的 ST-GNN 模型，根据当前时刻预测各充电站未来 30 分钟的占用数，
为推荐系统的 availability 维度提供真实预测数据。

推理流程：
1. 用最近 2 小时（24 步）的占用历史构造输入特征
2. ST-GNN 前向预测未来 6 步（30 分钟）的占用数
3. 可用桩数 = 总桩数 - 预测占用数
"""
from __future__ import annotations

import logging
import pickle
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = ROOT / "out" / "stgnn"


class OccupancyPredictor:
    """ST-GNN 充电站占用预测器。

    用训练好的模型预测各站未来占用数，供推荐系统 availability 维度使用。
    当模型不可用时（未训练），优雅降级为基于统计的估算。
    """

    def __init__(self, model_dir: Path | None = None) -> None:
        self.model_dir = model_dir or MODEL_DIR
        self.model = None
        self.artifact: dict | None = None
        self.norm_stats: dict | None = None
        self._torch = None
        self._loaded = False
        self._load()

    def _load(self) -> None:
        """尝试加载训练好的模型。失败则降级。"""
        model_path = self.model_dir / "stgnn_model.pt"
        artifact_path = self.model_dir / "stgnn_artifact.pkl"

        if not model_path.exists() or not artifact_path.exists():
            logger.info("ST-GNN 模型未找到（%s），占用预测将使用统计降级", self.model_dir)
            return

        try:
            import torch
            from ev_charging.forecasting.stgnn_models import SpatioTemporalGNN

            with open(artifact_path, "rb") as f:
                self.artifact = pickle.load(f)
            self.norm_stats = self.artifact["norm_stats"]

            # 构造模型并加载权重
            self.model = SpatioTemporalGNN(
                dyn_dim=self.norm_stats["F_dyn"],
                static_dim=self.norm_stats["static_dim"],
                embed_dim=0,
                hidden=160,
                gnn_layers=3,
                gru_layers=2,
                heads=8,
                horizon=self.norm_stats["horizon"],
                gnn_type="gat",
                delta_mode=True,
            )
            self.model.load_state_dict(torch.load(model_path, map_location="cpu", weights_only=True))
            self.model.eval()
            self._torch = torch
            self._loaded = True
            logger.info("ST-GNN 模型加载成功（%d 站）", self.norm_stats["N"])
        except Exception as exc:
            logger.warning("ST-GNN 模型加载失败(%s)，使用统计降级", type(exc).__name__)

    @property
    def available(self) -> bool:
        """模型是否可用。"""
        return self._loaded

    def predict_all_stations(
        self, occupancy_history: np.ndarray, time_hours: np.ndarray
    ) -> Optional[np.ndarray]:
        """用 ST-GNN 预测所有站未来 horizon 步的占用数。

        Args:
            occupancy_history: [window, N] 最近 window 步的占用数（真实尺度）
            time_hours: [window] 每步的 hour（0-24）

        Returns:
            [horizon, N] 预测占用数（真实尺度），或 None（模型不可用）
        """
        if not self._loaded:
            return None

        torch = self._torch
        ns = self.norm_stats
        window = ns["window"]
        horizon = ns["horizon"]
        N = ns["N"]

        if occupancy_history.shape[0] < window or occupancy_history.shape[1] != N:
            logger.warning("占用历史形状不匹配: %s, 需要 [%d, %d]", occupancy_history.shape, window, N)
            return None

        occ = occupancy_history[-window:]  # [window, N]

        # 构造 8 维动态特征（和训练时一致）
        occ_norm = (occ - ns["occ_mean"]) / ns["occ_std"]

        # time encoding
        h = time_hours[-window:]
        time_sin = np.sin(2 * np.pi * h / 24)
        time_cos = np.cos(2 * np.pi * h / 24)

        # 差分
        occ_delta = np.zeros_like(occ_norm)
        occ_delta[1:] = occ_norm[1:] - occ_norm[:-1]
        occ_delta = occ_delta / ns.get("occ_delta_std", 1.0)

        # 其他动态特征用 0 填充（price/volume/duration 无法实时获取，不影响占用预测主线）
        dyn = np.zeros((window, N, ns["F_dyn"]), dtype=np.float32)
        dyn[:, :, 0] = occ_norm
        dyn[:, :, 4] = time_sin[:, None]
        dyn[:, :, 5] = time_cos[:, None]
        dyn[:, :, 6] = occ_delta

        x = torch.from_numpy(dyn).unsqueeze(0)  # [1, window, N, F]
        static = torch.from_numpy(self.artifact["static"])
        edge_index = torch.from_numpy(self.artifact["edge_index"])
        edge_weight = torch.from_numpy(self.artifact["edge_weight"])

        with torch.no_grad():
            pred_norm = self.model(x, static, edge_index, embedding=None, edge_weight=edge_weight)
        pred_norm = pred_norm.squeeze(0).cpu().numpy()  # [N, horizon]

        # 反归一化
        pred_real = pred_norm * ns["occ_std"] + ns["occ_mean"]  # [N, horizon]
        pred_real = np.clip(pred_real, 0, None)  # 占用不能为负

        return pred_real.T  # [horizon, N]

    def predict_station_occupancy(
        self, station_idx: int, occupancy_history: np.ndarray, time_hours: np.ndarray
    ) -> Optional[np.ndarray]:
        """预测单个站未来 horizon 步的占用数。

        Returns:
            [horizon] 占用数预测，或 None
        """
        pred = self.predict_all_stations(occupancy_history, time_hours)
        if pred is None:
            return None
        return pred[:, station_idx]

    def available_connectors(
        self,
        station_idx: int,
        connector_count: int,
        occupancy_history: np.ndarray,
        time_hours: np.ndarray,
        lead_steps: int = 3,
    ) -> int:
        """预测指定站未来 lead_steps 步后的可用桩数。

        Args:
            station_idx: 站在 station_ids 中的索引
            connector_count: 该站总桩数
            occupancy_history: [window, N] 占用历史
            time_hours: [window] 时间
            lead_steps: 预测第几步（1=5min, 3=15min, 6=30min）

        Returns:
            预测可用桩数（clip 到 [0, connector_count]）
        """
        pred = self.predict_station_occupancy(station_idx, occupancy_history, time_hours)
        if pred is not None and lead_steps <= len(pred):
            occ = float(pred[lead_steps - 1])
            return max(0, min(connector_count, connector_count - round(occ)))
        return connector_count  # 降级：假设全可用


class StatisticalOccupancyEstimator:
    """统计降级：当 ST-GNN 不可用时，用历史均值估算占用。

    从深圳数据按小时统计平均占用率，作为 fallback。
    """

    def __init__(self, data_dir: Path | None = None) -> None:
        data_dir = data_dir or (ROOT / "data" / "shenzhen_st_evcdp")
        occ_csv = data_dir / "occupancy.csv"
        info_csv = data_dir / "information.csv"
        self._hourly_occ_ratio: dict[int, float] = {}
        self._station_count: dict[int, int] = {}

        if occ_csv.exists() and info_csv.exists():
            try:
                occ = pd.read_csv(occ_csv, index_col=0)
                info = pd.read_csv(info_csv)
                # 解析时间戳拿 hour
                ts = pd.to_datetime(occ.index, errors="coerce")
                hours = ts.hour
                info["grid"] = info["grid"].astype(str)
                count_map = dict(zip(info["grid"].astype(str), info["count"]))

                # 按 hour 算平均占用率（占用/总桩数）
                for h in range(24):
                    mask = hours == h
                    if mask.sum() > 0:
                        total_occ = occ[mask].sum().sum()
                        total_piles = sum(
                            count_map.get(c, 0) for c in occ.columns
                        ) * mask.sum()
                        if total_piles > 0:
                            self._hourly_occ_ratio[h] = float(total_occ / total_piles)
                # 站桩数
                for _, row in info.iterrows():
                    self._station_count[int(row["grid"])] = int(row["count"])
                logger.info("统计占用估算器初始化: %d 小时模式, %d 站", len(self._hourly_occ_ratio), len(self._station_count))
            except Exception as exc:
                logger.warning("统计估算器初始化失败: %s", exc)

    def estimate_available(self, hour: int, connector_count: int, seed: int = 0) -> int:
        """估算指定小时可用桩数。"""
        ratio = self._hourly_occ_ratio.get(hour, 0.5)
        rng = np.random.default_rng(seed + hour)
        # 加一点随机扰动
        ratio = max(0, min(1, ratio + rng.normal(0, 0.1)))
        occupied = round(connector_count * ratio)
        return max(0, connector_count - occupied)
