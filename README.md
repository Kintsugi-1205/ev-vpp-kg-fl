# EV-VPP 联邦治理、KG v2 与碳效调度

EV-VPP 将四类充电场景的 56 个原始日文件转化为 Episode 和五分钟层级时空图，训练 KG v2 多模态、灵活性、负荷预测、推荐和联邦模型，并把通过质量门禁的模型分数接入治理、碳核算和调度规则。

```text
data/raw -> KG v2 构建 -> 模型训练 -> 验证集质量门禁 -> 治理与调度
```

## 文档

- [Quickstart](docs/QUICKSTART.md)
- [整体技术文档](docs/EV-VPP整体技术文档.md)
- [总体任务目标](docs/总体任务目标.md)

## 主要目录

```text
configs/                 # 场景、训练和版本化碳因子配置
data/raw/                # 56 个 EV_Dataset_<Scenario>_Dxx.csv
data/episode/            # Episode 数据
data/kg/                 # KG v2、时空图、Embedding 和批准分数
src/ev_vpp/kg/           # KG v2 数据、模型、训练、规则和校验
src/ev_vpp/governance/   # 合约、贡献评分、结算和存证
src/ev_vpp/carbon/       # 双轨碳核算与碳效积分
src/ev_vpp/dispatch/     # 规则前置层与 Priority_Mask 下发
outputs/kg/              # KG v2 checkpoint、manifest 和指标
```

## 快速运行

```bash
python run.py kg-build
python run.py kg-train-all
python run.py kg-validate
python run.py governance
python run.py test
```

联邦模型只有在验证集同时满足 `dispatchable_recall >= 0.80`、`false_dispatch_rate <= 0.25` 和 `margin_r2 >= 0` 时才生成批准分数；否则治理命令失败关闭。

碳足迹存证演示：

```bash
python run.py carbon train-generator
python run.py carbon init-demo
python run.py carbon serve --port 8000
```
