# EV-VPP 跨机构联邦治理与碳核算演示项目

本项目用于演示“负荷聚合平台-电网跨机构协同联邦治理模式”。系统围绕电动汽车充电行为数据，在不暴露原始数据的前提下完成联邦建模、贡献评估、调度优先权分配、价值结算和碳足迹核算。

## 1. 项目结构

```text
EV-VPP_1/
  data/                         # 数据文件与训练产物
    EV_Dataset_Commercial.csv
    EV_Dataset_Highway.csv
    EV_Dataset_Office.csv
    EV_Dataset_Residential.csv
    vpp_scores.json

  governance_core/              # 跨机构治理支撑模块
    blockchain_ledger.py         # 本地链式账本，提供可追溯审计
    carbon_accounting.py         # 碳足迹核算服务
    contribution.py              # 数据贡献评分
    settlement.py                # 价值共享与权益结算

  kg_federated/                 # 联邦知识图谱/联邦学习模块
    local_parser.py              # 本地数据解析与特征提取
    local_gnn.py                 # 本地图模型/嵌入模型训练
    secure_aggregation.py        # 安全聚合模拟：裁剪、加噪、隐私预算
    server_aggregator.py         # FedAvg 聚合器
    knowledge_api.py             # 下游知识向量输出接口
    validator.py                 # t-SNE 等可视化验证

  main.py                        # 子任务 1：合约优先权生成演示
  subtask2_demo.py               # 子任务 2：联邦训练演示
  visualize_global_predictions.py # 全局模型泛化预测可视化
  run_governance_demo.py         # 完整治理闭环演示
  project_paths.py               # 统一路径管理
  output_viz/                    # 图表、账本和运行输出
  read_md/                       # 任务书和过程文档
```

## 2. 环境准备

建议使用 Python 3.8+。当前项目已有 `.venv` 时，可以直接使用：

```bash
.\.venv\Scripts\python.exe main.py
```

如果重新创建环境，安装基础依赖：

```bash
pip install pandas numpy matplotlib networkx torch scikit-learn
```

数据文件必须位于 `data/` 目录。代码统一通过 `project_paths.py` 中的 `data_path()` 读取数据，不建议在脚本中写死数据绝对路径。

## 3. 运行指南

### 3.1 运行完整治理闭环

```bash
.\.venv\Scripts\python.exe run_governance_demo.py
```

该脚本会执行：

1. VPP 数据使用授权登记；
2. VPP 上报可调容量和数据质量；
3. 智能合约创建联邦训练任务；
4. 提交模型验证结果；
5. 计算贡献分、收益比例、调度优先权积分；
6. 生成 `Priority_Mask`；
7. 输出碳足迹核算结果；
8. 校验 `output_viz/governance_ledger.jsonl` 链式账本。

### 3.2 运行合约优先权演示

```bash
.\.venv\Scripts\python.exe main.py
```

该脚本读取 `data/vpp_scores.json`，结合实时容量生成优先权掩码，并模拟向下游调度模块下发。

### 3.3 运行联邦知识图谱训练

```bash
.\.venv\Scripts\python.exe subtask2_demo.py
```

运行后会更新 `data/vpp_scores.json`，并在 `output_viz/` 下生成联邦训练损失曲线、知识图谱拓扑、t-SNE 聚类图等。

### 3.4 运行全局模型泛化验证

```bash
.\.venv\Scripts\python.exe visualize_global_predictions.py
```

该脚本会抽取多场景验证样本，输出全局模型预测值与真实灵活性裕量的对比图。

## 4. 技术路线说明

系统技术路线分为四层。

### 4.1 区块链式联邦治理

`governance.py` 是治理合约入口，`governance_core/blockchain_ledger.py` 提供本地链式账本。每次数据贡献、任务下发、验证结果、收益结算都会写入账本。账本通过 `prev_hash` 和 `block_hash` 串联，支持审计校验。

当前实现是本地模拟版，不连接真实链。真实部署时，可以把 `BlockchainLedger.append_transaction()` 替换为联盟链交易提交接口。

### 4.2 数据贡献与价值共享

`governance_core/contribution.py` 根据以下因素计算贡献分：

- 数据量；
- 数据质量分；
- 极端天气或人为干扰等高价值场景数量；
- 模型验证指标相对基线的提升；
- 当前 VPP 可调容量。

`governance_core/settlement.py` 将贡献分转化为：

- 调度优先权积分；
- 收益分成比例；
- 碳核算服务额度；
- 是否获得 `priority_token`。

### 4.3 联邦训练与安全聚合

`kg_federated/local_parser.py` 从本地 CSV 提取用户、时间、天气、充电桩类型、灵活性裕量等特征。`kg_federated/local_gnn.py` 在本地训练嵌入模型，用于预测车辆充电灵活性。

`kg_federated/secure_aggregation.py` 对完整模型参数执行裁剪和加噪，模拟隐私保护上传。`kg_federated/server_aggregator.py` 支持两种聚合：

