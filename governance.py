class GovernanceContract:
    def __init__(self, capacity_threshold=100.0, quality_threshold=0.8):
        # 容量门槛，VPP聚合商可调容量需大于此值才可能获得调度资格
        self.capacity_threshold = capacity_threshold  # 容量门槛
        # 数据质量门槛，联邦学习模型评估分数需大于此值，用于防范搭便车行为
        self.quality_threshold = quality_threshold  # 数据质量门槛
        # 存储各注册VPP的结构化数据与状态缓存
        self.vpp_registry = {}  # 存储各VPP状态

    def verify_and_record(self, vpp_id, vpp_capacity, data_quality_score):
        """
        [子任务1.2] 上链与验证：接收VPP提交的数据并生成优先权代币 [cite: 10, 11]
        通过比对容量容量和数据质量门槛，生成对应的 priority_token (布尔状态)。
        如果条件满足，具有对应的调度优先权。
        """
        # 核心逻辑：判断是否满足优先调度权条件，均需满足
        has_priority = (data_quality_score > self.quality_threshold and
                        vpp_capacity >= self.capacity_threshold)

        # 缓存当前评估周期的VPP状态指标
        self.vpp_registry[vpp_id] = {
            "capacity": vpp_capacity,
            "quality": data_quality_score,
            "priority_token": has_priority
        }
        return has_priority

    def emit_priority_mask(self, vpp_order_list):
        """
        [子任务1.2] 输出至下游：生成一维数组 Priority_Mask
        按照指定 VPP ID 顺序，将内部注册表的优先权转化为纯数字数组，传递给环境。
        """
        # 遍历要求的 VPP 列表，如果 priority_token 为 True 则记为 1，否则为 0
        mask = [1 if self.vpp_registry.get(vid, {}).get("priority_token") else 0
                for vid in vpp_order_list]
        return mask
