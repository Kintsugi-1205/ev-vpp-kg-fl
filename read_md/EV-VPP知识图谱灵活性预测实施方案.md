# EV-VPP知识图谱灵活性预测实施方案

## 1. 目标与范围

本方案面向 EV 侧充电行为建模与 V2G 灵活性预测，统一原始逐时刻充电数据、episode 级样本、知识图谱结构、集中学习与联邦学习路线，形成可落地的数据与模型实施方案。

核心目标：

1. 将原始充电过程数据聚合为 episode 级训练样本。
2. 构建以 Episode 为中心的 EV 侧行为知识图谱。
3. 预测车辆是否具有 V2G 调度时间裕度。
4. 回归可调度时间裕度与潜在可调电量。
5. 支持集中学习基线与多聚合商联邦学习扩展。

当前工程以 `data/raw` 下四类场景数据为输入：

| 场景 | 原始文件 | 分区 |
|---|---|---|
| 商业区 | `EV_Dataset_Commercial.csv` | `Commercial_Zone` |
| 高速区 | `EV_Dataset_Highway.csv` | `Highway_Zone` |
| 办公区 | `EV_Dataset_Office.csv` | `Office_Zone` |
| 居民区 | `EV_Dataset_Residential.csv` | `Residential_Zone` |

---

## 2. 数据处理方案

### 2.1 输入字段

原始数据为逐时刻采样记录，关键字段包括：

| 字段 | 用途 |
|---|---|
| `Episode_ID` | 充电事件编号 |
| `Charger_ID` | 充电桩编号 |
| `TimeOfDay_s` | 当日秒级时间 |
| `Battery_Capacity_kWh` | 电池容量 |
| `Power_kW` | 实时功率，用于积分实际电量 |
| `SOC_percent` | 实时 SOC |
| `Rated_Power_kW` | 额定充电功率 |
| `Charger_Type_Code` | 桩类型 |
| `Target_SOC_percent` | 目标 SOC |
| `Planned_Stay_h` | 计划停留时间 |
| `Actual_Stay_h` | 实际停留时间 |
| `Parking_Grace_h` | 停车宽限时间 |
| `Tariff_CNY_per_kWh` | 分时电价 |
| `DayType_Code` | 日期类型 |
| `Weather_Code` | 天气类型 |
| `Holiday_Flag` | 节假日标记 |
| `Human_Interference_Flag` | 人为干扰标记 |
| `Overstay_s` | 达标后占位时长 |
| `Charger_Voltage_Class_V` | 桩电压等级 |

`Departure_Code` 不进入当前 episode 数据集和图谱边设计，避免模型直接依赖离站原因编码。

### 2.2 清洗规则

数据清洗只保留与训练安全性直接相关的规则：

1. 电池容量、额定功率、实际停留时间、计划停留时间必须大于 0。
2. `SOC_percent` 与 `Target_SOC_percent` 必须位于 0 到 100 之间。
3. `Power_kW` 与 `Current_A` 统一取绝对值。
4. 电压、功率和 SOC 同时无效的异常采样点剔除。

### 2.3 Episode 级聚合

逐时刻记录不直接作为图谱训练样本，需要按 `Episode_ID` 聚合。episode 样本保留以下维度：

| 类型 | 字段 |
|---|---|
| 标识 | `Episode_Key`, `Scenario`, `Episode_ID`, `Charger_ID`, `Zone_ID` |
| 时间 | `Start_Hour`, `End_Hour`, `Start_15min_Slot`, `Tariff_Period` |
| 电池与 SOC | `Battery_Capacity_kWh`, `Initial_SOC_percent`, `Final_SOC_percent`, `Target_SOC_percent`, `SOC_Gap_percent` |
| 充电桩 | `Rated_Power_kW`, `Charger_Type_Code`, `Charger_Voltage_Class_V` |
| 停留与占位 | `Planned_Stay_h`, `Actual_Stay_h`, `Parking_Grace_h`, `Overstay_s`, `Overstay_h` |
| 外部条件 | `Avg_Tariff_CNY_per_kWh`, `DayType_Code`, `Weather_Code`, `Holiday_Flag`, `Human_Interference_Flag` |
| 标签与目标 | `Energy_Actual_kWh`, `Energy_Need_kWh`, `Required_Charge_Time_h`, `Flex_Margin_h`, `Flexible_Label`, `Dispatchable_Flexible_Label`, `Flexibility_Score` |

当前生成结果位于 `data/episode`：

| 文件 | 内容 |
|---|---|
| `episode_commercial.csv` | 商业区 episode 样本 |
| `episode_highway.csv` | 高速区 episode 样本 |
| `episode_office.csv` | 办公区 episode 样本 |
| `episode_residential.csv` | 居民区 episode 样本 |
| `episode_all.csv` | 四场景合并样本 |
| `episode_summary.json` | 样本统计摘要 |

---

## 3. 标签与业务目标