- 旧版：只聚合 `user_emb` 权重矩阵；
- 新版：聚合完整 `state_dict`，更接近真实 FedAvg。

### 4.4 碳足迹核算

`governance_core/carbon_accounting.py` 根据 VPP 当前可调容量、时间片长度和电网绿电比例估算碳排放。当前使用简化公式：

```text
carbon_intensity = default_grid_intensity * (1 - 0.85 * grid_green_ratio)
emission = energy_kWh * carbon_intensity
```

如果有真实电网碳强度数据，可直接替换该模块中的碳强度计算逻辑。

## 5. 调参指南

### 5.1 合约与结算参数

位置：`governance.py`

- `capacity_threshold`：VPP 获得初始调度资格的容量门槛，默认 `100.0 kW`。
- `quality_threshold`：数据质量门槛，默认 `0.8`。
- `settlement_priority_threshold`：贡献分获得结算优先权的阈值，默认 `0.55`。

影响：

- 提高 `capacity_threshold` 会减少可获得优先调度的 VPP。
- 提高 `quality_threshold` 会强化数据质量约束。
- 提高 `settlement_priority_threshold` 会让 `Priority_Mask` 更严格。

### 5.2 贡献评分权重

位置：`governance_core/contribution.py`

默认权重：

```python
volume_weight = 0.25
quality_weight = 0.30
extreme_weight = 0.15
model_gain_weight = 0.20
capacity_weight = 0.10
```

建议：

- 如果研究重点是“极端场景高价值数据”，提高 `extreme_weight`。
- 如果强调模型效果，增加 `model_gain_weight`。
- 如果强调可调资源规模，增加 `capacity_weight`。

### 5.3 联邦训练参数

位置：`subtask2_demo.py`

- `FL_ROUNDS`：联邦聚合轮数，默认 `50`。
- `epochs`：每个客户端本地训练轮数，当前调用中为 `10`。
- `patience`：早停轮数，默认 `10`。
- `num_user_buckets`：用户哈希桶数量，影响隐私压缩和模型容量。
- `hidden_dim`：嵌入维度，影响表达能力和过拟合风险。

建议：

- 数据规模较大时，先把 `FL_ROUNDS` 调小到 `5-10` 验证流程。
- 如果训练误差下降慢，可以增加 `hidden_dim` 或本地 `epochs`。
- 如果模型过拟合或运行慢，降低 `hidden_dim` 和 `num_user_buckets`。

### 5.4 安全聚合参数

位置：`kg_federated/secure_aggregation.py`

- `clip_norm`：权重裁剪上限，默认 `5.0`。
- `noise_scale`：Laplace 噪声强度，默认 `0.01`。
- `epsilon_per_round`：每轮隐私预算记录值，默认 `0.1`。

建议：

- 增大 `noise_scale` 可增强隐私保护，但会降低模型精度。
- 降低 `clip_norm` 可抑制异常客户端更新，但可能损失有效信息。

### 5.5 碳核算参数

位置：`governance_core/carbon_accounting.py`

- `default_grid_intensity`：默认电网碳强度，默认 `650 gCO2/kWh`。
- `grid_green_ratio`：绿电比例，运行脚本中默认 `0.55`。
- `duration_h`：核算时间片长度，`run_governance_demo.py` 中默认 `0.5 h`。

建议：

- 有地区真实碳因子时，优先替换 `default_grid_intensity`。
- 做时序分析时，应将 `grid_green_ratio` 改为分时序列。

## 6. 输出文件说明

`output_viz/` 下常见输出：

- `governance_ledger.jsonl`：治理账本；
- `federated_loss_curve.png`：联邦训练损失曲线；
- `global_knowledge_graph.png`：全局知识图谱可视化；
- `tsne_user_clustering.png`：用户画像向量聚类；
- `tsne_weather_impact.png`：天气因素影响可视化；
- `global_combined_prediction_vs_actual.png`：全局预测与真实值对比。

`data/vpp_scores.json` 是联邦训练输出的数据质量分，会被 `main.py` 和 `run_governance_demo.py` 读取。

## 7. 常见问题

### 找不到 CSV 数据

确认 4 个数据文件在 `data/` 下。不要把 CSV 放在项目根目录。

### 中文图表乱码

脚本已尝试设置 `SimHei`、`Microsoft YaHei` 等字体。如果机器没有中文字体，图表标题可能显示方块。安装中文字体后重新运行即可。

### 运行联邦训练较慢

先降低 `subtask2_demo.py` 中的 `FL_ROUNDS` 和本地 `epochs`，确认流程无误后再提高参数。

### 账本校验失败

说明 `output_viz/governance_ledger.jsonl` 的历史记录可能被手工改动。删除该文件后重新运行 `run_governance_demo.py` 可生成新账本。

## 8. 推荐运行顺序

```bash
.\.venv\Scripts\python.exe subtask2_demo.py
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe run_governance_demo.py
.\.venv\Scripts\python.exe visualize_global_predictions.py
```

如果只想快速查看完整治理闭环，直接运行：

```bash
.\.venv\Scripts\python.exe run_governance_demo.py
```
