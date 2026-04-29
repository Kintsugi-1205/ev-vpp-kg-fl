# EV-VPP 跨机构治理与知识图谱数据工程

本项目围绕电动汽车充电行为数据，构建 EV-VPP 治理演示、episode 级样本、知识图谱三元组与边表，为后续集中学习和联邦学习模型提供数据底座。

## 1. 项目结构

```text
EV-VPP_1/
  data/
    raw/                         # 原始逐时刻 EV 充电数据
    episode/                     # episode 级样本
    kg/                          # 知识图谱节点、边和三元组
    vpp_scores.json              # VPP 数据质量分，可由后续训练流程更新

  scripts/
    build_episode_dataset.py     # 原始数据 -> episode 级样本
    build_kg_edges.py            # episode 样本 -> KG 节点/边/三元组

  kg_model/
    tabular_baseline.py          # 表格 MLP 基线入口
    centralized_kg.py            # 集中式 KG 学习入口
    federated_kg.py              # 联邦 KG 学习入口
    plot_training_results.py     # 三类模型指标和 loss 可视化
    data.py                      # KG 数据加载与特征构造
    models.py                    # 轻量异构 KG 多任务模型

  governance_core/               # 治理、贡献评分、结算与碳核算支撑模块
  bridge.py                      # 下游调度约束同步接口
  client.py                      # VPP 节点数据加载与实时容量估算
  governance.py                  # 治理合约入口
  main.py                        # 合约优先权生成演示
  run_governance_demo.py         # 完整治理闭环演示
  project_paths.py               # 项目路径工具
  output_viz/                    # 图表、账本和运行输出
  read_md/                       # 任务书和实施文档
```

旧版联邦图谱训练代码已移除。当前知识图谱数据由 `scripts/build_episode_dataset.py` 与 `scripts/build_kg_edges.py` 生成。

## 2. 环境准备

建议使用项目已有虚拟环境：

```bash
.\.venv\Scripts\python.exe --version
```

如果重新创建环境，至少需要：

```bash
pip install pandas numpy matplotlib
```

治理演示和后续模型实验可能还需要 `torch`、`scikit-learn`、`networkx` 等依赖，按实际脚本补充安装。

## 3. 数据生成

### 3.1 构建 episode 样本

```bash
.\.venv\Scripts\python.exe scripts\build_episode_dataset.py
```

输出：

```text
data/episode/episode_commercial.csv
data/episode/episode_highway.csv
data/episode/episode_office.csv
data/episode/episode_residential.csv
data/episode/episode_all.csv
data/episode/episode_summary.json
```

### 3.2 构建知识图谱数据

```bash
.\.venv\Scripts\python.exe scripts\build_kg_edges.py
```

输出：

```text
data/kg/nodes.csv
data/kg/edges.csv
data/kg/triples.csv
data/kg/episode_node_attributes.csv
data/kg/kg_schema.json
data/kg/kg_summary.json
```

## 4. 治理演示

### 4.1 运行合约优先权演示

```bash
.\.venv\Scripts\python.exe main.py
```

该脚本读取各 VPP 原始数据和 `data/vpp_scores.json`，估算实时容量，并生成调度优先权掩码。

### 4.2 运行完整治理闭环

```bash
.\.venv\Scripts\python.exe run_governance_demo.py
```

该脚本会执行：

1. VPP 数据使用授权登记；
2. VPP 上报可调容量和数据质量；
3. 智能合约创建训练任务；
4. 提交模型验证结果；
5. 计算贡献分、收益比例和调度优先权；
6. 生成 `Priority_Mask`；
7. 输出碳足迹核算结果；
8. 校验 `output_viz/governance_ledger.jsonl` 链式账本。

## 5. 技术模块

### 5.1 Episode 数据处理

`scripts/build_episode_dataset.py` 将逐时刻采样数据聚合为 episode 级样本，构造 SOC、停留时间、占位时间、电价时段、灵活性裕度和调度可用标签。

核心标签：

```text
Flexible_Label = Flex_Margin_h >= 0.25

Dispatchable_Flexible_Label =
    Flex_Margin_h >= 0.25
    and Human_Interference_Flag == 0
    and Overstay_h >= 0.25
```

