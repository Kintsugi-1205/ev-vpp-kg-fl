"""ST-GNN 训练器（适配项目）。

基于 VirtualPowerGrid/st_gnn/train.py，加入权重持久化（torch.save + norm_stats.json）。
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, TensorDataset

from ev_charging.forecasting.stgnn_data import SpatioTemporalData, build_spatiotemporal_dataset
from ev_charging.forecasting.stgnn_models import SpatioTemporalGNN

ROOT = Path(__file__).resolve().parents[2]  # ev_charging/forecasting → AI4S
OUTPUT_DIR = ROOT / "out" / "stgnn"


def change_weighted_loss(pred, target, base, beta=4.0, trend_w=0.3):
    """变化加权损失：SmoothL1 + 变化权重 + 趋势一致性。"""
    weight = 1.0 + beta * torch.abs(target - base.unsqueeze(-1))
    loss = torch.nn.functional.smooth_l1_loss(pred * weight, target * weight, reduction="mean")
    # 趋势一致性（沿 horizon 差分）
    pred_diff = pred[:, :, 1:] - pred[:, :, :-1]
    target_diff = target[:, :, 1:] - target[:, :, :-1]
    loss += trend_w * torch.nn.functional.smooth_l1_loss(pred_diff, target_diff)
    return loss


def make_loaders(data: SpatioTemporalData, batch_size: int = 32):
    """构造 DataLoader。"""
    def to_ds(x, y):
        return TensorDataset(
            torch.from_numpy(x),
            torch.from_numpy(y),
        )
    train_ds = to_ds(data.x_train, data.y_train)
    val_ds = to_ds(data.x_val, data.y_val)
    test_ds = to_ds(data.x_test, data.y_test)
    return (
        DataLoader(train_ds, batch_size=batch_size, shuffle=True),
        DataLoader(val_ds, batch_size=batch_size, shuffle=False),
        DataLoader(test_ds, batch_size=batch_size, shuffle=False),
    )


def train_model(
    data: SpatioTemporalData,
    epochs: int = 200,
    batch_size: int = 32,
    lr: float = 1e-3,
    patience: int = 30,
    hidden: int = 160,
    gnn_layers: int = 3,
    gru_layers: int = 2,
    heads: int = 8,
    device: str = "cpu",
) -> tuple[SpatioTemporalGNN, dict]:
    """训练 ST-GNN 模型。

    Returns:
        (训练好的模型, 训练历史)
    """
    torch.manual_seed(42)
    np.random.seed(42)

    dyn_dim = data.x_train.shape[-1]
    static_dim = data.static.shape[1]
    horizon = data.y_train.shape[-1]
    N = data.static.shape[0]

    model = SpatioTemporalGNN(
        dyn_dim=dyn_dim,
        static_dim=static_dim,
        embed_dim=0,  # 不用 embedding，最干净
        hidden=hidden,
        gnn_layers=gnn_layers,
        gru_layers=gru_layers,
        heads=heads,
        horizon=horizon,
        gnn_type="gat",
        delta_mode=True,
    ).to(device)

    # 图结构和静态属性搬到 device
    edge_index = torch.from_numpy(data.edge_index).to(device)
    edge_weight = torch.from_numpy(data.edge_weight).to(device)
    static = torch.from_numpy(data.static).to(device)

    train_loader, val_loader, test_loader = make_loaders(data, batch_size)

    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode="min", factor=0.5, patience=8)
    val_criterion = nn.SmoothL1Loss()

    history = {"train_loss": [], "val_loss": [], "best_val": float("inf"), "epochs_run": 0}
    best_state = None
    no_improve = 0

    for epoch in range(1, epochs + 1):
        # 训练
        model.train()
        train_loss_sum = 0.0
        for xb, yb in train_loader:
            xb, yb = xb.to(device), yb.to(device)
            optimizer.zero_grad()
            pred = model(xb, static, edge_index, embedding=None, edge_weight=edge_weight)
            # delta_mode: base = 最后历史时刻的归一化占用
            base = xb[:, -1, :, 0]  # [B, N]
            loss = change_weighted_loss(pred, yb, base)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            optimizer.step()
            train_loss_sum += loss.item() * xb.size(0)
        train_loss = train_loss_sum / len(train_loader.dataset)

        # 验证
        model.eval()
        val_loss_sum = 0.0
        with torch.no_grad():
            for xb, yb in val_loader:
                xb, yb = xb.to(device), yb.to(device)
                pred = model(xb, static, edge_index, embedding=None, edge_weight=edge_weight)
                val_loss_sum += val_criterion(pred, yb).item() * xb.size(0)
        val_loss = val_loss_sum / len(val_loader.dataset)

        scheduler.step(val_loss)
        history["train_loss"].append(train_loss)
        history["val_loss"].append(val_loss)
        history["epochs_run"] = epoch

        if val_loss < history["best_val"]:
            history["best_val"] = val_loss
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            no_improve = 0
        else:
            no_improve += 1

        if epoch % 20 == 0 or epoch == 1:
            print(f"  epoch {epoch:>4d}  train={train_loss:.6f}  val={val_loss:.6f}  best={history['best_val']:.6f}")

        if no_improve >= patience:
            print(f"  早停于 epoch {epoch}（{patience} 轮无改善）")
            break

    # 回灌最优权重
    if best_state is not None:
        model.load_state_dict(best_state)

    # 测试集评估
    model.eval()
    preds, targets = [], []
    with torch.no_grad():
        for xb, yb in test_loader:
            xb = xb.to(device)
            pred = model(xb, static, edge_index, embedding=None, edge_weight=edge_weight)
            preds.append(pred.cpu().numpy())
            targets.append(yb.numpy())
    preds = np.concatenate(preds)
    targets = np.concatenate(targets)

    # 反归一化
    pred_real = preds * data.occ_std + data.occ_mean
    target_real = targets * data.occ_std + data.occ_mean

    mae = float(np.mean(np.abs(pred_real - target_real)))
    rmse = float(np.sqrt(np.mean((pred_real - target_real) ** 2)))
    ss_res = np.sum((target_real - pred_real) ** 2)
    ss_tot = np.sum((target_real - target_real.mean()) ** 2)
    r2 = float(1 - ss_res / ss_tot) if ss_tot > 0 else 0.0

    history["test_mae"] = mae
    history["test_rmse"] = rmse
    history["test_r2"] = r2
    print(f"\n测试集: MAE={mae:.4f}  RMSE={rmse:.4f}  R²={r2:.4f}")

    return model, history


def save_model(
    model: SpatioTemporalGNN,
    data: SpatioTemporalData,
    history: dict,
    output_dir: Path | None = None,
) -> Path:
    """保存模型权重 + 归一化常量 + 图结构 + 训练报告。"""
    output_dir = output_dir or OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)

    # 1. 模型权重
    torch.save(model.state_dict(), output_dir / "stgnn_model.pt")

    # 2. 归一化常量 + 图结构（供推理用）
    import pickle
    artifact = {
        "norm_stats": data.norm_stats,
        "static": data.static,
        "edge_index": data.edge_index,
        "edge_weight": data.edge_weight,
        "station_ids": data.station_ids,
    }
    with open(output_dir / "stgnn_artifact.pkl", "wb") as f:
        pickle.dump(artifact, f)

    # 3. 训练报告
    report = {
        "model_config": {
            "hidden": model.hidden if hasattr(model, "hidden") else 160,
            "gnn_layers": 3, "gru_layers": 2, "heads": 8,
            "horizon": data.norm_stats["horizon"],
            "window": data.norm_stats["window"],
            "N": data.norm_stats["N"],
            "embed_dim": 0,
        },
        "metrics": {
            "mae": history.get("test_mae"),
            "rmse": history.get("test_rmse"),
            "r2": history.get("test_r2"),
        },
        "epochs_run": history["epochs_run"],
        "best_val_loss": history["best_val"],
    }
    (output_dir / "stgnn_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"模型已保存到 {output_dir}/")
    print(f"  - stgnn_model.pt ({(output_dir / 'stgnn_model.pt').stat().st_size // 1024} KB)")
    print(f"  - stgnn_artifact.pkl")
    print(f"  - stgnn_report.json")
    return output_dir
