# EV-VPP 碳存证 HTML 页面介绍与使用指南

本文说明 EV-VPP 碳足迹区块链存证 HTML 页面的用途、启动方式、页面区域和常见操作。该页面用于演示“充电数据输入 -> 碳排核算 -> 区块链存证 -> 链式完整性校验 -> 可视化报告”的闭环。

## 1. 页面概览

碳存证 HTML 页面有两种形态：

- 实时输入页：通过本地服务访问，地址默认为 `http://127.0.0.1:8000`。适合演示新增充电数据、实时刷新图表、运行篡改检测。
- 静态报告页：生成到 `outputs/reports/carbon_attestation_report.html`。适合归档、交付和离线查看已有存证结果。

两类页面使用同一套展示结构，页面按“顶部 KPI -> 可视化总览 -> 账本操作与状态 -> 存证明细”的顺序排列。实时输入页额外包含“充电数据录入”表单和操作按钮。

## 2. 启动方式

先初始化样例数据、账本和报告：

```bash
python run.py carbon init-demo
```

启动实时 Web 输入页：

```bash
python run.py carbon serve --port 8000
```

在浏览器访问：

```text
http://127.0.0.1:8000
```

重新生成静态 HTML 报告：

```bash
python run.py carbon report
```

打开静态报告文件：

```text
outputs/reports/carbon_attestation_report.html
```

如果 `8000` 端口已被占用，可以换一个端口：

```bash
python run.py carbon serve --port 8010
```

然后访问：

```text
http://127.0.0.1:8010
```

## 3. 页面区域说明

### 顶部 KPI

顶部 KPI 展示当前碳存证账本的核心汇总指标：

- 存证记录：已写入账本的 `CARBON_FOOTPRINT` 记录数量。
- 充电量 kWh：所有存证记录的充电量总和。
- 位置排放 kg：按充电量和实际时段/区域碳强度核算的排放总量。
- 减排 kg：相对官方区域基准或调度反事实基准的有效减排量。
- 碳效积分：有效减排量叠加减排率奖励和数据质量折扣后的项目内部积分。

KPI 下方紧接可视化总览。桌面端首屏可以直接看到会话趋势主图；移动端图表改为单列排列。

### 充电数据录入

实时输入页左侧提供新增存证表单，字段含义如下：

- 车辆 ID：原始车辆标识。系统写入账本前会转换为 `vehicle_hash`，不会直接暴露明文车辆 ID。
- 站点 ID：充电站或聚合节点标识，例如 `ST-1`。
- 充电量 kWh：本次充电会话的电量。
- 绿电比例 0-1：本次充电中绿电占比，例如 `0.72` 表示 72%。
- 电网碳强度 g/kWh：当前电网排放强度。
- Session ID：可选字段；为空时由系统自动生成。

“核算与凭证”高级字段包括：

- 核算区域：用于选择官方年度区域基准，默认全国 `530.6 gCO2/kWh`。
- 电量数据来源和碳因子来源：共同决定数据质量折扣。
- 已核销绿证比例、绿证编号、核销和时段匹配状态：用于市场口径排放。
- 剩余电力因子：无绿证部分使用的排放因子。
- 调度事件编号和反事实碳强度：两者同时存在时，使用原计划时段作为减排基准。

碳效积分仅用于项目内部调度激励和审计，不是可交易碳资产。完整公式见：[碳效积分 v2 核算规则](carbon_credit_policy_v2.md)。

表单按钮：

- 提交存证：将当前表单数据核算后写入链式账本，并刷新页面指标、图表和明细表。
- 随机生成并存证：从持久化的场景高斯 Copula 模型中按场景概率抽取一条新会话，自动完成碳核算、写链和页面刷新。单条生成直接按模型概率选择场景，不会因批量配额而总是落入占比最高的场景。
- 重置样例：从持久化的场景高斯 Copula 模型重新生成 36 条合成充电会话，重置当前演示账本。
- 篡改检测：生成一份被篡改的隔离副本，自动回放载荷修改、哈希重算、异常定位和告警隔离全过程。

### 账本状态

账本状态区显示链式完整性结果：

- 链验证：当前账本是否通过哈希链校验。
- 篡改检测：运行篡改检测后的验证结果。
- 首条存证 hash：第一条碳足迹存证记录的区块 hash。
- 最新区块 hash：当前账本最后一个区块 hash。

正常情况下，“链验证”显示 `ledger chain is valid`。运行“篡改检测”后，如果篡改副本被识别，页面会显示 `block hash mismatch`。

### 篡改监测全过程

“篡改监测全过程”面板按约 650 ms/阶段自动回放以下五个步骤：

1. 创建副本：将正式账本复制为隔离检测文件，正式账本保持只读。
2. 修改载荷：选取第一个碳存证区块，将其 `carbon_kg` 增加 `1.0`，并展示修改前后值。
3. 重算哈希：使用区块索引、时间戳、交易类型、规范化载荷和前序 hash 重新计算 SHA-256。
4. 定位异常：对比区块中保存的 hash 与重算 hash，定位 `block hash mismatch` 所在区块。
5. 告警隔离：并列验证正式账本和篡改副本，确认前者完整有效、后者已识别并隔离。

面板会显示目标 Session、区块索引、前序 hash、存储 hash 和重算 hash。最近区块连接图同时聚焦异常区块。静态报告不执行写操作；如果生成报告时已经产生篡改轨迹，则以完成态展示相同证据。

### 可视化图表

页面包含六类可视化内容：

