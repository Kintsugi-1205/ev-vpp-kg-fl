"""碳强度统计拟合模型

支持三种模式：
- ridge: Ridge回归（线性，可解释）
- gbr: GradientBoostingRegressor（非线性，高精度）
- hybrid: 物理模型先验 + 统计残差校正
"""

import json
import joblib
import numpy as np
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional, List
from sklearn.linear_model import Ridge
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import mean_squared_error, mean_absolute_error, r2_score

# 可选XGBoost支持
try:
    from xgboost import XGBRegressor
    HAS_XGBOOST = True
except ImportError:
    HAS_XGBOOST = False


class CarbonModel:
    """NASA气象→碳强度统计拟合模型
    
    支持ridge/gbr/hybrid三种建模模式，提供训练、预测、评估、
    特征重要性分析及模型持久化功能。
    
    Attributes:
        model: 底层sklearn模型实例
        scaler: StandardScaler实例（仅ridge模式使用）
        model_type: 模型类型标识 ("ridge" | "gbr" | "hybrid")
        feature_names: 特征名列表
        training_metrics: 训练集评估指标
        hyperparams: 模型超参数字典
    """

    VALID_MODEL_TYPES = ("ridge", "gbr", "hybrid", "xgb")

    def __init__(self):
        self.model = None
        self.scaler: Optional[StandardScaler] = None
        self.model_type: Optional[str] = None
        self.feature_names: Optional[List[str]] = None
        self.training_metrics: Optional[Dict[str, float]] = None
        self.hyperparams: Optional[Dict] = None
        self._trained_at: Optional[str] = None

    @property
    def is_trained(self) -> bool:
        """模型是否已完成训练"""
        return self.model is not None

    def train(
        self,
        X_train: np.ndarray,
        y_train: np.ndarray,
        model_type: str = "gbr",
        feature_names: Optional[List[str]] = None,
        **kwargs,
    ) -> Dict[str, float]:
        """训练模型
        
        Args:
            X_train: 特征矩阵 (n_samples, n_features)
            y_train: 目标碳强度 (n_samples,) gCO2/kWh
                     hybrid模式下应传入残差值 (ci_actual - ci_physical)
            model_type: "ridge" | "gbr" | "hybrid"
            feature_names: 特征名列表（用于解释性）
            **kwargs: 模型超参数覆盖
                - ridge: alpha (default 1.0)
                - gbr/hybrid: n_estimators (300), max_depth (5),
                              learning_rate (0.05), random_state (42)

        Returns:
            训练集指标 {rmse, mae, r2}
            
        Raises:
            ValueError: model_type不合法或输入维度不匹配
        """
        # --- 输入验证 ---
        if model_type not in self.VALID_MODEL_TYPES:
            raise ValueError(
                f"model_type必须为 {self.VALID_MODEL_TYPES} 之一，收到: '{model_type}'"
            )
        X_train = np.asarray(X_train)
        y_train = np.asarray(y_train)
        if X_train.ndim != 2:
            raise ValueError(f"X_train必须为2D矩阵，收到shape: {X_train.shape}")
        if y_train.ndim != 1:
            raise ValueError(f"y_train必须为1D数组，收到shape: {y_train.shape}")
        if X_train.shape[0] != y_train.shape[0]:
            raise ValueError(
                f"样本数不匹配: X_train有{X_train.shape[0]}行，"
                f"y_train有{y_train.shape[0]}个元素"
            )

        self.model_type = model_type
        self.feature_names = (
            feature_names
            if feature_names is not None
            else [f"f{i}" for i in range(X_train.shape[1])]
        )

        # --- 构建模型 ---
        if model_type == "ridge":
            alpha = kwargs.get("alpha", 1.0)
            self.hyperparams = {"alpha": alpha}
            self.scaler = StandardScaler()
            X_scaled = self.scaler.fit_transform(X_train)
            self.model = Ridge(alpha=alpha)
            self.model.fit(X_scaled, y_train)

        elif model_type in ("gbr", "hybrid"):
            # hybrid模式下y_train应为残差(ci_actual - ci_physical)
            n_estimators = kwargs.get("n_estimators", 500)
            max_depth = kwargs.get("max_depth", 6)
            learning_rate = kwargs.get("learning_rate", 0.05)
            subsample = kwargs.get("subsample", 0.8)
            min_samples_leaf = kwargs.get("min_samples_leaf", 5)
            random_state = kwargs.get("random_state", 42)
            self.hyperparams = {
                "n_estimators": n_estimators,
                "max_depth": max_depth,
                "learning_rate": learning_rate,
                "subsample": subsample,
                "min_samples_leaf": min_samples_leaf,
                "random_state": random_state,
            }
            self.scaler = None
            self.model = GradientBoostingRegressor(
                n_estimators=n_estimators,
                max_depth=max_depth,
                learning_rate=learning_rate,
                subsample=subsample,
                min_samples_leaf=min_samples_leaf,
                random_state=random_state,
            )
            self.model.fit(X_train, y_train)

        elif model_type == "xgb":
            if not HAS_XGBOOST:
                raise ImportError(
                    "XGBoost未安装，请执行: pip install xgboost"
                )
            n_estimators = kwargs.get("n_estimators", 500)
            max_depth = kwargs.get("max_depth", 6)
            learning_rate = kwargs.get("learning_rate", 0.05)
            subsample = kwargs.get("subsample", 0.8)
            random_state = kwargs.get("random_state", 42)
            self.hyperparams = {
                "n_estimators": n_estimators,
                "max_depth": max_depth,
                "learning_rate": learning_rate,
                "subsample": subsample,
                "random_state": random_state,
            }
            self.scaler = None
            self.model = XGBRegressor(
                n_estimators=n_estimators,
                max_depth=max_depth,
                learning_rate=learning_rate,
                subsample=subsample,
                random_state=random_state,
                verbosity=0,
            )
            self.model.fit(X_train, y_train)

        # --- 计算训练指标 ---
        y_pred = self.predict(X_train)
        self.training_metrics = self.evaluate(y_train, y_pred)
        self._trained_at = datetime.now().isoformat(timespec="seconds")

        return self.training_metrics

    def predict(self, X: np.ndarray) -> np.ndarray:
        """预测碳强度
        
        Args:
            X: 特征矩阵 (n_samples, n_features)
            
        Returns:
            预测值数组 (gCO2/kWh)；hybrid模式返回残差预测值
            
        Raises:
            RuntimeError: 模型未训练
            ValueError: 输入维度不匹配
        """
        if not self.is_trained:
            raise RuntimeError("模型尚未训练，请先调用 train()")
        X = np.asarray(X)
        if X.ndim != 2:
            raise ValueError(f"X必须为2D矩阵，收到shape: {X.shape}")
        expected_features = len(self.feature_names)
        if X.shape[1] != expected_features:
            raise ValueError(
                f"特征数不匹配: 期望{expected_features}，收到{X.shape[1]}"
            )

        if self.model_type == "ridge":
            X_scaled = self.scaler.transform(X)
            return self.model.predict(X_scaled)
        else:
            return self.model.predict(X)

    def evaluate(self, y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, float]:
        """评估模型性能
        
        Args:
            y_true: 真实值数组
            y_pred: 预测值数组
            
        Returns:
            {rmse, mae, r2, max_error, mape}
        """
        y_true = np.asarray(y_true)
        y_pred = np.asarray(y_pred)

        rmse = float(np.sqrt(mean_squared_error(y_true, y_pred)))
        mae = float(mean_absolute_error(y_true, y_pred))
        r2 = float(r2_score(y_true, y_pred))
        max_err = float(np.max(np.abs(y_true - y_pred)))
        # MAPE: 使用max(|y_true|, 1)避免除零
        denom = np.maximum(np.abs(y_true), 1.0)
        mape = float(np.mean(np.abs(y_true - y_pred) / denom) * 100)

        return {
            "rmse": round(rmse, 4),
            "mae": round(mae, 4),
            "r2": round(r2, 6),
            "max_error": round(max_err, 4),
            "mape": round(mape, 4),
        }

    @property
    def feature_importance(self) -> Dict[str, float]:
        """获取特征重要性
        
        - ridge: 标准化后系数绝对值（归一化到0-1）
        - gbr/hybrid: feature_importances_
        
        Returns:
            {feature_name: importance} 按重要性降序排列
            
        Raises:
            RuntimeError: 模型未训练
        """
        if not self.is_trained:
            raise RuntimeError("模型尚未训练，请先调用 train()")

        if self.model_type == "ridge":
            raw = np.abs(self.model.coef_)
            # 归一化到[0, 1]
            total = raw.sum()
            importances = raw / total if total > 0 else raw
        else:
            importances = self.model.feature_importances_

        # 构建字典并按重要性降序
        imp_dict = {
            name: round(float(val), 6)
            for name, val in zip(self.feature_names, importances)
        }
        return dict(sorted(imp_dict.items(), key=lambda x: x[1], reverse=True))

    def save(self, path: str) -> None:
        """保存模型到文件
        
        - Ridge: 完全JSON可序列化（权重+scaler参数）
        - GBR/Hybrid: JSON元数据 + joblib序列化模型对象(.joblib)
        
        Args:
            path: 保存路径（JSON文件路径）
            
        Raises:
            RuntimeError: 模型未训练
        """
        if not self.is_trained:
            raise RuntimeError("模型尚未训练，无法保存")

        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        meta = {
            "model_type": self.model_type,
            "hyperparams": self.hyperparams,
            "training_metrics": self.training_metrics,
            "feature_names": self.feature_names,
            "trained_at": self._trained_at,
        }

        if self.model_type == "ridge":
            meta["scaler"] = {
                "mean": self.scaler.mean_.tolist(),
                "scale": self.scaler.scale_.tolist(),
            }
            meta["model_params"] = {
                "coef": self.model.coef_.tolist(),
                "intercept": float(self.model.intercept_),
            }
        else:
            # GBR/Hybrid: 用joblib存模型对象
            joblib_path = path.with_suffix(".joblib")
            joblib.dump(self.model, joblib_path)
            meta["joblib_path"] = str(joblib_path.name)

        with open(path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path: str) -> "CarbonModel":
        """从文件加载模型
        
        Args:
            path: JSON元数据文件路径
            
        Returns:
            恢复后的CarbonModel实例
            
        Raises:
            FileNotFoundError: 文件不存在
            ValueError: 文件格式不合法
        """
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"模型文件不存在: {path}")

        with open(path, "r", encoding="utf-8") as f:
            meta = json.load(f)

        instance = cls()
        instance.model_type = meta["model_type"]
        instance.hyperparams = meta["hyperparams"]
        instance.training_metrics = meta.get("training_metrics")
        instance.feature_names = meta["feature_names"]
        instance._trained_at = meta.get("trained_at")

        if instance.model_type == "ridge":
            # 恢复scaler
            scaler = StandardScaler()
            scaler.mean_ = np.array(meta["scaler"]["mean"])
            scaler.scale_ = np.array(meta["scaler"]["scale"])
            scaler.var_ = scaler.scale_ ** 2
            scaler.n_features_in_ = len(scaler.mean_)
            instance.scaler = scaler
            # 恢复Ridge模型
            params = meta["model_params"]
            model = Ridge(alpha=instance.hyperparams.get("alpha", 1.0))
            model.coef_ = np.array(params["coef"])
            model.intercept_ = params["intercept"]
            model.n_features_in_ = len(params["coef"])
            instance.model = model
        else:
            # GBR/Hybrid: 从joblib加载
            joblib_name = meta.get("joblib_path")
            if joblib_name is None:
                raise ValueError("GBR/Hybrid模型缺少joblib_path字段")
            joblib_path = path.parent / joblib_name
            if not joblib_path.exists():
                raise FileNotFoundError(f"模型joblib文件不存在: {joblib_path}")
            instance.model = joblib.load(joblib_path)

        return instance

    def summary(self) -> str:
        """返回模型摘要字符串
        
        Returns:
            人类可读的模型概览信息
        """
        if not self.is_trained:
            return "CarbonModel [未训练]"

        lines = [
            f"{'='*50}",
            f"  CarbonModel 摘要",
            f"{'='*50}",
            f"  模型类型   : {self.model_type}",
            f"  训练时间   : {self._trained_at}",
            f"  特征数量   : {len(self.feature_names)}",
            f"  超参数     : {self.hyperparams}",
            f"{'─'*50}",
            f"  训练集指标:",
        ]
        if self.training_metrics:
            lines.append(f"    RMSE     : {self.training_metrics['rmse']:.4f} gCO2/kWh")
            lines.append(f"    MAE      : {self.training_metrics['mae']:.4f} gCO2/kWh")
            lines.append(f"    R²       : {self.training_metrics['r2']:.6f}")
            lines.append(f"    MaxError : {self.training_metrics['max_error']:.4f} gCO2/kWh")
            lines.append(f"    MAPE     : {self.training_metrics['mape']:.4f}%")
        lines.append(f"{'─'*50}")
        lines.append(f"  Top-5 特征重要性:")
        top5 = list(self.feature_importance.items())[:5]
        for name, imp in top5:
            lines.append(f"    {name:20s} : {imp:.6f}")
        lines.append(f"{'='*50}")
        return "\n".join(lines)


