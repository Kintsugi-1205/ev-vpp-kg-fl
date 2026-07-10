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
  kg/                         # KG 节点、边、三元组、schema
  scores/                     # vpp_scores.json、client_metrics.json

src/ev_vpp/
  data_pipeline/              # 原始数据 -> episode -> KG
  learning/                   # 表格基线、集中式 KG、联邦 KG
  governance/                 # 合约、贡献评分、结算、链式账本、存证
  carbon/                     # 双轨碳核算与内部碳效积分
  dispatch/                   # Priority_Mask 与碳敏感调度规则
  pipelines/                  # 端到端流程入口

outputs/
  ledgers/                    # governance_ledger.jsonl
  models/                     # 模型权重和训练指标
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

知识图谱节点类型：

```text
Episode
Charger
Zone
TimeSlot
TariffPeriod
ChargerType
SOCLevel
Weather
DayType
Day
FlexibilityClass
```

核心关系：

```text
Episode uses_charger Charger
Episode located_in Zone
Charger located_in Zone
Episode occurs_on Day
Episode occurs_at TimeSlot
Episode has_tariff_period TariffPeriod
Episode has_charger_type ChargerType
Episode has_initial_soc_level SOCLevel
Episode has_weather Weather
Episode has_day_type DayType
Episode has_flexibility_class FlexibilityClass
```

主要输出：

```text
data/episode/episode_all.csv
data/kg/nodes.csv
data/kg/edges.csv
data/kg/triples.csv
data/kg/episode_node_attributes.csv
data/kg/kg_schema.json
data/kg/kg_summary.json
```

## 4. 模型与联邦训练

训练入口：

```text
ev_vpp.learning.train_tabular       # 表格 MLP 基线
ev_vpp.learning.train_centralized   # 集中式 KG 模型
ev_vpp.learning.train_federated     # 联邦 KG 模型
```

联邦客户端按 `Scenario` 划分：

```text
Commercial
Highway
Office
Residential
```

默认联邦策略：

```text
aggregation = positive
use_pos_weight = true
positive_lambda = 5.0
```

支持聚合方式：

```text
sample    # 传统按样本量加权 FedAvg
uniform   # 客户端均权
positive  # 样本量 + 正样本贡献加权
```

分类阈值不固定为 `0.5`，训练过程会在验证集上搜索阈值。

模型选择优先级：

```text
dispatchable_recall
dispatchable_f1
dispatchable_pr_auc
-margin_mae
```

联邦输出：

```text
outputs/models/federated_kg_model.pt
outputs/models/federated_metrics.json
data/scores/vpp_scores.json
data/scores/client_metrics.json
```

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

碳存证演示会话不直接抽取训练集记录。`build-data` 使用 episode 数据训练场景高斯 Copula，并将分位数曲线、相关矩阵和场景概率保存到 `outputs/models/charging_session_generator.json`；`carbon init-demo` 仅加载该模型生成新的合成会话。

正式积分以版本化策略 `configs/carbon_credit_policy.json` 为准：位置口径减排量叠加减排率奖励和数据质量折扣；已核销且完成时段匹配的绿证只进入市场口径与绿电得分。周期碳效分占综合调度优先分的 30%，收益分成仍只按数据贡献分计算。详细公式见 `docs/carbon_credit_policy_v2.md`。

调度层位于 `ev_vpp.dispatch`。第一版采用规则基线，不直接实现 SAC/PPO。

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
ev_vpp.pipelines.build_data
ev_vpp.pipelines.train_models
ev_vpp.pipelines.run_governance
ev_vpp.pipelines.run_demo
ev_vpp.pipelines.carbon_attestation
```

详细启动命令见 `docs/QUICKSTART.md`。

验收命令：

```bash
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
