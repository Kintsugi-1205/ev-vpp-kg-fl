# data/ — datasets

> **本目录组织**（cleanup 2026-08-03）

## Tracked in git（项目标准 / 无 downloader）

| 文件 | 用途 | 大小 |
|---|---|---|
| `EV_Dataset_{Office,Residential,Commercial,Highway}.csv` | 4 场景 LCA 核算输入（`carbon_trust/engine/batch_engine.py` 默认数据集） | ~139 MB |
| `sustaingym/evcharging/caltech/Summer_2021.csv.gz` | 真实 EV 充电桩会话（Caltech，2021 夏） | 24 KB |

## Regeneratable（已 gitignore，由 downloader 自动重建）

| 子目录 | Downloader | 用途 |
|---|---|---|
| `gridcharge/` | `data/gridcharge/GridCharge/data/scraper.py` | 苏格兰 GridCharge 真实会话 + 历史碳强度 |
| `uk_aligned/` | `infrastructure/data_sources/uk_dataset_builder.py` | NASA POWER + NESO 发电构成 + UK 碳强度 |

### 重建命令

```bash
# UK 数据集（NASA POWER + NESO 发电构成）
.venv/bin/python -m infrastructure.data_sources.uk_dataset_builder

# GridCharge 数据集（爬虫，需联网 + BeautifulSoup）
.venv/bin/python data/gridcharge/GridCharge/data/scraper.py
```

### 加载器（运行时读取）

```python
from infrastructure.data_sources import gridcharge_load, sustaingym_load, uk_data_loader
```

## Notes

- `data/output/` 全部 gitignored（生成产物）
- `data/nasa_carbon_*.csv` 已 gitignored（运行时缓存）
- `data/EV_Dataset_*.csv` 是项目唯一的「数据种子」in git，无 downloader —— 如需更换请手动覆盖