### 5.2 知识图谱数据

`scripts/build_kg_edges.py` 基于 `episode_all.csv` 生成：

```text
Episode -> Charger
Episode -> Zone
Charger -> Zone
Episode -> TimeSlot
Episode -> TariffPeriod
Episode -> ChargerType
Episode -> SOCLevel
Episode -> Weather
Episode -> DayType
Episode -> FlexibilityClass
```

`Departure_Code` 已从当前数据集中移除，因此不再生成 `has_departure_behavior` 边。

### 5.3 治理与结算

`governance.py` 是治理合约入口，`governance_core/` 提供本地链式账本、贡献评分、权益结算和碳核算能力。

贡献评分考虑：

```text
数据量
数据质量分
极端天气或人为干扰样本
模型验证收益
当前可调容量
```

## 6. KG 模型训练

### 6.1 表格基线

```bash
.\.venv\Scripts\python.exe -m kg_model.tabular_baseline
```

输出：

```text
output_viz/kg_model/tabular_baseline_model.pt
output_viz/kg_model/tabular_baseline_metrics.json
```

### 6.2 集中式 KG 学习

```bash
.\.venv\Scripts\python.exe -m kg_model.centralized_kg
```

输出：

```text
output_viz/kg_model/centralized_kg_model.pt
output_viz/kg_model/centralized_kg_metrics.json
```

### 6.3 联邦 KG 学习

```bash
.\.venv\Scripts\python.exe -m kg_model.federated_kg
```

联邦入口按 `Scenario` 构造 `Commercial / Highway / Office / Residential` 四个客户端，每个客户端内部按 episode 顺序划分训练集，服务端执行 FedAvg。

如需将联邦质量分写回治理脚本读取的 `data/vpp_scores.json`：

```bash
.\.venv\Scripts\python.exe -m kg_model.federated_kg --write-vpp-scores
```

### 6.4 指标和 loss 可视化

```bash
.\.venv\Scripts\python.exe -m kg_model.plot_training_results --split test
.\.venv\Scripts\python.exe -m kg_model.plot_training_results --split val
```

## 7. 输出文件说明

常见输出：

| 路径 | 含义 |
|---|---|
| `data/episode/episode_all.csv` | 合并后的 episode 级样本 |
| `data/kg/triples.csv` | 知识图谱三元组 |
| `data/kg/edges.csv` | 带类型的边表 |
| `data/kg/nodes.csv` | 节点表 |
| `data/kg/episode_node_attributes.csv` | Episode 节点属性 |
| `data/vpp_scores.json` | VPP 数据质量分 |
| `output_viz/governance_ledger.jsonl` | 治理账本 |
| `output_viz/kg_model/*.json` | KG 模型训练指标 |
| `output_viz/kg_model/*.pt` | KG 模型权重 |
| `output_viz/kg_model/model_loss_curves.png` | 三类模型 loss 曲线 |
| `output_viz/kg_model/model_*_metrics.png` | 分类、回归和业务指标对比图 |
| `output_viz/kg_model/model_*_metrics_summary.csv` | 指标汇总表 |
| `output_viz/kg_model/*_final_kg_graph.png` | 最终知识图谱可视化 |
| `output_viz/kg_model/*_episode_embedding_map.png` | 模型 episode embedding 投影图 |

## 8. 推荐运行顺序

```bash
.\.venv\Scripts\python.exe scripts\build_episode_dataset.py
.\.venv\Scripts\python.exe scripts\build_kg_edges.py
.\.venv\Scripts\python.exe -m kg_model.tabular_baseline
.\.venv\Scripts\python.exe -m kg_model.centralized_kg
.\.venv\Scripts\python.exe -m kg_model.federated_kg
.\.venv\Scripts\python.exe -m kg_model.plot_training_results --split test
.\.venv\Scripts\python.exe -m kg_model.visualize_kg --model federated
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe run_governance_demo.py
```

如果只查看治理闭环，可直接运行：

```bash
.\.venv\Scripts\python.exe run_governance_demo.py
```
