# EV-VPP Quickstart

所有命令均从项目根目录运行。

## 1. 环境与数据

```bash
python -m pip install numpy pandas scikit-learn torch pytest
```

`data/raw/` 必须包含四个场景各 D01–D14、合计 56 个文件：

```text
EV_Dataset_<Commercial|Highway|Office|Residential>_Dxx.csv
```

固定隔离划分为 D01–D10 训练、D11–D12 验证、D13–D14 测试。Scaler、类别词表、KMeans 中心和相关边只在训练区间拟合。

## 2. KG v2 数据构建与校验

```bash
python run.py kg-build
python run.py kg-validate
```

主要输出：

```text
data/episode/episode_all.csv
data/kg/nodes.csv
data/kg/edges.csv
data/kg/temporal_5min.csv
data/kg/correlation_edges.csv
data/kg/vehicle_inference.json
data/kg/source_hashes.json
data/kg/validation_report.json
```

构建器生成 Region/GridNode/VPP/Station/Charger/Event 层级图、匿名 VehicleSession、训练期 KMeans 推断车辆类、版本化碳记录，以及训练期 Charger Top-5 相关边。缺少真实拓扑时只生成 `derived_logical_topology`，不会伪造坐标。

## 3. 模型训练

按依赖顺序训练全部固定配置：

```bash
python run.py kg-train-all
```

也可以分步运行：

```bash
python run.py kg-train-embeddings
python run.py kg-train-flexibility
python run.py kg-train-forecast
python run.py kg-train-recommender
python run.py kg-train-federated
```

联邦训练依赖本次主数据生成的集中式灵活性 checkpoint，因此单独运行时应先执行 `kg-train-flexibility`。所有产物写入：

```text
outputs/kg/models/
outputs/kg/metrics/
data/kg/embeddings/
data/kg/scores/
```

负荷预测报告同时包含 STGNN、LSTM 和 Persistence；灵活性报告包含表格基线。对照基线不会进入治理。

## 4. 治理闭环

```bash
python run.py governance
```

只有联邦验证集满足以下门禁才存在 `data/kg/scores/approved_vpp_scores.json`：

```text
dispatchable_recall >= 0.80
false_dispatch_rate <= 0.25
margin_r2 >= 0
所有关键指标为有限值
```

门禁失败时保留 checkpoint 和 `model_rejection.json`，治理命令终止且不回退旧模型或表格基线。

## 5. 一键演示、碳存证与测试

```bash
python run.py demo
python run.py carbon train-generator
python run.py carbon init-demo
python run.py carbon verify
python run.py carbon serve --port 8000
python run.py test
```

`demo` 依次执行 KG 构建、全部 KG v2 训练和治理。可用 `python run.py --help` 查看当前命令；旧 KG 命令已移除并返回 `Unknown command`。
