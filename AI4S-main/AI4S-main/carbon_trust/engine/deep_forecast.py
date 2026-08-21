"""
碳强度时序深度学习预测模型
支持 LSTM 和 Transformer 两种架构

核心思想：利用气象特征的时序模式（如过去24小时的风速变化趋势）预测未来碳强度，
而非仅依赖当前时刻的特征快照（GBR方式）。
"""

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
from typing import Tuple, Dict, Optional, List
from pathlib import Path


class TimeSeriesDataset(Dataset):
    """时序数据集：将连续的气象序列切分为(input_window, target)对"""

    def __init__(self, features: np.ndarray, targets: np.ndarray,
                 seq_len: int = 48, pred_len: int = 1):
        """
        Args:
            features: (n_timesteps, n_features) 气象特征序列
            targets: (n_timesteps,) 碳强度序列
            seq_len: 输入窗口长度（48 = 过去24小时，每步30min）
            pred_len: 预测步长（1 = 下一个30min）
        """
        self.features = torch.FloatTensor(features)
        self.targets = torch.FloatTensor(targets)
        self.seq_len = seq_len
        self.pred_len = pred_len

    def __len__(self):
        return len(self.features) - self.seq_len - self.pred_len + 1

    def __getitem__(self, idx):
        x = self.features[idx:idx + self.seq_len]  # (seq_len, n_features)
        y = self.targets[idx + self.seq_len:idx + self.seq_len + self.pred_len]  # (pred_len,)
        return x, y


class LSTMModel(nn.Module):
    """LSTM碳强度预测模型"""

    def __init__(self, input_dim, hidden_dim=128, num_layers=2,
                 dropout=0.2, pred_len=1):
        super().__init__()
        self.lstm = nn.LSTM(input_dim, hidden_dim, num_layers,
                            batch_first=True, dropout=dropout if num_layers > 1 else 0)
        self.fc = nn.Sequential(
            nn.Linear(hidden_dim, 64),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(64, pred_len)
        )

    def forward(self, x):
        # x: (batch, seq_len, input_dim)
        lstm_out, _ = self.lstm(x)
        out = self.fc(lstm_out[:, -1, :])  # 取最后时步的隐状态
        return out


class TransformerModel(nn.Module):
    """Transformer碳强度预测模型"""

    def __init__(self, input_dim, d_model=128, nhead=4,
                 num_layers=3, dropout=0.1, pred_len=1, seq_len=48):
        super().__init__()
        self.input_proj = nn.Linear(input_dim, d_model)
        self.pos_encoding = nn.Parameter(torch.randn(1, seq_len, d_model) * 0.02)
        encoder_layer = nn.TransformerEncoderLayer(
            d_model=d_model, nhead=nhead,
            dim_feedforward=256, dropout=dropout, batch_first=True
        )
        self.transformer = nn.TransformerEncoder(encoder_layer, num_layers)
        self.fc = nn.Sequential(
            nn.Linear(d_model, 64),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(64, pred_len)
        )

    def forward(self, x):
        # x: (batch, seq_len, input_dim)
        x = self.input_proj(x) + self.pos_encoding
        x = self.transformer(x)
        out = self.fc(x[:, -1, :])  # 取最后时步
        return out


