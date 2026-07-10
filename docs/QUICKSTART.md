# EV-VPP Quickstart

本文集中记录 EV-VPP 项目的各模块启动命令、一键启动命令、常见参数和输出路径。所有命令都从项目根目录运行，不需要先把项目安装成 Python 包。

## 1. 环境依赖

如果当前环境已经安装 `numpy`、`pandas`、`scikit-learn`、`torch`、`pytest`，可以跳过本节。

```bash
python -m pip install numpy pandas scikit-learn torch pytest
```

## 2. 数据准备

将原始数据放入：

```text
data/raw/
```

文件命名格式：

```text
EV_Dataset_<Scenario>_Dxx.csv
```

示例：

```text
EV_Dataset_Commercial_D01.csv
EV_Dataset_Highway_D01.csv
EV_Dataset_Office_D01.csv
EV_Dataset_Residential_D01.csv
```

## 3. 查看命令

```bash
python run.py --help
python run.py carbon --help
```

## 4. 数据构建

一键构建 episode 样本和知识图谱：

```bash
python run.py build-data
```

输出：

```text
data/episode/episode_all.csv
data/episode/episode_<scenario>.csv
outputs/models/charging_session_generator.json
data/kg/nodes.csv
data/kg/edges.csv
data/kg/triples.csv
data/kg/episode_node_attributes.csv
data/kg/kg_schema.json
data/kg/kg_summary.json
```

## 5. 单模块训练

表格基线：

```bash
python run.py train-tabular
```

集中式 KG：

```bash
python run.py train-centralized
```

联邦 KG：

```bash
python run.py train-federated --aggregation positive --use-pos-weight
```

联邦训练常见参数：

```bash
python run.py train-federated \
  --rounds 20 \
  --local-epochs 3 \
  --aggregation positive \
  --positive-lambda 5.0 \
  --use-pos-weight
```

可选聚合策略：

```text
--aggregation sample     # 传统按样本量 FedAvg
--aggregation uniform    # 客户端均权
--aggregation positive   # 样本量 + 正样本贡献加权
```

少数类训练参数：

```text
--use-pos-weight
--no-use-pos-weight
--focal-gamma <float>
```

## 6. 训练全流程

依次运行表格基线、集中式 KG 和联邦 KG：

```bash
python run.py train-models
```

输出：

```text
outputs/models/tabular_baseline_model.pt
outputs/models/tabular_baseline_metrics.json
outputs/models/centralized_kg_model.pt
outputs/models/centralized_kg_metrics.json
outputs/models/federated_kg_model.pt
outputs/models/federated_metrics.json
data/scores/vpp_scores.json
data/scores/client_metrics.json
```

## 7. 治理闭环

运行数据授权、训练任务、贡献评分、收益结算、碳核算和存证流程：

```bash
python run.py governance
```

输出：

```text
outputs/ledgers/governance_ledger.jsonl
outputs/reports/settlement_results.json
```

## 8. 一键启动

一键运行数据构建和治理闭环：

```bash
python run.py demo
```

注意：`demo` 会先执行 `build-data`，因此需要提前准备 `data/raw/` 原始数据。

## 9. 碳足迹存证 Demo

样例会话由持久化的场景高斯 Copula 模型合成，模型只保存分布参数，不保存或抽取训练数据行。`build-data` 会自动训练该模型；已有 episode 数据时也可以单独重新训练：

```bash
python run.py carbon train-generator
```

初始化 36 条合成充电会话、碳足迹存证账本和 HTML 报告：

```bash
python run.py carbon init-demo
```

新增一条命令行输入的充电碳足迹存证：

```bash
python run.py carbon add --vehicle EV001 --station ST-1 --charge-kwh 18.5 --green-ratio 0.72 --grid-ci 315
```

使用官方区域因子、可信计量或已核销绿证时，可增加 `--region`、`--metering-source`、`--factor-source`、`--certified-green-ratio`、`--green-certificate-id`、`--green-certificate-retired` 和 `--green-certificate-time-matched`。碳效积分公式见：[碳效积分 v2 核算规则](carbon_credit_policy_v2.md)。

查看账本记录：

```bash
python run.py carbon list
```

验证账本：

```bash
python run.py carbon verify
```

运行篡改检测演示：

```bash
python run.py carbon tamper-demo
```

重新生成 HTML 报告：

```bash
python run.py carbon report
```

启动本地 Web 输入页：

```bash
python run.py carbon serve --port 8000
```

访问：

```text
http://127.0.0.1:8000
```

碳足迹存证输出：

```text
outputs/ledgers/carbon_attestation_ledger.jsonl
outputs/ledgers/tampered_carbon_attestation_ledger.jsonl
outputs/models/charging_session_generator.json
outputs/reports/sample_charging_data.json
outputs/reports/carbon_attestation_summary.json
outputs/reports/carbon_attestation_report.html
```

HTML 页面介绍和使用说明见：[碳存证 HTML 页面介绍与使用指南](carbon_attestation_html_guide.md)。

## 10. 测试

运行全部测试：

```bash
python run.py test
```

等价于：

```bash
PYTHONDONTWRITEBYTECODE=1 python -m pytest -q
```

## 11. 常见输出路径

```text
data/episode/              # episode 样本
data/kg/                   # 知识图谱数据
data/scores/               # VPP 质量分和客户端指标
outputs/models/            # 模型权重和训练指标
outputs/ledgers/           # 链式账本
outputs/reports/           # 治理和结算报告
outputs/figures/           # 图表输出预留目录
```

## 12. 推荐顺序

首次完整运行建议：

```bash
python run.py build-data
python run.py train-federated --aggregation positive --use-pos-weight
python run.py governance
python run.py carbon init-demo
python run.py test
```
