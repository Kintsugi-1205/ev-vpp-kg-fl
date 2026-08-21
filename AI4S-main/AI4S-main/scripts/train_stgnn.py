#!/usr/bin/env python3
"""ST-GNN 充电站占用预测模型训练入口。

用深圳 ST-EVCDP 247 站真实数据训练时空图神经网络，
预测每个站未来 30 分钟（6 步 × 5min）的占用数。

Usage:
    python scripts/train_stgnn.py [--epochs 200]
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import torch

from ev_charging.forecasting.stgnn_data import build_spatiotemporal_dataset
from ev_charging.forecasting.stgnn_trainer import save_model, train_model


def pick_device() -> str:
    """优先 MPS（Apple GPU），其次 CUDA，最后 CPU。"""
    if torch.backends.mps.is_available():
        return "mps"
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


def main() -> int:
    parser = argparse.ArgumentParser(description="训练 ST-GNN 充电站占用预测模型")
    parser.add_argument("--epochs", type=int, default=200)
    parser.add_argument("--window", type=int, default=24, help="输入历史步数")
    parser.add_argument("--horizon", type=int, default=6, help="预测步数")
    parser.add_argument("--max-steps", type=int, default=5000, help="只用前多少个时刻")
    args = parser.parse_args()

    t0 = time.time()
    print("=" * 60)
    print("ST-GNN 充电站占用预测模型训练")
    print("=" * 60)
    print(f"参数: epochs={args.epochs} window={args.window} horizon={args.horizon} max_steps={args.max_steps}")

    print("\n[1/3] 加载数据...")
    data = build_spatiotemporal_dataset(
        window=args.window,
        horizon=args.horizon,
        max_steps=args.max_steps,
    )
    print(f"  站数: {data.norm_stats['N']}")
    print(f"  训练样本: {len(data.x_train)}  验证: {len(data.x_val)}  测试: {len(data.x_test)}")
    print(f"  边数: {data.edge_index.shape[1]}")
    print(f"  占用统计: mean={data.occ_mean:.1f} std={data.occ_std:.1f}")

    device = pick_device()
    print(f"\n[2/3] 训练模型（{args.epochs} epochs，device={device}）...")
    model, history = train_model(data, epochs=args.epochs, device=device)

    print(f"\n[3/3] 保存模型...")
    save_model(model, data, history)

    elapsed = time.time() - t0
    print(f"\n完成！耗时 {elapsed:.0f}s ({elapsed/60:.1f}min)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
