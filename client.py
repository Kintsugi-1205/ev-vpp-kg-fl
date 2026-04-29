import pandas as pd


class VPPClient:
    def __init__(self, vpp_id, dataset_path=None, manual_capacity=None):
        # 节点唯一标识
        self.vpp_id = vpp_id
        # 数据集源路径
        self.dataset_path = dataset_path
        # 预设或计算得出的数据质量评估分（在联邦机制中动态更新或预设基准）
        self.data_quality_score = 0.7
        # 手动覆盖的可调容量（如果不提供，将通过数据实时估算）
        self.manual_capacity = manual_capacity

        # 内部缓存
        self.raw_df = None  # 原始数据

        # 如果存在本地数据集，执行统一的加载与预处理
        if self.dataset_path:
            self._load_and_preprocess_local_data()

    def _load_and_preprocess_local_data(self):
        """
        加载本地原始 CSV，供治理演示中的动态容量计算使用。
        episode 样本和知识图谱数据由 scripts/build_episode_dataset.py
        与 scripts/build_kg_edges.py 独立生成，不再依赖旧联邦图谱解析器。
        """
        try:
            self.raw_df = pd.read_csv(self.dataset_path)
            if "Power_kW" in self.raw_df.columns:
                self.raw_df["Power_kW"] = self.raw_df["Power_kW"].abs()
            print(f"[{self.vpp_id}] VPP节点数据加载完毕，准备就绪。")
        except Exception as exc:
            self.raw_df = None
            print(f"[{self.vpp_id}] VPP节点数据加载失败: {exc}")

    def get_realtime_capacity(self, current_time_s=None, time_window=1800):
        """
        (与之前逻辑一致) 计算VPP动态实时容量，剔除SOC>95%的车辆
        过滤出在当前时间窗口内（+/- 1800秒）驻车接线的用户，并累加其快充/慢充额定功率绝对值。
        """
        if self.manual_capacity is not None:
            return self.manual_capacity

        if current_time_s is None or self.raw_df is None:
            return self.raw_df.groupby('Charger_ID')['Power_kW'].min().abs().sum() if self.raw_df is not None else 0.0

        active_records = self.raw_df[
            (self.raw_df['TimeOfDay_s'] >= current_time_s - time_window) &
            (self.raw_df['TimeOfDay_s'] <= current_time_s + time_window)
            ]

        if active_records.empty:
            return 0.0

        flexible_records = active_records[active_records['SOC_percent'] < 95.0]
        if flexible_records.empty:
            return 0.0

        return flexible_records.groupby('Charger_ID')['Power_kW'].min().abs().sum()

    def get_graph_training_data(self):
        """
        旧联邦知识图谱训练接口已废弃。
        新的 episode 与图谱训练数据位于 data/episode 和 data/kg。
        """
        return None

    def upload_to_contract(self, contract_instance, current_time_s=None):
        """
        [子任务1.2] 将本地数据提交给智能合约进行验证
        在给定时间点，向中心化智能合约提交当前节点的容量水平与数据分值以申请掩码状态。
        """
        real_capacity = self.get_realtime_capacity(current_time_s)
        return contract_instance.verify_and_record(
            self.vpp_id,
            real_capacity,
            self.data_quality_score
        )
