import torch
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
        if not client_weights_list: return
        # 此时云端无法倒推具体车辆用户的 userId, plugInTime 或 kwhDemand。
        # 这里进行纯粹的均值操作
        stacked_weights = torch.stack(client_weights_list)
        average_weights = torch.mean(stacked_weights, dim=0)
        # 更新全局模型
        # 在真实的 FL 中会结合先前的全局参数进行插值或其他更新，这里简单直接覆盖或累加。
        self.global_weights = average_weights
        print(f"[ServerAggregator] 完成 FedAvg 平均操作。全局权重尺寸: {self.global_weights.shape}")
    def get_global_model(self):
        """
        返回全局聚合后的知识图谱隐层词嵌入参数。
        供各 VPP 下载到本地继续迭代或者传递到下游RL大脑进行预测。
        """
        return self.global_weights
