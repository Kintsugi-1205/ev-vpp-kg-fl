# EV-VPP 整体技术文档

## 1. 总体目标

本项目面向负荷聚合平台、电网和多类公共充电场景，构建 EV-VPP 跨机构协同治理、知识图谱灵活性预测、碳核算与调度约束输出闭环。

总体技术路线：

```text
数据贡献与授权 -> Episode 样本 -> 知识图谱与联邦训练 -> 贡献评分与区块链存证 -> 碳效调度约束输出
```

系统目标不是单独演示知识图谱、区块链或调度算法，而是将多方数据贡献、模型训练收益、调度优先权、碳核算和审计存证串成一个可复现的工程流程。

## 2. 项目结构

源码统一位于 `src/ev_vpp`，不再保留旧脚本入口和重复实现。

```text
configs/
  scenarios.yaml              # 场景和全局参数
  training.yaml               # 联邦训练和模型参数

data/
  raw/                        # EV_Dataset_<Scenario>_Dxx.csv
  episode/                    # episode 级样本
  kg/                         # KG v2、五分钟图、Embedding、批准分数

src/ev_vpp/
  data_pipeline/              # 原始数据 -> episode
  kg/                         # KG v2 数据、图模型、规则、训练和校验
  learning/                   # 表格对照和共享指标/聚合工具
  governance/                 # 合约、贡献评分、结算、链式账本、存证
  carbon/                     # 双轨碳核算与内部碳效积分
  dispatch/                   # Priority_Mask 与碳敏感调度规则
  pipelines/                  # 端到端流程入口

outputs/
  ledgers/                    # governance_ledger.jsonl
  kg/                         # KG v2 模型权重、manifest 和指标
  models/                     # 非 KG 模型
  reports/                    # settlement_results.json
  figures/
```

## 3. 数据与知识图谱链路

原始数据放置在 `data/raw/`，文件名遵循：

```text
EV_Dataset_<Scenario>_Dxx.csv
```

支持场景：

```text
Commercial
Highway
Office
Residential
```

`ev_vpp.data_pipeline.episodes` 将逐时刻充电记录聚合为 episode 级样本。核心输出字段：

```text
Episode_Key
Scenario
Flexible_Label
Dispatchable_Flexible_Label
Flex_Margin_h
V2G_Available_Energy_kWh
Human_Interference_Flag
```

核心公式：

```text
Energy_Need_kWh = Battery_Capacity_kWh * max(0, Target_SOC_percent - Initial_SOC_percent) / 100
Required_Charge_Time_h = Energy_Need_kWh / (Rated_Power_kW * 0.95)
Flex_Margin_h = Actual_Stay_h - Required_Charge_Time_h - 0.25
```

标签定义：

```text
Flexible_Label = 1 if Flex_Margin_h >= 0.25 else 0

Dispatchable_Flexible_Label = 1
if Flex_Margin_h >= 0.25
and Human_Interference_Flag == 0
and Overstay_h >= 0.25
else 0
```

V2G 可调电量：

```text
Discharge_Energy_Cap_kWh =
Battery_Capacity_kWh * max(0, Final_SOC_percent - 30) / 100

V2G_Available_Energy_kWh =
min(Discharge_Energy_Cap_kWh, max(0, Flex_Margin_h) * Rated_Power_kW * 0.95)
```

`Departure_Code` 可存在于原始数据中，但不进入模型输入和知识图谱关系。

KG v2 统一节点类型：

```text
Region
GridNode
VPP
Station
Charger
VehicleSession
InferredVehicleClass
ChargingEvent
ParkingEvent
CarbonRecord
PolicyRule
DemandResponseEvent
DispatchPolicyProfile
Episode
TimeSlot
TariffPeriod
ChargerType
SOCLevel
Weather
DayType
Day
FlexibilityClass
```

边统一使用 `edge_id/source/relation/target/weight/confidence/provenance/version`。核心关系：

```text
VPP connected_to GridNode
Station aggregated_by VPP
Charger located_in Station
Episode uses_charger Charger
Episode has_vehicle_session VehicleSession
VehicleSession inferred_as InferredVehicleClass
Episode occurs_on Day
Episode starts_at TimeSlot
Episode uses_tariff TariffPeriod
Charger has_charger_type ChargerType
VehicleSession has_soc_level SOCLevel
Episode has_weather Weather
Episode has_day_type DayType
Episode classified_as FlexibilityClass
```

