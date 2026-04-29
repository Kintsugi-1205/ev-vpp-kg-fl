# KG Model

本目录包含两条知识图谱学习路线：

| 文件 | 用途 |
|---|---|
| `data.py` | 读取 `data/episode` 与 `data/kg`，构造数值特征和 KG 邻居 embedding 输入 |
| `models.py` | 轻量异构 KG 多任务模型 |
| `training.py` | 训练、评估、FedAvg 工具函数 |
| `centralized_kg.py` | 集中式知识图谱学习入口 |
| `federated_kg.py` | 联邦知识图谱学习入口 |
| `tabular_baseline.py` | 表格 MLP 基线入口 |
| `plot_training_results.py` | 三类模型 loss 与指标对比图 |
| `visualize_kg.py` | 最终 KG 拓扑与模型 embedding 可视化 |

## 表格基线训练

```bash
.\.venv\Scripts\python.exe -m kg_model.tabular_baseline
```

输出：

```text
output_viz/kg_model/tabular_baseline_model.pt
output_viz/kg_model/tabular_baseline_metrics.json
```

## 集中式训练

```bash
.\.venv\Scripts\python.exe -m kg_model.centralized_kg
```

输出：

```text
output_viz/kg_model/centralized_kg_model.pt
output_viz/kg_model/centralized_kg_metrics.json
```

## 联邦训练

```bash
.\.venv\Scripts\python.exe -m kg_model.federated_kg
```

按 `Scenario` 将 `Commercial / Highway / Office / Residential` 划分为本地客户端，执行 FedAvg。

输出：

```text
output_viz/kg_model/federated_kg_model.pt
output_viz/kg_model/federated_kg_metrics.json
output_viz/kg_model/federated_vpp_scores.json
```

如需让治理脚本读取最新联邦质量分：

```bash
.\.venv\Scripts\python.exe -m kg_model.federated_kg --write-vpp-scores
```

## 指标与 loss 可视化

```bash
.\.venv\Scripts\python.exe -m kg_model.plot_training_results --split test
```

输出：

```text
output_viz/kg_model/model_loss_curves.png
output_viz/kg_model/model_test_classification_metrics.png
output_viz/kg_model/model_test_regression_metrics.png
output_viz/kg_model/model_test_business_metrics.png
output_viz/kg_model/model_test_metrics_summary.csv
```

## 可视化

```bash
.\.venv\Scripts\python.exe -m kg_model.visualize_kg --model federated
```

输出：

```text
output_viz/kg_model/federated_final_kg_graph.png
output_viz/kg_model/federated_episode_embedding_map.png
```
