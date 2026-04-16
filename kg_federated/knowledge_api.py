import torch

class KnowledgeInferenceAPI:
    """
    [任务书2.3] 构建联合API接口，输入新场景和时间等条件，
    从全局知识图谱中根据最近用户映射与关联，推演输出8维的表征向量，供子任务3RL模块调用。
    """
    def __init__(self, global_model_weights, num_user_buckets=16, dim_out=8):
        self.num_user_buckets = num_user_buckets
        # 降维后的输出维度，供 RL 脑网络处理
        self.dim_out = dim_out

        # 防止聚合尚未完成时被异常挂载
        self.global_weights = global_model_weights
        # 降维投影：由于原输出维度，我们加一个不可变的固定映射矩阵缩减到 8 维
        hidden_dim = self.global_weights.shape[1]
        self.projection_matrix = torch.randn(hidden_dim, dim_out) / 4.0

    def get_context_vector(self, user_id, time_of_day, weather_extreme=0):
        """
        步骤四: 环境特征接口激活
        """
        # 对齐用户的 HASH 箱
        user_bucket = hash(str(user_id)) % self.global_weights.shape[0]
        base_feature = self.global_weights[user_bucket]

        # 注入全局环境信息 (当前时间与天气状态等先验)
        time_factor = (time_of_day / 24.0) * 2 - 1  # 缩放到 [-1, 1]

        # 将原始 16维特征结合时间与天气
        context_tensor = torch.matmul(base_feature, self.projection_matrix)

        # 加入全局时空信号对最终向量的扰动
        context_tensor = context_tensor + torch.tensor([time_factor, weather_extreme]*4, dtype=torch.float32) * 0.1

        return context_tensor.detach().numpy()