每个同名 Charger ID 都包含场景，避免跨场景冲突。未知区域固定为 `Region_UNSPECIFIED`；Station/GridNode 是标记为 `derived_logical_topology` 的逻辑拓扑，不包含虚构经纬度。车辆类用 D01–D10 的电池容量、额定功率、电压和充电类型执行固定 `KMeans(k=8, seed=42)`，D11–D14 只按最近中心分配。

一秒级记录按场景、日期和 Charger 聚合为五分钟数据。训练期同场景 Charger 相关分为 `0.7×|功率相关| + 0.3×|占用相关|`，每节点最多保留 Top-5 且最低 0.3；验证和测试阶段不重算图。

主要输出：

```text
data/episode/episode_all.csv
data/kg/nodes.csv
data/kg/edges.csv
data/kg/triples.csv
data/kg/episode_node_attributes.csv
data/kg/kg_schema.json
data/kg/kg_summary.json
data/kg/temporal_5min.csv
data/kg/correlation_edges.csv
data/kg/vehicle_inference.json
data/kg/source_hashes.json
```

## 4. 模型与联邦训练

KG v2 训练入口：

```text
ev_vpp.kg.train_embeddings          # 五模态 64 维 Embedding
ev_vpp.kg.train_flexibility         # HeteroTemporalKGModel
ev_vpp.kg.train_forecast            # STGNN 三步负荷预测
ev_vpp.kg.train_recommender         # Charger/场景 Top-K
ev_vpp.kg.train_federated           # 四场景联邦细化
```

联邦客户端按 `Scenario` 划分：

```text
Commercial
Highway
Office
Residential
```

固定快速训练：

```text
Embedding 5 epochs，patience 2
集中式灵活性 10 epochs，hidden 64，4 heads，patience 3
STGNN 10 epochs，hidden 64，2 graph layers，patience 3
推荐 5 epochs，patience 2
联邦 5 rounds，每客户端每轮 1 local epoch
```

分类阈值不固定为 `0.5`，训练过程会在验证集上搜索阈值。

分类阈值只在 D11–D12 验证集的 0.05–0.95 网格中选择。联邦治理门禁：

```text
dispatchable_recall >= 0.80
false_dispatch_rate <= 0.25
margin_r2 >= 0
关键指标有限
```

联邦输出：

```text
outputs/kg/models/
outputs/kg/metrics/
data/kg/scores/approved_vpp_scores.json
```

门禁失败时仍保存模型和拒绝报告，但删除批准分数并阻止治理。表格、LSTM 和 Persistence 仅用于对照报告。

## 5. 治理、存证与结算

治理层位于 `ev_vpp.governance`，负责将模型贡献和调度权益连接起来。

主要能力：

```text
DataUsagePolicy
TrainingTask
GovernanceContract
ContributionScorer
ValueSettlement
BlockchainLedger
AttestationPayload
```

治理流程：

```text
VPP 登记数据使用授权
-> VPP 上报容量和数据质量分
-> 合约创建联邦训练任务
-> 提交模型验证结果
-> 计算贡献分和收益分配
-> 生成 Priority_Mask
-> 记录双轨碳核算和碳效积分存证
```

链式账本输出：

```text
outputs/ledgers/governance_ledger.jsonl
```

上链存证只写审计元数据和哈希，不写原始隐私数据。典型字段：

```text
record_type
subject_hash
data_hash
source
permission_scope
model_version
carbon_points
credit_policy_version
transaction_ref
created_at
```

## 6. 碳核算与调度

`ev_vpp.carbon.accounting.CarbonAccountingService` 提供位置/市场双轨排放和内部碳效积分。实际时段因子缺失时，演示流程仍可根据绿电比例估计位置碳强度：

```text
carbon_intensity = default_grid_intensity * (1 - 0.85 * grid_green_ratio)
```

