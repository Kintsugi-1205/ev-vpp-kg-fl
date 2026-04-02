# kg_federated/local_parser.py
import pandas as pd

class LocalDataParser:
    def __init__(self, dataset_path):
        self.dataset_path = dataset_path

    def process_and_extract_features(self):
        """
        读取本地数据集，进行特征映射并计算灵活性裕度
        对应任务书2.2中的步骤一：本地数据预处理
        """
        try:
            df = pd.read_csv(self.dataset_path)

            # 1. 提取时间特征：将秒转换为小时 (0-23)
            # 对应任务书中的 plug_in_hour [cite: 24]
            df['plug_in_hour'] = (df['TimeOfDay_s'] // 3600) % 24

            # 2. 映射 user_id
            # 商业数据集中我们暂用 Episode_ID 或 Charger_ID 组合指代独立充电事件 [cite: 18]
            df['user_id'] = df['Episode_ID']

            # 3. 计算实际电量需求 (kWh) = 电池容量 * (目标SOC - 当前SOC) / 100
            # 对应任务书中的 kwh_demand [cite: 23]
            df['kwh_demand'] = df['Battery_Capacity_kWh'] * (df['Target_SOC_percent'] - df['SOC_percent']) / 100.0
            # 剔除负需求（已充满）
            df.loc[df['kwh_demand'] < 0, 'kwh_demand'] = 0

            # 4. 提取停留时长 (小时) [cite: 20, 21, 22]
            df['stay_duration'] = df['Actual_Stay_h']

            # 5. 计算灵活性裕度 (Flexibility Margin)
            # 公式: 停留时长 - (电量需求 / 最大充电功率)
            # 数据集中 Rated_Power_kW 为额定最大功率
            df['flexibility_margin'] = df['stay_duration'] - (df['kwh_demand'] / df['Rated_Power_kW'])

            print(f"[LocalDataParser] 成功解析 {len(df)} 条本地记录并计算了 Flexibility Margin。")
            return df

        except Exception as e:
            print(f"[LocalDataParser] 数据解析失败: {e}")
            return None