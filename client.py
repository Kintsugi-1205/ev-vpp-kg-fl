class VPPClient:
    def __init__(self, vpp_id, capacity, historical_score):
        self.vpp_id = vpp_id
        self.vpp_capacity = capacity  # 1维标量：最大可调负荷总量 [cite: 6]
        self.data_quality_score = historical_score  # 1维标量：基于联邦学习的贡献评分 [cite: 7]

    def upload_to_contract(self, contract_instance):
        """
        [子任务1.2] 将本地数据提交给智能合约进行验证 [cite: 10]
        """
        print(f"[{self.vpp_id}] 正在提交容量: {self.vpp_capacity}kW, 质量评分: {self.data_quality_score}")
        return contract_instance.verify_and_record(
            self.vpp_id,
            self.vpp_capacity,
            self.data_quality_score
        )