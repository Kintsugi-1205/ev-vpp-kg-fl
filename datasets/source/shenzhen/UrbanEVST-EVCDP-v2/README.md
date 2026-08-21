# UrbanEVST-EVCDP-v2 数据集说明

> **重要交付要求：数据集必须恢复为原始 CSV 文件。** 当前仓库中的
> `.part-*.csv` 仅是为适配 GitHub 文件大小限制而采用的存储布局，不是最终
> 数据集形态。对外发布、交付、归档或交给依赖原始文件名的程序前，必须按
> `shards.manifest.json` 中的 `parts` 顺序进行二进制拼接，恢复
> `volume.csv`、`duration.csv`、`s_price.csv`、`e_price.csv` 和
> `occupancy.csv`，并使用清单中的 `original_sha256` 完成校验。

恢复完成后，应确认原始 CSV 文件存在且校验通过；不得把只包含分片文件的状态标记为完整数据集交付状态。

## 数据集用途

本目录保存 UrbanEVST-EVCDP-v2 站点级时序数据，用于 EV-VPP 项目的外部评估、站点负荷预测和时空图模型验证。当前数据包含 8,760 个时间步和 1,682 个站点；实际读取时由 `vpp_kg.data.stgnn.load_st_data` 完成矩阵对齐和特征组装。

## 文件说明

| 文件 | 内容 | 当前加载行为 |
| --- | --- | --- |
| `occupancy.part-*.csv` | 站点占用率/负荷观测矩阵分片 | 自动按顺序拼接为 `occupancy.csv`，作为目标变量和基础特征 |
| `e_price.part-*.csv` | 电价矩阵分片 | 自动按顺序拼接为 `e_price.csv`，作为主价格特征 |
| `volume.part-*.csv` | 充电量矩阵分片 | 自动按顺序拼接为 `volume.csv` |
| `duration.part-*.csv` | 充电时长矩阵分片 | 自动按顺序拼接为 `duration.csv` |
| `s_price.part-*.csv` | 原始站点价格序列分片 | 保留作补充数据，当前主加载器不优先读取 |
| `inf.csv` | 站点静态属性 | 用于静态站点特征 |
| `weather_airport.csv` | 机场气象数据 | 原始数据保留 |
| `weather_central.csv` | 中心区域气象数据 | 原始数据保留 |
| `shards.manifest.json` | 分片大小、顺序和 SHA-256 清单 | 用于完整性校验 |

## 分片规则

原始 `occupancy.csv`、`e_price.csv`、`volume.csv`、`duration.csv` 和 `s_price.csv` 超过 25MB，已按完整 CSV 行切分为 `.part-001.csv`、`.part-002.csv` 等文件：

- 每组分片按编号顺序排列，单个分片不超过 25,000,000 字节（25MB）；
- `part-001` 保留原始表头，后续分片只包含数据行；
- 分片未改变数据行、字段顺序或字节内容；
- 将同组分片按清单顺序直接拼接，可恢复原始 CSV 字节流；
- 原始文件的大小和 SHA-256 记录在 `shards.manifest.json` 中。

不要单独把 `part-002` 或后续分片当作带表头的 CSV 读取。项目加载器会自动发现并拼接分片：

```python
from vpp_kg.config import RuntimeConfig
from vpp_kg.data.stgnn import load_st_data

data = load_st_data(RuntimeConfig.default(), "UrbanEVST-EVCDP-v2")
```

如需手工恢复某个原始文件，应按照 `shards.manifest.json` 中的 `parts` 顺序进行二进制拼接，并使用其中的 `original_sha256` 校验结果。

## 数据边界

- `datasets/` 是运行时只读数据边界，程序不得在此写入派生结果；
- 训练、评估和缓存产物应写入 `artifacts/kgv4/`；
- 本目录数据仅表示外部评估数据，不应与 `ST-EVCDP` 网格级数据混用或直接比较而不注明数据集来源；
- 缺失值、时间对齐和站点 ID 对齐由加载器处理，模型输入前仍应检查数据质量和时间泄漏风险。
