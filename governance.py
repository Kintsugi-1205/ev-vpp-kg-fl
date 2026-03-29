class GovernanceContract:
    def __init__(self, capacity_threshold=100.0, quality_threshold=0.8):
        self.capacity_threshold = capacity_threshold  # 容量门槛 [cite: 11]
        self.quality_threshold = quality_threshold  # 数据质量门槛 [cite: 11]
        self.vpp_registry = {}  # 存储各VPP状态

    def verify_and_record(self, vpp_id, vpp_capacity, data_quality_score):
        """
        [子任务1.2] 上链与验证：接收VPP提交的数据并生成优先权代币 [cite: 10, 11]
        """
        # 核心逻辑：判断是否满足优先调度权条件 [cite: 11]
        has_priority = (data_quality_score > self.quality_threshold and
                        vpp_capacity >= self.capacity_threshold)

        self.vpp_registry[vpp_id] = {
            "capacity": vpp_capacity,
            "quality": data_quality_score,
            "priority_token": has_priority
        }
        return has_priority

    def emit_priority_mask(self, vpp_order_list):
        """
        [子任务1.2] 输出至下游：生成一维数组 Priority_Mask
        """
        # 1代表有优先权，0代表无
        mask = [1 if self.vpp_registry.get(vid, {}).get("priority_token") else 0
                for vid in vpp_order_list]
        return mask
        return self.priority_mask