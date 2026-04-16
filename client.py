# vpp_node/client.py
import pandas as pd
# 从新建的知识图谱包中导入解析器
from kg_federated.local_parser import LocalDataParser


class VPPClient:
    def __init__(self, vpp_id, dataset_path=None, manual_capacity=None):
        # 节点唯一标识
        self.vpp_id = vpp_id
        # 数据集源路径
        self.dataset_path = dataset_path
        # 预设或计算得出的数据质量评估分（在联邦机制中动态更新或预设基准）
        self.data_quality_score = 0.8
        # 手动覆盖的可调容量（如果不提供，将通过数据实时估算）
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
        使用 LocalDataParser 按特征集格式对原始 CSV 文件进行解析转换。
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
        [新增接口] 供本地图神经网络(Local GNN)调用，获取清洗后的特征
        屏蔽无关数据行，只返回与图网络特征重构相关的核心指标。
        """
        if self.graph_data is not None:
            # 只暴露图网络需要的高维特征，隐藏敏感细节
            return self.graph_data[['user_id', 'plug_in_hour', 'flexibility_margin']]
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