### 3.1 基础变量

| 变量 | 含义 |
|---|---|
| `SOC_0` | 初始 SOC |
| `SOC_target` | 目标 SOC |
| `C_bat` | 电池容量 |
| `P_rated` | 额定充电功率 |
| `η` | 充电效率，默认 0.95 |
| `T_actual` | 实际停留时间 |
| `T_safety` | 调度安全缓冲，当前取 0.25 h |
| `Flex_Threshold` | 灵活性阈值，当前取 0.25 h |

### 3.2 充电需求与裕度

```text
Energy_Need_kWh = C_bat × max(0, SOC_target - SOC_0) / 100

Required_Charge_Time_h = Energy_Need_kWh / (P_rated × η)

Flex_Margin_h = T_actual - Required_Charge_Time_h - T_safety
```

### 3.3 标签定义

理论灵活性标签：

```text
Flexible_Label = 1, if Flex_Margin_h >= Flex_Threshold
Flexible_Label = 0, otherwise
```

调度可用标签：

```text
Dispatchable_Flexible_Label = 1
if Flex_Margin_h >= Flex_Threshold
and Human_Interference_Flag == 0
and Overstay_h >= Flex_Threshold
```

软评分：

```text
Flexibility_Score = sigmoid(a × Flex_Margin_h + b × Overstay_h - c × Human_Interference_Flag)
```

其中 `a/b/c` 可在后续根据真实调度效果校准。

### 3.4 V2G 潜在可调电量

设最低安全 SOC 为 30%：

```text
Discharge_Energy_Cap_kWh = C_bat × max(0, Final_SOC - 30) / 100

V2G_Available_Energy_kWh =
min(Discharge_Energy_Cap_kWh, P_rated × max(0, Flex_Margin_h) × η)
```

该字段表示时间和 SOC 意义上的潜在 V2G 电量。若后续接入真实双向充放电能力字段，应再加入硬件可执行性约束。

---

## 4. 知识图谱设计

### 4.1 节点类型

| 节点类型 | 含义 |
|---|---|
| `Episode` | 一次充电事件 |
| `Charger` | 充电桩 |
| `Zone` | 聚合商分区 |
| `TimeSlot` | 时间片 |
| `TariffPeriod` | 电价时段 |
| `ChargerType` | 桩型 |
| `SOCLevel` | 初始 SOC 等级 |
| `Weather` | 天气 |
| `DayType` | 日期类型 |
| `FlexibilityClass` | 灵活性类别 |

### 4.2 关系类型

| 主体 | 关系 | 客体 |
|---|---|---|
| `Episode` | `uses_charger` | `Charger` |
| `Episode` | `located_in` | `Zone` |
| `Charger` | `located_in` | `Zone` |
| `Episode` | `occurs_at` | `TimeSlot` |
| `Episode` | `has_tariff_period` | `TariffPeriod` |
| `Episode` | `has_charger_type` | `ChargerType` |
| `Episode` | `has_initial_soc_level` | `SOCLevel` |
| `Episode` | `has_weather` | `Weather` |
| `Episode` | `has_day_type` | `DayType` |
| `Episode` | `has_flexibility_class` | `FlexibilityClass` |

`has_departure_behavior` 不纳入当前设计，因为 episode 数据集中已移除 `Departure_Code`。

### 4.3 Episode 节点属性

Episode 节点属性用于模型输入和业务解释：

```text
Battery_Capacity_kWh
Initial_SOC_percent
Final_SOC_percent
Target_SOC_percent
SOC_Gap_percent
Rated_Power_kW
Planned_Stay_h
Actual_Stay_h
Parking_Grace_h
Overstay_h
Energy_Need_kWh
Required_Charge_Time_h
Flex_Margin_h
Flexible_Label
Dispatchable_Flexible_Label
V2G_Available_Energy_kWh
Human_Interference_Flag
```

### 4.4 图谱数据产物

当前图谱数据输出到 `data/kg`：

| 文件 | 内容 |
|---|---|
| `triples.csv` | 三元组表：`source, relation, target` |
| `edges.csv` | 带类型的边表 |
| `nodes.csv` | 节点表 |
| `episode_node_attributes.csv` | Episode 节点属性表 |
| `kg_schema.json` | 节点类型与边类型定义 |
| `kg_summary.json` | 图谱规模统计 |

---

## 5. 模型路线

### 5.1 集中学习基线

集中学习用于验证数据处理、图谱结构和预测任务是否有效。

数据流：

```text
多场景原始数据
→ 统一清洗与 episode 聚合
→ 全局知识图谱
→ 表格基线与图模型训练
→ 统一评估
```

推荐先建立表格模型作为可解释基线，再评估图模型增益：

```text
Logistic Regression / Random Forest / LightGBM / MLP
GraphSAGE / GAT / R-GCN / HGT
```

多任务目标：

```text
分类：Flexible_Label
回归：Flex_Margin_h
回归：V2G_Available_Energy_kWh
```