class DeepCarbonForecaster:
    """深度学习碳强度预测器（统一接口）
    
    支持LSTM和Transformer两种架构，提供训练、预测、保存功能。
    """

    def __init__(self, model_type: str = "lstm", seq_len: int = 48, pred_len: int = 1,
                 hidden_dim: int = 128, num_layers: int = 2, lr: float = 1e-3,
                 epochs: int = 50, batch_size: int = 64, patience: int = 10):
        """
        Args:
            model_type: "lstm" 或 "transformer"
            seq_len: 输入序列长度（48=24小时）
            pred_len: 预测步长
            hidden_dim: 隐藏层维度 / Transformer d_model
            num_layers: LSTM层数 / Transformer encoder层数
            lr: 学习率
            epochs: 最大训练轮数
            batch_size: 批大小
            patience: 早停耐心值
        """
        self.model_type = model_type
        self.seq_len = seq_len
        self.pred_len = pred_len
        self.hidden_dim = hidden_dim
        self.num_layers = num_layers
        self.lr = lr
        self.epochs = epochs
        self.batch_size = batch_size
        self.patience = patience
        self.model = None
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.feature_mean = None
        self.feature_std = None
        self.target_mean = None
        self.target_std = None
        self.input_dim = None

    def _normalize(self, features: np.ndarray, targets: np.ndarray = None,
                   fit: bool = False):
        """标准化特征和目标"""
        if fit:
            self.feature_mean = features.mean(axis=0)
            self.feature_std = features.std(axis=0) + 1e-8
            if targets is not None:
                self.target_mean = targets.mean()
                self.target_std = targets.std() + 1e-8

        features_norm = (features - self.feature_mean) / self.feature_std
        if targets is not None:
            targets_norm = (targets - self.target_mean) / self.target_std
            return features_norm, targets_norm
        return features_norm

    def _build_model(self, input_dim: int):
        """根据配置构建模型"""
        self.input_dim = input_dim
        if self.model_type == "lstm":
            self.model = LSTMModel(
                input_dim, self.hidden_dim, self.num_layers,
                dropout=0.2, pred_len=self.pred_len
            ).to(self.device)
        elif self.model_type == "transformer":
            self.model = TransformerModel(
                input_dim, d_model=self.hidden_dim,
                nhead=4, num_layers=self.num_layers,
                dropout=0.1, pred_len=self.pred_len,
                seq_len=self.seq_len
            ).to(self.device)
        else:
            raise ValueError(f"不支持的模型类型: {self.model_type}")

    def train(self, features: np.ndarray, targets: np.ndarray,
              verbose: bool = True) -> Dict:
        """
        训练模型

        Args:
            features: (n_timesteps, n_features) 连续时序特征
            targets: (n_timesteps,) 碳强度目标
            verbose: 是否打印训练过程

        Returns:
            训练指标字典
        """
        # 标准化
        features_norm, targets_norm = self._normalize(features, targets, fit=True)

        # 创建数据集
        dataset = TimeSeriesDataset(features_norm, targets_norm,
                                    self.seq_len, self.pred_len)

        if len(dataset) < 10:
            raise ValueError(f"数据量不足: 序列长度{len(features)}, "
                           f"seq_len={self.seq_len}, 可用样本仅{len(dataset)}")

        # 80/20 切分做验证（时序切分，非随机）
        val_size = int(len(dataset) * 0.2)
        train_size = len(dataset) - val_size
        # 使用时序尾部作为验证集（更符合时序预测场景）
        train_ds = torch.utils.data.Subset(dataset, range(train_size))
        val_ds = torch.utils.data.Subset(dataset, range(train_size, len(dataset)))

        train_loader = DataLoader(train_ds, batch_size=self.batch_size, shuffle=True)
        val_loader = DataLoader(val_ds, batch_size=self.batch_size)

        # 创建模型
        self._build_model(features.shape[1])

        optimizer = torch.optim.Adam(self.model.parameters(), lr=self.lr,
                                     weight_decay=1e-5)
        scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
            optimizer, patience=5, factor=0.5, min_lr=1e-6
        )
        criterion = nn.MSELoss()

        # 训练循环 with early stopping
        best_val_loss = float('inf')
        best_state = None
        no_improve = 0

        for epoch in range(self.epochs):
            self.model.train()
            train_loss = 0
            n_batches = 0
            for X_batch, y_batch in train_loader:
                X_batch = X_batch.to(self.device)
                y_batch = y_batch.to(self.device)

                pred = self.model(X_batch)
                loss = criterion(pred, y_batch)

                optimizer.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
                optimizer.step()
                train_loss += loss.item()
                n_batches += 1

            avg_train_loss = train_loss / n_batches

            # 验证
            self.model.eval()
            val_loss = 0
            val_batches = 0
            with torch.no_grad():
                for X_batch, y_batch in val_loader:
                    X_batch = X_batch.to(self.device)
                    y_batch = y_batch.to(self.device)
                    pred = self.model(X_batch)
                    val_loss += criterion(pred, y_batch).item()
                    val_batches += 1

            avg_val_loss = val_loss / max(val_batches, 1)
            scheduler.step(avg_val_loss)

            if avg_val_loss < best_val_loss:
                best_val_loss = avg_val_loss
                best_state = {k: v.cpu().clone() for k, v in self.model.state_dict().items()}
                no_improve = 0
            else:
                no_improve += 1

            if verbose and (epoch + 1) % 10 == 0:
                current_lr = optimizer.param_groups[0]['lr']
                print(f"  Epoch {epoch+1:3d}/{self.epochs} | "
                      f"Train: {avg_train_loss:.6f} | Val: {avg_val_loss:.6f} | "
                      f"LR: {current_lr:.2e}")

            # 早停
            if no_improve >= self.patience:
                if verbose:
                    print(f"  Early stopping at epoch {epoch+1} (patience={self.patience})")
                break

        # 恢复最佳模型
        if best_state is not None:
            self.model.load_state_dict(best_state)

        return {
            "best_val_loss": best_val_loss,
            "final_epoch": epoch + 1,
            "model_type": self.model_type,
        }

    def predict(self, features: np.ndarray) -> np.ndarray:
        """
        预测碳强度

        Args:
            features: (n_timesteps, n_features) 完整时序特征

        Returns:
            predictions: (n_valid_timesteps,) 预测值（gCO2/kWh）
            注意：前seq_len个时步无预测值（需要作为输入窗口）
        """
        if self.model is None:
            raise RuntimeError("模型未训练，请先调用 train()")

        self.model.eval()
        features_norm = self._normalize(features)
        # 构建推理数据集（targets用0占位，不影响预测）
        dataset = TimeSeriesDataset(features_norm,
                                    np.zeros(len(features_norm)),
                                    self.seq_len, self.pred_len)
        loader = DataLoader(dataset, batch_size=self.batch_size * 2)

        predictions = []
        with torch.no_grad():
            for X_batch, _ in loader:
                X_batch = X_batch.to(self.device)
                pred = self.model(X_batch)
                predictions.append(pred.cpu().numpy())

        predictions = np.concatenate(predictions, axis=0)
        # 反标准化
        predictions = predictions * self.target_std + self.target_mean
        return predictions.squeeze()

    def save(self, path: str):
        """保存模型到文件"""
        if self.model is None:
            raise RuntimeError("模型未训练，无法保存")
        torch.save({
            'model_state': self.model.state_dict(),
            'model_type': self.model_type,
            'input_dim': self.input_dim,
            'config': {
                'seq_len': self.seq_len,
                'pred_len': self.pred_len,
                'hidden_dim': self.hidden_dim,
                'num_layers': self.num_layers,
            },
            'normalization': {
                'feature_mean': self.feature_mean,
                'feature_std': self.feature_std,
                'target_mean': self.target_mean,
                'target_std': self.target_std,
            }
        }, path)
        print(f"  模型已保存: {path}")

    @classmethod
    def load(cls, path: str) -> "DeepCarbonForecaster":
        """从文件加载模型"""
        checkpoint = torch.load(path, map_location='cpu', weights_only=False)
        config = checkpoint['config']
        instance = cls(
            model_type=checkpoint['model_type'],
            seq_len=config['seq_len'],
            pred_len=config['pred_len'],
            hidden_dim=config['hidden_dim'],
            num_layers=config['num_layers'],
        )
        instance.input_dim = checkpoint['input_dim']
        norm = checkpoint['normalization']
        instance.feature_mean = norm['feature_mean']
        instance.feature_std = norm['feature_std']
        instance.target_mean = norm['target_mean']
        instance.target_std = norm['target_std']

        instance._build_model(instance.input_dim)
        instance.model.load_state_dict(checkpoint['model_state'])
        return instance