if __name__ == "__main__":
    # ===== 使用示例 =====
    np.random.seed(42)

    # 模拟数据：5个气象特征 → 碳强度
    n_samples = 500
    feature_names = ["solar_rad", "wind_speed", "temperature", "humidity", "hour_sin"]
    X = np.random.randn(n_samples, len(feature_names))
    # 模拟碳强度: 基准200 + 线性组合 + 噪声
    y = 200 + 30 * X[:, 0] - 20 * X[:, 1] + 10 * X[:, 2] + np.random.randn(n_samples) * 5

    # 划分训练/测试
    split = int(n_samples * 0.8)
    X_train, X_test = X[:split], X[split:]
    y_train, y_test = y[:split], y[split:]

    # --- Ridge模式 ---
    print(">>> Ridge模式")
    model_ridge = CarbonModel()
    metrics = model_ridge.train(X_train, y_train, model_type="ridge", feature_names=feature_names)
    print(f"  训练指标: {metrics}")
    y_pred = model_ridge.predict(X_test)
    test_metrics = model_ridge.evaluate(y_test, y_pred)
    print(f"  测试指标: {test_metrics}")
    print(model_ridge.summary())

    # 保存/加载
    model_ridge.save("/tmp/carbon_model_ridge.json")
    loaded = CarbonModel.load("/tmp/carbon_model_ridge.json")
    print(f"  加载后预测一致: {np.allclose(loaded.predict(X_test), y_pred)}")

    # --- GBR模式 ---
    print("\n>>> GBR模式")
    model_gbr = CarbonModel()
    metrics = model_gbr.train(X_train, y_train, model_type="gbr", feature_names=feature_names)
    print(f"  训练指标: {metrics}")
    y_pred_gbr = model_gbr.predict(X_test)
    test_metrics = model_gbr.evaluate(y_test, y_pred_gbr)
    print(f"  测试指标: {test_metrics}")
    print(model_gbr.summary())

    # 保存/加载
    model_gbr.save("/tmp/carbon_model_gbr.json")
    loaded_gbr = CarbonModel.load("/tmp/carbon_model_gbr.json")
    print(f"  加载后预测一致: {np.allclose(loaded_gbr.predict(X_test), y_pred_gbr)}")

    # --- Hybrid模式（残差校正示例） ---
    print("\n>>> Hybrid模式")
    # 假设物理模型预测值
    ci_physical = 200 + 25 * X_train[:, 0] - 15 * X_train[:, 1]
    y_residual = y_train - ci_physical  # 残差作为训练目标
    model_hybrid = CarbonModel()
    metrics = model_hybrid.train(X_train, y_residual, model_type="hybrid", feature_names=feature_names)
    print(f"  残差模型训练指标: {metrics}")
    # 预测时: ci_final = ci_physical_test + model.predict(X_test)
    ci_physical_test = 200 + 25 * X_test[:, 0] - 15 * X_test[:, 1]
    y_pred_hybrid = ci_physical_test + model_hybrid.predict(X_test)
    test_metrics = model_hybrid.evaluate(y_test, y_pred_hybrid)
    print(f"  最终测试指标: {test_metrics}")
    print(model_hybrid.summary())
