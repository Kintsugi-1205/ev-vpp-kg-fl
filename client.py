import pandas as pd


class VPPClient:
    def __init__(self, vpp_id, dataset_path=None, manual_capacity=None):
        self.vpp_id = vpp_id
        self.dataset_path = dataset_path

        # 需求2：质量评分默认设置为 0.8 [cite: 7, 11]
        self.data_quality_score = 0.85

        # 需求1：优先使用人工输入，若无则自动从数据集获取 [cite: 6]
        if manual_capacity is not None:
            self.vpp_capacity = manual_capacity
            print(f"[{self.vpp_id}] 采用人工设定的 VPP 容量: {self.vpp_capacity:.2f} kW")
        elif self.dataset_path:
            self.vpp_capacity = self._extract_capacity_from_data()
        else:
            self.vpp_capacity = 0.0
            print(f"[{self.vpp_id}] 警告：未提供人工容量或数据集路径，容量默认设为 0.0 kW")

    def _extract_capacity_from_data(self):
        """
        内部方法：从数据集中自动解析出该站点的物理最大容量
        """
        try:
            df = pd.read_csv(self.dataset_path)
            # 提取各充电桩最大充电功率（绝对值）并求和
            max_power_per_charger = df.groupby('Charger_ID')['Power_kW'].min().abs()
            calculated_capacity = max_power_per_charger.sum()
            print(f"[{self.vpp_id}] 自动从数据集解析 VPP 最大可调容量: {calculated_capacity:.2f} kW")
            return calculated_capacity
        except Exception as e:
            print(f"[{self.vpp_id}] 读取数据集失败: {e}，容量降级为 0.0 kW")
            return 0.0

    def update_fl_quality_score(self, new_score):
        """
        接口：在联邦学习（子任务2）完成后更新质量评分
        """
        self.data_quality_score = new_score
        print(f"[{self.vpp_id}] 质量评分已通过接口更新为: {self.data_quality_score}")

    def upload_to_contract(self, contract_instance):
        """
        将本地数据提交给智能合约进行验证 [cite: 10]
        """
        print(f"[{self.vpp_id}] -> 智能合约: 提交容量 {self.vpp_capacity:.2f} kW, 质量评分 {self.data_quality_score}")
        return contract_instance.verify_and_record(
            self.vpp_id,
            self.vpp_capacity,
            self.data_quality_score
        )