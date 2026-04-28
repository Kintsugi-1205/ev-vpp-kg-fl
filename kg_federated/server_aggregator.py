from __future__ import annotations

from typing import Dict, Optional, Sequence, Union

import torch


ModelUpdate = Union[torch.Tensor, Dict[str, torch.Tensor]]


class ServerAggregator:
    def __init__(self, num_user_buckets=16, hidden_dim=16):
        # 用户节点的Hash桶数量，定义跨站点的通用表示维度
        self.num_user_buckets = num_user_buckets
        # 隐性特征(Embedding)的空间维度
        self.hidden_dim = hidden_dim
        # 全局图谱的参数 (初始化为0)，存储聚合后的统一知识
        self.global_weights = torch.zeros(num_user_buckets, hidden_dim)
    def secure_aggregation(self, client_weights_list):
        """
        FedAvg 阶段: 在不可靠环境中聚合子图特征权值
        通过堆叠各个联邦客户端上的含噪权重，取其均质(FedAvg)完成全局模型更新。
        这一过程确保各VPP不需暴露本地真实时序电量数据集。
        """
        print(f"[ServerAggregator] 收到 {len(client_weights_list)} 个来自站点的权重。")
        if not client_weights_list:
            return

        first_update = client_weights_list[0]
        if isinstance(first_update, dict):
            self.global_weights = self.aggregate_state_dicts(client_weights_list)
            print(f"[ServerAggregator] 完成完整 state_dict 聚合。参数数量: {len(self.global_weights)}")
        else:
            # 兼容旧流程：只聚合 user_emb 权重矩阵。
            stacked_weights = torch.stack(client_weights_list)
            self.global_weights = torch.mean(stacked_weights, dim=0)
            print(f"[ServerAggregator] 完成 FedAvg 平均操作。全局权重尺寸: {self.global_weights.shape}")

    def aggregate_state_dicts(
        self,
        client_state_dicts: Sequence[Dict[str, torch.Tensor]],
        sample_counts: Optional[Sequence[int]] = None,
    ) -> Dict[str, torch.Tensor]:
        """聚合完整模型参数，支持按样本量加权。"""
        if not client_state_dicts:
            return {}

        if sample_counts is None:
            sample_counts = [1] * len(client_state_dicts)
        total_samples = float(sum(sample_counts)) or 1.0

        aggregated: Dict[str, torch.Tensor] = {}
        for key in client_state_dicts[0].keys():
            base = None
            for state, count in zip(client_state_dicts, sample_counts):
                value = state[key].detach().clone()
                if not torch.is_floating_point(value):
                    # 非浮点参数不参与均值，直接沿用第一个客户端的值。
                    base = value
                    break
                weighted_value = value * (float(count) / total_samples)
                base = weighted_value if base is None else base + weighted_value
            aggregated[key] = base
        return aggregated
    def get_global_model(self):
        """
        返回全局聚合后的知识图谱隐层词嵌入参数。
        供各 VPP 下载到本地继续迭代或者传递到下游RL大脑进行预测。
        """
        return self.global_weights
