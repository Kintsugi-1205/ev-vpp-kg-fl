# vpp_node/client.py
import pandas as pd
# 从新建的知识图谱包中导入解析器
from kg_federated.local_parser import LocalDataParser


class VPPClient:
    def __init__(self, vpp_id, dataset_path=None, manual_capacity=None):
        self.vpp_id = vpp_id
        self.dataset_path = dataset_path
        self.data_quality_score = 0.8

        self.manual_capacity = manual_capacity

        # 内部缓存
        self.raw_df = None  # 原始数据
        self.graph_data = None  # 为子任务2图神经网络准备的特征数据

        # 如果存在本地数据集，执行统一的加载与预处理
        if self.dataset_path:
            self._load_and_preprocess_local_data()

    def _load_and_preprocess_local_data(self):
        """
        统一的本地数据流水线：同时满足容量解析(子任务1)和特征提取(子任务2)
        """
        # 1. 初始化解析器并生成图谱所需特征数据
        parser = LocalDataParser(self.dataset_path)
        self.graph_data = parser.process_and_extract_features()

        # 2. 缓存原始数据供子任务1的动态容量计算使用
        if self.graph_data is not None:
            self.raw_df = self.graph_data
            print(f"[{self.vpp_id}] VPP节点数据加载完毕，准备就绪。")

    def get_realtime_capacity(self, current_time_s=None, time_window=1800):
        """
        (与之前逻辑一致) 计算VPP动态实时容量，剔除SOC>95%的车辆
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
        [新增接口] 供本地图神经网络(Local GNN)调用，获取清洗后的特征
        """
        if self.graph_data is not None:
            # 只暴露图网络需要的高维特征，隐藏敏感细节
            return self.graph_data[['user_id', 'plug_in_hour', 'flexibility_margin']]
        return None

    def upload_to_contract(self, contract_instance, current_time_s=None):
        """
        [子任务1.2] 将本地数据提交给智能合约进行验证
        """
        real_capacity = self.get_realtime_capacity(current_time_s)
        return contract_instance.verify_and_record(
            self.vpp_id,
            real_capacity,
            self.data_quality_score
        )