### 5.2 联邦学习路线

联邦学习用于多聚合商数据不出域场景。

数据流：

```text
本地原始数据
→ 本地 episode 样本
→ 本地知识图谱
→ 本地 GNN 训练
→ 上传模型参数或梯度
→ 中央聚合
→ 下发全局模型
```

关键原则：

1. 共享统一 schema，不共享本地原始数据。
2. 各客户端按本地场景实例化图谱。
3. 先使用 FedAvg 建立基线，再根据场景差异引入 FedProx 或个性化本地预测头。
4. 对非 IID 数据采用共享编码器加本地头的结构。
5. 隐私增强可采用安全聚合或差分隐私。

### 5.3 推荐训练结构

```text
Episode-Charger-Zone-TimeSlot 异构图
→ 共享图编码器
→ 分类头：Flexible_Label
→ 回归头：Flex_Margin_h
→ 回归头：V2G_Available_Energy_kWh
```

损失函数采用多任务加权形式：

```text
Loss = BCE(Flexible_Label)
     + α × MSE(Flex_Margin_h)
     + β × MSE(V2G_Available_Energy_kWh)
```

---

## 6. 实施阶段

### 阶段一：数据与图谱底座

目标：形成稳定、可复现的数据处理链路。

产出：

```text
data/episode/episode_all.csv
data/kg/triples.csv
data/kg/edges.csv
data/kg/nodes.csv
data/kg/episode_node_attributes.csv
```

### 阶段二：集中学习验证

目标：验证标签、特征和图结构是否能支撑灵活性预测。

产出：

```text
表格基线模型
全局图模型
分类与回归评估结果
错误样本分析
```

### 阶段三：联邦学习验证

目标：模拟多聚合商数据不出域训练。

划分方式：

```text
Commercial / Highway / Office / Residential
作为四个本地客户端
```

产出：

```text
本地模型结果
联邦聚合模型结果
各客户端贡献与质量评分
```

### 阶段四：个性化联邦模型

目标：解决不同场景的非 IID 行为差异。

结构：

```text
共享图编码器 + 场景本地预测头
```

---

## 7. 评估指标

### 7.1 分类指标

```text
Accuracy
Precision
Recall
F1-score
ROC-AUC
PR-AUC
```

正样本较少时，优先关注 `Recall` 与 `PR-AUC`。

### 7.2 回归指标

```text
MAE
RMSE
R²
```

### 7.3 调度业务指标

```text
可调车辆识别率
误判可调车辆比例
平均可调时间预测误差
聚合可调容量误差
```

其中误判可调车辆比例需要重点控制，避免将不可调车辆错误纳入 V2G 调度池。

---

## 8. 推理与系统输出

新 episode 进入系统后，推理流程如下：

```text
读取实时或预约信息
→ 构造 episode 级特征
→ 写入本地或全局知识图谱
→ 建立与 Charger、Zone、TimeSlot、Weather、DayType 等节点的关系
→ 图模型输出灵活性概率、时间裕度和潜在可调电量
→ 调度系统根据阈值纳入或排除 V2G 调度池
```

系统输出：

```text
Episode_Key
P(Flexible)
Flex_Margin_h
Dispatchable_Flexible_Label
V2G_Available_Energy_kWh
Risk_Level
```

建议调度规则：

```text
P(Flexible) > 0.7
and Flex_Margin_h > 0.25
and Human_Interference_Flag == 0
```

满足条件的 episode 可进入 V2G 调度池；否则仅用于充电侧需求响应或风险监控。

---

## 9. 工程约束与注意事项

1. 训练样本必须在 episode 级构造，避免同一 episode 的逐时刻记录泄漏到训练和测试两侧。
2. 数据划分应优先按时间或 episode 顺序进行，避免随机拆分造成泄漏。
3. `Dispatchable_Flexible_Label` 是调度可用标签，不等同于硬件真实可执行 V2G；后续应接入 `V2G_Enabled` 或双向桩能力字段。
4. 当前 `Departure_Code` 不作为模型输入和图谱关系，调度可用性由裕度、占位时间与人为干扰共同约束。
5. 图模型需要与表格基线对比，只有当图结构带来稳定增益时，才应进入联邦 GNN 工程化阶段。
6. 联邦学习阶段应记录各客户端样本量、正负样本比例、极端天气或人为干扰样本占比，用于贡献度和质量评分。

---

## 10. 最终架构

最终系统由以下模块组成：

```text
原始数据接入
→ episode 样本构建
→ 本地/全局知识图谱
→ 集中学习基线
→ 联邦图模型
→ Episode 级灵活性预测
→ VPP 调度与风险控制
```

该方案以 episode 为预测单元，以知识图谱表达场景、时间、充电桩和行为结构，以集中学习验证效果，以联邦学习支撑多聚合商协同建模，最终服务于 V2G 灵活性识别、可调容量估计和 VPP 调度优化。