碳存证演示会话不直接抽取训练集记录。`carbon train-generator` 使用 episode 数据训练场景高斯 Copula，并将分位数曲线、相关矩阵和场景概率保存到 `outputs/models/charging_session_generator.json`；`carbon init-demo` 仅加载该模型生成新的合成会话。

正式积分以版本化策略 `configs/carbon_credit_policy.json` 为准：位置口径减排量叠加减排率奖励和数据质量折扣；已核销且完成时段匹配的绿证只进入市场口径与绿电得分。周期碳效分占综合调度优先分的 30%，收益分成仍只按数据贡献分计算。详细公式见 `docs/carbon_credit_policy_v2.md`。

调度层位于 `ev_vpp.dispatch`。KG v2 的规则执行器作为调度前置层，先执行授权/SOC 等硬约束，再计算成本、收益、碳奖励和多目标分；第一版不直接实现 SAC/PPO。

调度输入：

```text
Priority_Mask
P(Flexible)
Flex_Margin_h
V2G_Available_Energy_kWh
Rated_Power_kW
Human_Interference_Flag
grid_ci_g_per_kwh
```

调度规则：

```text
无优先权、低灵活性概率、裕度不足或有人为干扰 -> 不进入调度池
高碳时段且具备 V2G 能力 -> power_multiplier = -1.0
低碳时段 -> power_multiplier = 1.0
中间碳强度时段 -> power_multiplier = 0.0，延迟到更低碳时段
```

## 7. 碳足迹存证子系统

原独立碳足迹存证演示能力已整理进主项目，作为独立于治理闭环账本的 EV 碳足迹存证子系统。该子系统用于演示充电会话位置/市场双轨排放、减排量和内部碳效积分的链式存证。

核心模块：

```text
ev_vpp.carbon.sessions                    # 充电会话模型和双轨排放结果
ev_vpp.carbon.credits                     # 版本化碳效积分与周期调度分
ev_vpp.governance.carbon_attestation       # 存证服务、样例数据、报告、篡改演示
ev_vpp.governance.carbon_attestation_web   # 标准库 Web 输入页和 API
ev_vpp.pipelines.carbon_attestation        # CLI 入口
```

链上/链下数据分离：

```text
链上账本:
  关键碳足迹结果
  payload hash
  previous hash
  block hash
  timestamp

链下文件:
  sample_charging_data.json
  HTML 报告
  摘要 JSON
```

车辆 ID 在进入账本前会哈希化，账本不写入明文车辆 ID。当前后端为本地 JSONL 链式账本，后续可用相同服务边界替换为 Fabric/FISCO BCOS。

碳足迹存证命令：

```bash
python -m ev_vpp.pipelines.carbon_attestation init-demo
python -m ev_vpp.pipelines.carbon_attestation add --vehicle EV001 --station ST-1 --charge-kwh 18.5 --green-ratio 0.72 --grid-ci 315
python -m ev_vpp.pipelines.carbon_attestation verify
python -m ev_vpp.pipelines.carbon_attestation tamper-demo
python -m ev_vpp.pipelines.carbon_attestation serve --port 8000
```

输出：

```text
outputs/ledgers/carbon_attestation_ledger.jsonl
outputs/ledgers/tampered_carbon_attestation_ledger.jsonl
outputs/reports/sample_charging_data.json
outputs/reports/carbon_attestation_summary.json
outputs/reports/carbon_attestation_report.html
```

Web 输入页和 HTML 报告只是演示层，不改变核心治理流程，也不会把演示充电会话写入 `governance_ledger.jsonl`。

## 8. 运行入口与验收

常用入口：

```text
ev_vpp.kg.builder
ev_vpp.kg.train_all
ev_vpp.kg.validation
ev_vpp.pipelines.run_governance
ev_vpp.pipelines.run_demo
ev_vpp.pipelines.carbon_attestation
```

详细启动命令见 `docs/QUICKSTART.md`。

验收命令：

```bash
python run.py kg-build
python run.py kg-train-all
python run.py kg-validate
python run.py governance
PYTHONDONTWRITEBYTECODE=1 python -m pytest -q
```

当前长期维护文档：

```text
README.md
docs/EV-VPP整体技术文档.md
docs/QUICKSTART.md
read_md/总体任务目标.md
read_md/数据集场景参数约束清单.md
```
