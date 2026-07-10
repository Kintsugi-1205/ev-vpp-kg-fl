# EV-VPP 联邦治理、知识图谱与碳效调度

EV-VPP 将多聚合商数据贡献、episode 级灵活性预测、联邦知识图谱训练、区块链存证、碳核算和调度优先权结算串成一个可复现的工程闭环。

```text
数据贡献与授权 -> Episode 样本 -> 知识图谱与联邦训练 -> 贡献评分与区块链存证 -> 碳效调度约束输出
```

## 文档入口

- [整体技术文档](docs/EV-VPP整体技术文档.md)
- [Quickstart 启动命令](docs/QUICKSTART.md)

## 项目结构

```text
configs/                 # 场景和训练配置
data/
  raw/                   # EV_Dataset_<Scenario>_Dxx.csv
  episode/               # episode 级样本
  kg/                    # 知识图谱节点、边、三元组和 schema
  scores/                # VPP 质量分和客户端指标
src/ev_vpp/
  data_pipeline/         # raw -> episode -> KG
  learning/              # 表格基线、集中式 KG、联邦 KG
  governance/            # 合约、贡献评分、结算、链式账本、存证
  carbon/                # 双轨碳核算与内部碳效积分
  dispatch/              # Priority_Mask 与碳敏感规则调度
  pipelines/             # 端到端入口
outputs/
  ledgers/               # 链式账本
  models/                # 模型权重和训练指标
  reports/               # 治理和结算报告
  figures/
docs/                    # 长期维护文档
tests/                   # 自动化测试
read_md/                 # 保留的原始任务依据
```

## 快速启动

```bash
python run.py build-data
python run.py train-federated --aggregation positive --use-pos-weight
python run.py governance
```

碳足迹存证演示：

```bash
python run.py carbon init-demo
python run.py carbon serve --port 8000
```

更多模块命令和一键启动方式见 [docs/QUICKSTART.md](docs/QUICKSTART.md)。
