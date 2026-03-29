class DownstreamBridge:
    def __init__(self):
        self.current_mask = []

    def sync_constraints(self, priority_mask):
        """
        [子任务1.2] 将Mask作为子任务3的硬性约束
        """
        self.current_mask = priority_mask
        print(f"成功下发硬性约束 Priority_Mask: {self.current_mask}")

    def get_carbon_accounting_api(self, grid_green_ratio):
        """
        [子任务1.2] 电网侧开放碳核算 API
        """
        # 返回当前电网的清洁能源占比情况 [cite: 9]
        return {"grid_green_ratio": grid_green_ratio, "status": "API_OPEN"}