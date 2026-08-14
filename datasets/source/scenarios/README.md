# EV 充电场景数据说明

本目录保存 Commercial、Highway、Office 和 Residential 四类 EV 充电场景 CSV，用于 Episode 构造、灵活性评估和联邦治理仿真。

## 分片规则

超过 25,000,000 字节的场景 CSV 已按完整 CSV 行切分为 `.part-001.csv`、`.part-002.csv` 等文件：

- 每组分片按编号顺序排列，单个文件不超过 25MB；
- 首片保留原始表头，后续分片只包含数据行；
- 按 `shards.manifest.json` 中的 `parts` 顺序进行二进制拼接，可以恢复原始 CSV；
- 原始文件大小、SHA-256 和每个分片的 SHA-256 均记录在 `shards.manifest.json`；
- 当前运行时使用场景数据前，应先按清单重组，或由上层数据准备流程按分片顺序读取。

分片只改变物理文件布局，不改变 CSV 行、列顺序或数据字节。不要把 `part-002` 及后续分片单独当作带表头的 CSV 读取。
