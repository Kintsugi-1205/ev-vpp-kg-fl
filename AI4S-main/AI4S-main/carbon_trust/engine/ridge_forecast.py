"""NumPy Ridge 碳强度预测模型（生产级）。

职责：
- 在真实 NESO/NASA 统一表上训练 Ridge 回归模型；
- 模型可序列化保存并重新加载；
- 用于未来 24 小时碳强度推理和充电时段选择。

依赖注入：
    NumpyRidgeModel 只依赖 numpy/pandas，不感知文件路径；
    路径由调用方（如 RealPipelineService）注入。

Apple Silicon 加速：NumPy 线性代数在 macOS 上使用 Accelerate 框架。
"""

from __future__ import annotations

import pickle
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from carbon_trust.engine.pipeline_metrics import regression_metrics


class ModelError(RuntimeError):
    """模型未训练、类型错误或参数错误。"""


class NumpyRidgeModel:
    """透明可复现的 NumPy Ridge 回归模型。"""

    def __init__(self, alpha: float = 1.0) -> None:
        self.alpha = float(alpha)
        self.columns: list[str] = []
        self.medians: np.ndarray | None = None
        self.mean: np.ndarray | None = None
        self.scale: np.ndarray | None = None
        self.coef: np.ndarray | None = None

    def _transform(self, frame: pd.DataFrame, fit: bool = False) -> np.ndarray:
        values = frame[self.columns].apply(pd.to_numeric, errors="coerce").to_numpy(float)
        if fit:
            self.medians = np.nanmedian(values, axis=0)
            self.medians = np.where(np.isfinite(self.medians), self.medians, 0.0)
            self.mean = np.nanmean(np.where(np.isfinite(values), values, self.medians), axis=0)
            self.scale = np.nanstd(np.where(np.isfinite(values), values, self.medians), axis=0)
            self.scale = np.where(self.scale > 1e-9, self.scale, 1.0)
        if self.medians is None or self.mean is None or self.scale is None:
            raise ModelError("模型必须先 fit 才能 transform")
        values = np.where(np.isfinite(values), values, self.medians)
        return (values - self.mean) / self.scale

    def fit(self, frame: pd.DataFrame, target: pd.Series, columns: list[str]) -> None:
        if not columns:
            raise ModelError("特征列不能为空")
        self.columns = list(columns)
        x = self._transform(frame, fit=True)
        x = np.column_stack([np.ones(len(x)), x])
        y = pd.to_numeric(target, errors="coerce").to_numpy(float)
        valid = np.isfinite(y)
        if valid.sum() < 2:
            raise ModelError("有效训练样本不足")
        reg = np.eye(x.shape[1]) * self.alpha
        reg[0, 0] = 0.0
        self.coef = np.linalg.solve(x[valid].T @ x[valid] + reg, x[valid].T @ y[valid])

    def predict(self, frame: pd.DataFrame) -> np.ndarray:
        if self.coef is None:
            raise ModelError("模型尚未训练")
        x = self._transform(frame)
        return np.column_stack([np.ones(len(x)), x]) @ self.coef

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as handle:
            pickle.dump(self, handle)

    @classmethod
    def load(cls, path: Path) -> "NumpyRidgeModel":
        with path.open("rb") as handle:
            model = pickle.load(handle)
        if not isinstance(model, cls):
            raise ModelError(f"非预期的模型类型: {type(model)}")
        return model


def select_features(frame: pd.DataFrame) -> list[str]:
    """从统一表中选择可用的预测特征。"""
    base = [
        "intensity_forecast", "hour_sin", "hour_cos", "dow_sin", "dow_cos",
        "T2M", "WS10M", "ALLSKY_SFC_SW_DWN", "RH2M", "PS", "CLOUD_AMT", "renewable_pct",
    ]
    fuel = sorted(column for column in frame.columns if column.startswith("fuel_"))
    return [column for column in base + fuel if column in frame.columns]


def train_and_evaluate(
    unified: pd.DataFrame,
    columns: list[str] | None = None,
    alpha: float = 1.0,
    train_ratio: float = 0.8,
) -> tuple[NumpyRidgeModel, dict[str, Any]]:
    """在统一表上训练并评估模型。

    Args:
        unified: 含 intensity_actual 的统一建模表。
        columns: 特征列；为 None 时由 select_features 推导。
        alpha: Ridge 正则化系数。
        train_ratio: 训练集比例（按时间顺序切分）。

    Returns:
        (训练完成的模型, 评估指标 dict)。
    """
    target = unified["intensity_actual"]
    usable = unified[target.notna()].copy()
    if usable.empty:
        raise ModelError("统一表中没有带实际碳强度的样本")
    split = max(1, int(len(usable) * train_ratio))
    train, test = usable.iloc[:split], usable.iloc[split:]
    columns = columns or select_features(usable)

    model = NumpyRidgeModel(alpha=alpha)
    model.fit(train, train["intensity_actual"], columns)
    predictions = model.predict(test)
    metrics = regression_metrics(test["intensity_actual"], predictions)
    metrics.update({
        "train_rows": len(train),
        "test_rows": len(test),
        "feature_count": len(columns),
    })
    return model, metrics
