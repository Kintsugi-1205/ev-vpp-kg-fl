"""
安全聚合协议模拟模块。

真实 SecAgg 通常通过成对掩码或秘密分享保证服务器只能看到聚合结果。
这里提供一个工程可读的模拟版本：客户端先裁剪权重，再加差分隐私噪声；
服务器侧仍只接收被保护后的参数。后续可在本文件替换成更严格的密码协议。
"""

from __future__ import annotations

from typing import Dict

import torch


class SecureAggregationClient:
    """客户端侧安全聚合工具。"""

    def __init__(self, clip_norm: float = 5.0, noise_scale: float = 0.01):
        self.clip_norm = clip_norm
        self.noise_scale = noise_scale

    def protect_state_dict(self, state_dict: Dict[str, torch.Tensor]) -> Dict[str, torch.Tensor]:
        """对完整模型参数进行裁剪与加噪，避免单个客户端更新被直接暴露。"""
        protected: Dict[str, torch.Tensor] = {}
        for name, tensor in state_dict.items():
            if not torch.is_floating_point(tensor):
                protected[name] = tensor.detach().clone()
                continue

            value = tensor.detach().clone()
            norm = torch.norm(value)
            if norm > self.clip_norm:
                value = value * (self.clip_norm / (norm + 1e-12))

            noise = torch.distributions.Laplace(0.0, self.noise_scale).sample(value.shape)
            protected[name] = value + noise
        return protected


class PrivacyBudgetAccountant:
    """非常简化的隐私预算记录器，用于在演示中说明每轮训练消耗。"""

    def __init__(self, epsilon_per_round: float = 0.1, delta: float = 1e-5):
        self.epsilon_per_round = epsilon_per_round
        self.delta = delta
        self.rounds = 0

    def step(self) -> Dict[str, float]:
        self.rounds += 1
        return {
            "rounds": self.rounds,
            "epsilon_total": round(self.epsilon_per_round * self.rounds, 4),
            "delta": self.delta,
        }
