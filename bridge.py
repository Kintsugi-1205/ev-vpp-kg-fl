class DownstreamBridge:
    def __init__(self):
        # 存储当前下发的调度权掩码
        self.current_mask = []

    def sync_constraints(self, priority_mask):
        """
        [子任务1.2] 将Mask作为子任务3的硬性约束
        接收来自联邦合约的调度优先权掩码并同步至下游强化学习环境，作为其行动空间的硬性掩码。
        """
        self.current_mask = priority_mask
        print(f"成功下发硬性约束 Priority_Mask: {self.current_mask}")

    def get_carbon_accounting_api(self, grid_green_ratio):
        """
        [子任务1.2] 电网侧开放碳核算 API
        根据当前大电网的绿色能源占比，为下游提供实时碳排放核算标准接口。
        """
        # 返回当前电网的清洁能源占比情况
        return {"grid_green_ratio": grid_green_ratio, "status": "API_OPEN"}