- 会话趋势总览：按存证顺序展示充电量、位置排放、减排和碳效积分变化。用于观察单次会话之间的排放差异和积分贡献。
- 碳效构成：以环形图对比实际碳排和已减排量，中心显示相对基准排放的减排率。
- 站点汇总：按 `station_id` 汇总充电量、位置排放和碳效积分。用于比较不同站点的负荷和碳贡献。
- 站点绿色效率：柱形表示按充电量加权的平均绿电比例，折线表示站点实际碳强度，用于比较不同站点的绿色用能效率。
- 绿电比例与碳强度：以散点/气泡图展示绿电比例和电网碳强度的关系，气泡大小反映充电量。用于观察高绿电比例是否对应更低排放表现。
- 最近区块连接：默认展示最近 5 个碳存证区块的索引、前序 hash 和当前 hash。运行篡改检测后，如果异常区块不在最近记录中，页面会同时展示异常区块和最近 4 个区块。

图表依赖本地 Chart.js 文件，不依赖外部 CDN。

### 存证明细表

明细表展示每条碳足迹存证记录，包括：

- Session
- 站点
- 车辆 hash
- 充电量
- 电网碳强度 CI
- 绿电比例
- 位置排放
- 市场排放
- 减排
- 数据质量
- 碳效积分
- 积分策略版本
- 区块 hash

表格支持按关键字搜索，也支持按站点筛选。可搜索内容包括 session、站点、车辆 hash 和区块 hash。

## 4. 推荐使用流程

### 演示实时输入页

1. 首次使用或 episode 数据更新后，训练并保存会话生成模型：

```bash
python run.py carbon train-generator
```

模型训练读取 `data/episode/episode_all.csv`，但生成阶段只加载 `outputs/models/charging_session_generator.json`。模型文件只包含场景概率、分位数曲线、相关矩阵和训练统计量，不包含或抽取原始 episode 行。

2. 初始化 36 条合成样例数据：

```bash
python run.py carbon init-demo
```

3. 启动页面服务：

```bash
python run.py carbon serve --port 8000
```

4. 打开浏览器访问：

```text
http://127.0.0.1:8000
```

5. 查看顶部 KPI、六类可视化内容和账本状态。

6. 点击“随机生成并存证”，观察系统新增一条模型生成会话，并高亮最新区块和明细记录；也可以修改录入表单后手工提交。

7. 点击“篡改检测”，观察五阶段自动回放、字段前后值和哈希证据，确认正式账本仍显示有效。

### 生成交付报告

1. 确认账本数据已准备好。

2. 重新生成报告：

```bash
python run.py carbon report
```

3. 打开：

```text
outputs/reports/carbon_attestation_report.html
```

4. 将 `outputs/reports/carbon_attestation_report.html` 与 `outputs/reports/assets/chart.umd.min.js` 一起保留，确保静态报告图表可以离线显示。

## 5. 输出文件说明

碳足迹存证相关输出如下：

```text
outputs/ledgers/carbon_attestation_ledger.jsonl
outputs/ledgers/tampered_carbon_attestation_ledger.jsonl
outputs/models/charging_session_generator.json
outputs/reports/sample_charging_data.json
outputs/reports/carbon_attestation_summary.json
outputs/reports/carbon_attestation_report.html
outputs/reports/assets/chart.umd.min.js
```

文件含义：

- `carbon_attestation_ledger.jsonl`：正式碳足迹存证账本，每行一个区块记录。
- `tampered_carbon_attestation_ledger.jsonl`：篡改检测演示生成的副本。
- `charging_session_generator.json`：由 episode 训练得到的场景高斯 Copula 参数，用于生成全新合成会话，不包含原始训练行。
- `sample_charging_data.json`：样例充电会话的原始数据。
- `carbon_attestation_summary.json`：报告汇总指标和链验证结果。
- `carbon_attestation_report.html`：静态 HTML 可视化报告。
- `assets/chart.umd.min.js`：静态报告使用的本地图表库文件。

## 6. 常见问题

### 端口被占用怎么办？

如果启动服务时报 `Address already in use`，说明端口已被占用。换一个端口即可：

```bash
python run.py carbon serve --port 8010
```

访问：

```text
http://127.0.0.1:8010
```

### 页面没有记录或图表为空怎么办？

先初始化样例数据：

```bash
python run.py carbon init-demo
```

然后刷新实时页面，或重新生成静态报告：

```bash
python run.py carbon report
```

### 静态报告图表不显示怎么办？

确认以下文件同时存在：

```text
outputs/reports/carbon_attestation_report.html
outputs/reports/assets/chart.umd.min.js
```

静态报告引用的是相对路径 `assets/chart.umd.min.js`。如果移动报告文件，需要同时移动 `assets/` 目录。

### “篡改检测”会修改正式账本吗？

不会。篡改检测会创建 `outputs/ledgers/tampered_carbon_attestation_ledger.jsonl` 隔离副本，只修改并验证该副本。检测前后都会重新验证正式账本 `outputs/ledgers/carbon_attestation_ledger.jsonl`，页面最终并列展示两份账本的结论。

### “随机生成并存证”的数据来自哪里？

数据来自 `outputs/models/charging_session_generator.json`。服务端使用随机种子按模型中的场景概率、相关矩阵、分位数边际和日期分布生成单条会话，再执行与手工录入相同的碳核算和写链流程。前端没有使用硬编码随机范围。模型不存在或无效时，页面会显示错误，不会写入不完整记录。

### 为什么车辆 ID 在表格中显示为 hash？

页面展示的是 `vehicle_hash`，不是明文车辆 ID。这样可以在保留可追溯性的同时减少敏感标识暴露。

### 实时输入页和静态报告有什么区别？

实时输入页可以手工提交或随机生成新存证、重置样例、运行篡改检测，并通过 API 实时刷新数据。静态报告是一次生成的 HTML 文件，适合交付和归档，不能提交新数据或重新运行检测，但可以展示报告生成时保存的完整篡改证据。
