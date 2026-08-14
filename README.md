# EV-VPP 

当前主运行链使用根目录包 `vpp_kg`，提供 Relation/Scenario/Party Adapter、纵向 ADP-VFL、差分隐私、安全聚合、规则调度和业务闭环。

运行时只读取根目录 `datasets/`，模型资产、配置、缓存、日志和报告写入 `artifacts/kgv4/`；旧代码保留在 `archive/` 中供审计。

## 运行

```powershell
python -m vpp_kg prepare
python -m vpp_kg build-graph
python -m vpp_kg train --mode centralized
python -m vpp_kg train --mode vfl-sim
python -m vpp_kg evaluate
python -m vpp_kg dispatch
python -m vpp_kg audit
python -m vpp_kg dashboard
```

## 目录

```text
vpp_kg/                         当前融合模型、训练、VFL和业务闭环
artifacts/kgv4/                 模型资产、运行记录和冻结基准
datasets/                       唯一允许的目录外数据输入（源数据单文件不超过 25MB）
documentation/                  架构、论文和运行说明
archive/                        旧版本代码与审计材料
```

## 测试

```powershell
python -m pytest -q
```

当前 VFL 是协议完整的本地多方仿真，不代表真实机构网络和生产密钥系统已经部署；派生灵活性标签也必须视为研究标签。
总体任务目标详见 [`documentation/总体任务目标.md`](documentation/总体任务目标.md)；场景约束详见 [`datasets/数据集场景参数约束清单.md`](datasets/数据集场景参数约束清单.md)。

## KGv4 架构说明：车-网-碳知识图谱构建、动态演化与隐私协同预测框架

本项目围绕“基于多模态数据融合的车-网-碳知识图谱构建与动态演化”总体任务，尝试回答一个实际问题：

> 车辆、电网、负荷聚合平台和碳交易主体分别掌握不同数据，怎样在保护数据隐私的前提下，把这些信息对齐、关联、持续更新，并最终服务于负荷预测、虚拟电厂调度、碳核算和价值共享？

这里的知识图谱不只是一个静态数据库，而是连接多源数据、事件流、图神经网络、联邦学习和业务规则的统一数据底座。整体目标可以概括为：

```text
多源异构数据
    -> 时空对齐与多模态融合
    -> 车-网-碳知识图谱
    -> 事件触发与图谱动态演化
    -> KG Encoder + 时空图神经网络
    -> 负荷预测与灵活性评估
    -> 规则约束调度
    -> 碳核算、价值共享与联邦治理
```

### 1. 总体任务目标

#### 1.1 多模态数据对齐与融合

车-网-碳场景中的数据来源、含义和采样方式都不同。例如：


| 数据主体   | 典型数据                                 | 主要作用                   |
| ---------- | ---------------------------------------- | -------------------------- |
| 车辆和用户 | 电池 SOC、行驶轨迹、充电行为、到离站时间 | 描述用户侧需求和可调节能力 |
| 充电设施   | 充电桩状态、站点占用率、充电量、充电时长 | 描述站点负荷和设备状态     |
| 电网       | 负荷曲线、节点拓扑、实时电价、新能源出力 | 描述电网运行约束和调度环境 |
| 虚拟电厂   | 聚合状态、调度指令、功率边界             | 描述多站点协同能力         |
| 碳相关主体 | 碳因子、绿证交易、碳税政策、碳排放记录   | 描述碳核算和低碳激励       |
| 外部环境   | 天气、节假日、上下班高峰、电价政策变化   | 描述影响负荷的外部事件     |

这些数据不能直接拼接。需要先完成三种对齐：

- **时间对齐**：把秒级传感器、分钟级负荷和小时级政策数据映射到统一时间窗口；
- **空间对齐**：把车辆、充电桩、充电站、电网节点和区域建立明确的空间关系；
- **语义对齐**：统一字段、单位、实体类型、关系类型、数据来源和拥有方。

完成对齐后，数据才能进入同一张图，并被模型理解为“某个站点在某个时间受到某种关系和事件影响”。

#### 1.2 电网与用户行为驱动的动态演化

真实系统一直在变化：暴雨可能提高充电桩故障概率，极端高温可能改变负荷曲线，节假日会改变出行和充电行为，峰谷电价调整会改变用户的充电时间。

因此，知识图谱需要支持事件驱动的增量更新，而不是只保存一张固定快照：

```text
天气预警 / 电价变化 / 用户行为变化 / 新能源波动
                         │
                         ▼
                   标准化事件
                         │
                         ▼
           更新节点属性、关系和关系权重
                         │
                         ▼
                 增量学习或局部适配
                         │
                         ▼
                 更新负荷预测与调度结果
```

事件本身也应作为可追踪对象，至少包含事件 ID、发生时间、站点或区域、事件类型、数值变化、数据拥有方和来源摘要。这样可以回答：

- 什么时候发生了什么变化？
- 哪些站点和关系受到了影响？
- 图谱和模型为什么发生了更新？
- 更新后的预测是否改善了调度结果？

##### 增量学习例子

例如，站点 `S001` 原来在 18:00—22:00 执行 1.20 元/kWh 的峰时电价。2026-07-08 起峰时电价调整为 1.60 元/kWh，同时观察到用户平均到站时间从 18:10 推迟到 20:00，平均充电时长从 42 分钟增加到 55 分钟，晚高峰占用率上升约 18%。这类变化不需要等待下一轮全量训练，可以按下面的流程增量处理：

```python
import torch

from vpp_kg.contracts import CanonicalEvent
from vpp_kg.data import TemporalEventStore
from vpp_kg.training import train_one_epoch

# 1. 电网侧和用户侧分别上报标准化事件；append 返回版本哈希，便于审计和回放。
event_store = TemporalEventStore("artifacts/kgv4/runs/events.json")
event_hash = event_store.append([
    CanonicalEvent(
        event_id="price-S001-20260708",
        station_id="S001",
        event_time="2026-07-08T00:00:00+08:00",
        event_type="price_change",
        values={"peak_price_cny_per_kwh": 1.60, "previous_peak_price_cny_per_kwh": 1.20},
        owner="grid",
    ),
    CanonicalEvent(
        event_id="behavior-S001-20260708",
        station_id="S001",
        event_time="2026-07-08T22:00:00+08:00",
        event_type="user_behavior_shift",
        values={
            "mean_arrival_hour": 20.0,
            "previous_mean_arrival_hour": 18.17,
            "mean_charge_minutes": 55.0,
            "previous_mean_charge_minutes": 42.0,
            "evening_occupancy_delta": 0.18,
        },
        owner="charging",
    ),
])
event_version = event_store.version
recent_events = event_store.replay(until="2026-07-08T23:59:59+08:00")

# 2. 用 recent_events 更新受影响站点的图快照和最近时间窗口。
#    下面三个对象由现有数据管道准备：updated_graph、x_recent、target_recent。

# 3. 增量接口：冻结通用 KG/ST-GNN 主干，只训练站点/关系 Adapter 和预测头。
model.set_train_mode("adapter_only")
optimizer = torch.optim.AdamW(
    [p for p in model.parameters() if p.requires_grad], lr=2e-4
)
result = train_one_epoch(
    model,
    optimizer,
    x_recent,
    target_recent,
    updated_graph,
    station_edge_index,
    station_edge_weight,
)
```

本例已经接入现有增量接口：`TemporalEventStore.append/replay` 接收并回放电网、用户行为事件，`set_train_mode("adapter_only")` 将更新范围限制在局部 Adapter 和任务头，`train_one_epoch` 用新时间窗口完成一次轻量更新。更新后的模型即可重新输出 `S001` 的负荷预测、灵活性边界和调度输入；同时保留 `event_hash` 与 `event_version`，支持问题定位和结果复现。这样既保留通用模型能力，也能快速适配新的电价信号和用户响应分布。

#### 1.3 跨机构协同与联邦治理

负荷聚合平台、电网、VPP 和碳交易主体通常不会把全部原始数据交给同一个中心。系统需要形成“数据不动、模型协作、结果可验证”的治理模式：

```text
数据贡献 -> 隐私保护的联合训练 -> 模型结果反哺 -> 调度与收益共享
```

联邦治理不仅包括模型训练，还应包括数据使用范围、参与方身份、贡献记录、结果验证、调度优先权和收益分配。当前实现提供了安全聚合、签名审计、规则约束、碳核算和价值分享报告；区块链智能合约和真实跨机构节点治理可以在此基础上继续接入。

### 2. 知识图谱如何组织车-网-碳信息

#### 2.1 实体、关系和事件

知识图谱使用实体和关系描述系统中的“对象”和“对象之间的联系”。典型实体包括：

- `Region`：区域和行政地理范围；
- `GridNode`：电网节点和拓扑位置；
- `Station`：充电站；
- `Charger`：充电桩和设备；
- `Vehicle`、`Battery`：车辆、电池和 SOC 状态；
- `LoadProfile`：负荷曲线和功率状态；
- `CarbonFactor`、`Certificate`、`CarbonPolicy`：碳因子、绿证和碳政策；
- `WeatherEvent`、`PriceEvent`、`ChargingEvent`：影响系统的动态事件。

关系用于描述：

```text
区域 -> 包含 -> 电网节点
电网节点 -> 连接 -> 充电站
充电站 -> 拥有 -> 充电桩
车辆 -> 使用 -> 充电桩
事件 -> 影响 -> 站点 / 关系 / 负荷
负荷 -> 产生 -> 碳排放
充电平台 -> 参与 -> 虚拟电厂调度
```

把充电事件、天气事件和价格事件作为实体，而不是简单塞进某个属性中，是因为事件具有时间、生命周期、多实体关联和可持续新增等特点。这样既方便事件回放，也方便图神经网络学习事件影响如何沿着站点和电网关系传播。

#### 2.2 图快照与时空数据

当前数据处理流程将旧有图数据规范化为统一快照，包含：

- 节点 ID、节点类型和节点特征；
- 关系类型、起点、终点和边权重；
- 显式的站点 ID 对齐关系；
- 数据源摘要和图快照元数据。

时空数据则以连续时间窗口组织，常用特征包括 `occupancy`、`price`、`volume`、`duration`、`time_sin` 和 `time_cos`。窗口切分时保留训练、验证和测试之间的时间间隔，避免未来信息泄漏。

### 3. 从知识图谱到预测和业务闭环

模型部分由两类互补信息组成：

1. **知识图谱上下文**：通过关系感知的图编码器，学习区域、节点、站点、设备和事件之间的语义与拓扑关系；
2. **时空变化**：通过时空图神经网络，学习多个站点之间的空间影响以及负荷随时间变化的规律。

整体过程如下：

```text
知识图谱实体、关系和节点特征
              │
              ▼
       关系感知 KG Encoder
              │
              ▼
         站点 KG 上下文
              │
连续时间窗口 -> 空间消息传播 -> GRU 时间建模
                                      │
                    ┌─────────────────┼─────────────────┐
                    ▼                 ▼                 ▼
                 负荷预测          灵活性范围          不确定性
                    │
                    ▼
              规则投影与约束调度
                    │
          ┌─────────┼─────────┐
          ▼         ▼         ▼
        电网调度    碳核算    价值分享
```

预测模型并不直接决定最终执行功率。调度结果还需要经过功率容量、SOC 和其他业务规则检查，必要时对预测结果做约束投影或安全回退，从而形成“预测 - 约束 - 执行”的闭环。

### 4. 为什么引入 Adapter

#### 4.1 论文原始标题与问题

论文原始标题是：

> *Context-Aware Adapter Tuning for Few-Shot Relation Learning in Knowledge Graphs*

论文讨论的是知识图谱中的少样本新关系问题。训练阶段见过的关系和测试阶段的新关系可能不属于同一种分布，因此直接使用一个统一模型，可能无法很好地适应新关系。

这与车-网-碳任务中的情况很相似：

- 新增充电站的历史数据很少；
- 不同区域、季节和价格机制下的负荷规律不同；
- 新的天气事件或碳政策可能改变原有关系；
- 某些跨机构关系只有少量支持样本。

#### 4.2 Adapter 如何工作

Adapter 可以理解为主模型旁边的一个“小型调节器”。主模型负责学习跨站点、跨关系的通用规律，Adapter 只针对当前站点、关系、参与方或事件分布做局部调整。

它通常采用瓶颈结构：先把高维表示压缩到较小维度，再映射回原维度，并通过残差连接保留原始表示：

```text
输出 = 原始表示 + 小型瓶颈网络(原始表示)
```

这样做有三个好处：

- 不需要每遇到新场景就重新训练整个模型；
- 只更新少量参数，降低计算成本和少样本过拟合风险；
- 保留通用知识，同时允许新站点、新关系和新参与方拥有自己的局部特征。

论文还引入了 Entity Context：利用目标实体邻居的上下文信息，帮助 Adapter 判断当前关系，而不是只看少量孤立样本。

![RelAdapter 方法示意图](documentation/assets/reladapter-method-overview.png)

> 图 1：论文 Figure 2 的裁剪图，展示 `(a) Adapter` 的瓶颈网络、`(b) Entity Context` 的邻域上下文聚合，以及 `(c) Meta-Testing` 中支持样本到关系适配和查询预测的流程。来源：*Context-Aware Adapter Tuning for Few-Shot Relation Learning in Knowledge Graphs*，论文 PDF 第 5 页，印刷页码 17529。图片仅用于本项目内部技术说明。

#### 4.3 Adapter 在车-网-碳任务中的对应关系

```text
通用 KG 表示
      +
站点 / 关系 / 参与方局部信息
      ↓
Adapter 轻量调整
      ↓
新站点 / 新关系 / 新场景预测
```

![车-网-碳任务中的 Adapter 与 VFL 流程](documentation/assets/adapter-vfl-task-flow.png)

> 图 2：项目绘制的中文说明图。左侧表示 Adapter 如何把通用图表示适配到新站点、新关系和新场景；右侧表示不同主体的特征如何在本地编码并经过隐私处理后进行联合预测。可编辑源文件为 `documentation/assets/adapter-vfl-task-flow.svg`。

当前模型中，Adapter 主要出现在以下位置：


| Adapter          | 作用                                      |
| ---------------- | ----------------------------------------- |
| KG 层 Adapter    | 在关系感知图传播后调整 KG 表示            |
| Station Adapter  | 调整不同站点经过空间传播后的状态          |
| Relation Adapter | 根据少量头实体-尾实体支持样本构造关系原型 |
| Party Adapter    | 把不同参与方的特征映射到共同隐空间        |

这使得系统可以在 `full`、`adapter_only`、`relation_adapter_only` 和 `no_adapter` 等模式之间切换，用于迁移和消融分析。

### 5. 为什么引入 VFL

#### 5.1 论文原始标题与问题

论文原始标题是：

> *ADP-VFL: An Adaptive Differential Privacy Scheme for VPP based on Federated Learning*

论文关注虚拟电厂和电动汽车场景中的数据隐私风险。即使不上传原始数据，模型参数或梯度也可能暴露用户的充电习惯、用电需求和行为模式，还需要考虑参与方串通、推断攻击、虚假上传和通信开销。

#### 5.2 VFL 如何适配多主体特征

VFL，即 Vertical Federated Learning，适合“同一批样本、不同特征列”的情况。对车-网-碳任务而言，同一个站点和时间窗口可以由不同主体分别提供信息：

充电平台：occupancy、volume、duration
电网主体：price、拓扑、运行约束

VPP 主体：调度状态、时间特征
碳主体：碳因子、碳核算特征

```

VFL 的核心流程是：

```text
各方本地特征
      ↓
PartyAdapter 本地编码
      ↓
差分隐私 + 成对掩码 + 签名消息
      ↓
安全聚合
      ↓
共同表示与联合预测
```

### 5.3 ADP-VFL 论文中的协作机制

![ADP-VFL 系统模型](documentation/assets/adp-vfl-system-model.png)

> 图 3：论文 Figure 1 的裁剪图，展示 VPP 聚合方、功能部门/安全区域和 EV 用户之间的系统模型。不同用户组在本地形成链式连接，再与聚合方协作。来源：*ADP-VFL: An Adaptive Differential Privacy Scheme for VPP based on Federated Learning*，论文 PDF 第 2 页，印刷页码 5185。图片仅用于本项目内部技术说明。

![ADP-VFL 分组与链式并行传输](documentation/assets/adp-vfl-chained-transmission.png)

> 图 4：论文 Figure 2 的裁剪图，展示用户分组、链式传输和两端并行聚合。通过分组和偏移噪声，聚合方可以获得群组级结果，同时减少直接观察单个用户数据的机会。来源：同一论文，论文 PDF 第 3 页，印刷页码 5186。图片仅用于本项目内部技术说明。

论文中的主要思想与当前任务的对应关系如下：


| 论文思想       | 解决的问题                   | 当前实现中的对应机制                   |
| -------------- | ---------------------------- | -------------------------------------- |
| 自适应差分隐私 | 防止从更新信息推断用户数据   | `DPAccountant`、范数裁剪、隐私预算记录 |
| 偏移和掩码     | 降低单个参与方信息暴露       | `SecureAggregator` 的成对掩码          |
| 签名与防重放   | 防止伪造或重复提交消息       | Ed25519 签名和 nonce 检查              |
| 分组与阈值     | 降低单点暴露和参与方串通风险 | quorum 阈值和参与方清单                |
| 聚合验证       | 发现异常或虚假上传           | 审计记录和一致性检查接口               |

### 5.4 当前实现边界

当前 VFL 是本地多方协议仿真，不是已经部署在多个机构网络中的生产级系统。为了让训练能够在同一进程内完成反向传播，仿真器会保留各方张量；同时，协调器侧的表示会经过差分隐私、掩码、签名和阈值聚合流程进行协议审计。

因此，当前实现可以验证：

- 特征如何按参与方切分；
- PartyAdapter 如何在本地完成特征编码；
- 原始特征不作为协调器输出；
- 隐私预算、签名、nonce、掩码和 quorum 是否生效。

但真实跨机构网络、密钥托管、节点认证、掉线恢复、恶意服务器防护和完整链式通信仍属于后续部署工作。论文中的链式传输和零和偏移噪声也不应被理解为当前代码已经完整实现了原论文的所有通信细节。

## 6. 与集中式模型和 FedAvg 的区别

这里需要区分两种联邦学习方式：

- **FedAvg 通常指横向联邦学习**：各参与方拥有不同样本，但特征列基本相同，服务器对各方模型更新做平均；
- **VFL 指垂直联邦学习**：各参与方拥有同一批样本的不同特征列，重点是对齐和融合各方特征表示。


| 对比项      | 集中式模型                     | FedAvg                                     | 本文 VFL 协作方案                                      |
| ----------- | ------------------------------ | ------------------------------------------ | ------------------------------------------------------ |
| 数据组织    | 样本和特征全部集中             | 各方拥有不同样本，特征模式通常相同         | 各方拥有同一站点/时间窗口的不同特征列                  |
| 原始数据    | 需要上传到中心，暴露面最大     | 原始数据留在本地，但更新或梯度可能泄露信息 | 原始特征留在各方，只交换经过编码和隐私处理的信息       |
| 特征利用    | 最直接，可以使用完整特征       | 不能直接拼接不同方的特征列                 | 可以融合充电、电网、VPP 和碳特征                       |
| 个性化能力  | 通常需要重新训练或微调整个模型 | 通常共享一个全局模型                       | 可以通过 Party、Station 和 Relation Adapter 做局部适配 |
| 非 IID 影响 | 中心统一处理，通常较稳定       | 不同方数据分布差异会影响模型平均           | 通过样本对齐和特征级融合保留互补信息                   |
| 隐私和治理  | 中心形成完整数据集中点         | 仍需防范梯度泄露和参与方串通               | 结合差分隐私、掩码、签名、阈值和审计                   |
| 代价        | 实现最简单                     | 协议成熟、部署相对简单                     | 需要样本对齐、隐私协议、密钥和审计                     |

### 6.1 相比集中式模型的优势

1. **减少原始数据集中暴露**：充电行为、电价、VPP 状态和碳信息可以由不同主体保管。
2. **符合数据权属边界**：参与方只共享联合建模所需的信息，不必先交出完整明细数据。
3. **保留跨领域互补信息**：模型仍能同时利用车辆、充电设施、电网、VPP 和碳相关特征。
4. **支持跨机构协作**：不同主体可以在不建立一个完整数据中心的情况下共同训练模型。

集中式模型仍然具有实现简单、调试方便和数据处理直接等优点。在数据可以合法、安全地集中时，集中式模型甚至可能取得更好的直接效果。VFL 的价值主要在于“数据不能集中，但又必须联合建模”的任务环境。

### 6.2 相比 FedAvg 的优势

1. **更适合车-网-碳的数据切分方式**：这里的关键不是不同机构拥有不同用户，而是同一站点和时间窗口的不同信息由不同主体掌握。
2. **避免简单平均模型参数**：VFL 直接在样本对齐后融合特征表示，不需要把不同参与方的模型更新强行平均。
3. **保留各主体局部差异**：PartyAdapter 学习各方自己的表示，主模型和 KG 上下文学习跨站点共性。
4. **隐私防护更贴近特征协作**：从本地编码、差分隐私、成对掩码到签名审计，多个环节共同保护信息流。

FedAvg 在各参与方拥有独立用户样本且特征模式一致时仍然非常合适。如果各方无法可靠对齐同一批站点和时间窗口，VFL 反而会变得困难。因此，VFL 不是用来取代所有 FedAvg，而是更适合当前垂直特征协作问题的一种方案。

## 7. 从模型结果到业务价值

最终结果不应只看一个预测误差，还要关注：

- 负荷预测是否准确；
- 灵活性范围是否合理；
- 不确定性是否能够提示风险；
- 事件更新是否能够被追踪和回放；
- 调度结果是否满足容量和 SOC 等约束；
- 碳排放和碳因子是否可核算；
- 多方贡献是否能够形成可验证的价值分享结果。

这对应总体任务中的“数据贡献 - 模型反哺 - 调度执行 - 价值共享”循环：

```text
多方数据贡献
      ↓
隐私保护的联合表示学习
      ↓
负荷预测与灵活性评估
      ↓
规则约束下的虚拟电厂调度
      ↓
碳核算与价值分享
      ↓
结果和贡献记录反哺下一轮协作
```

## 8. 当前实现与后续建设

当前代码已经覆盖以下基础能力：

- 规范化知识图谱快照和显式站点对齐；
- 关系感知 KG Encoder 与多站点时空预测；
- KG、Station、Relation 和 Party Adapter；
- 标准化事件存储和时间回放；
- 差分隐私账本、签名消息、成对掩码和安全聚合仿真；
- 规则约束、调度、碳核算和价值分享报告。

后续还需要在真实业务环境中继续验证和完善：

- 天气、价格政策和实时传感器事件的自动接入；
- 图谱关系权重和拓扑的增量更新；
- 独立机构进程之间的真实 VFL 通信；
- 密钥管理、节点认证、掉线恢复和恶意参与方检测；
- 基于智能合约的数据使用约束、贡献确认和收益分配。

## 9. KGv4 GNN + Transformer 与服务化联邦

KGv4 的新模型链路由脱敏 `GraphArtifact`、可替换 KG-GNN、站点 ST-GNN、因果 Temporal Transformer、Fusion 和统一任务头组成。图谱构建只输出版本化产物，模型只加载产物；联邦层只接收 `ModelSpec`、参数状态和 `FederatedUpdate`，不读取原始图谱或本地特征。

首期 KG-GNN 后端为 `rgcn`、`gat` 和 `graphsage`，内部 hidden size 可以不同，但通过 projection 输出固定 `canonical_dim`。切换后端必须创建新的 `model_version`，只能在联邦轮次之间切换，旧架构 checkpoint 不跨版本加载。

```powershell
python -m vpp_kg graph prepare --artifact-id demo-graph
python -m vpp_kg graph validate --artifact-id demo-graph
python -m vpp_kg model validate --backend rgcn
python -m vpp_kg model validate --backend gat
python -m vpp_kg model validate --backend graphsage
```

服务化联邦位于 `vpp_kg/federation`，核心轮次状态与 gRPC transport 分离。开发环境可以显式使用 `--insecure`；生产环境必须提供 Coordinator/Participant 证书、私钥和 CA，使用双向 mTLS。`grpcio` 和 `protobuf` 是可选依赖：

```powershell
pip install -e ".[service]"
python -m vpp_kg federated coordinator --cert coordinator.crt --key coordinator.key --client-ca ca.crt
python -m vpp_kg federated participant --party-id charging --cert charging.crt --key charging.key --server-ca ca.crt
```

更新在本地经过 DP 裁剪/加噪、签名和成对掩码后上传；Coordinator 在校验任务、轮次、模型版本、GraphArtifact 哈希、参数 schema、nonce 和 quorum 后才发布聚合模型。生产密钥应由 KMS/HSM 通过 `KeyProvider` 接口提供，仓库不保存私钥。

## 10. 参考论文

1. Ran Liu, Zhongzhou Liu, Xiaoli Li, Yuan Fang. *Context-Aware Adapter Tuning for Few-Shot Relation Learning in Knowledge Graphs*, EMNLP 2024。原文：[`Ran 等 - 2024 - Context-aware adapter tuning for few-shot relation learning in knowledge graphs.pdf`](documentation/references/Ran%20%E7%AD%89%20-%202024%20-%20Context-aware%20adapter%20tuning%20for%20few-shot%20relation%20learning%20in%20knowledge%20graphs.pdf)。
2. Yanbo Zhang, Mi Wen, Weiwei Li, Ben Niu, Weidong Qiu, Fenghua Li. *ADP-VFL: An Adaptive Differential Privacy Scheme for VPP based on Federated Learning*, IEEE ICC 2024。原文：[`Zhang 等 - 2024 - ADP-VFL An adaptive differential privacy scheme for VPP based on federated learning.pdf`](documentation/references/Zhang%20%E7%AD%89%20-%202024%20-%20ADP-VFL%20An%20adaptive%20differential%20privacy%20scheme%20for%20VPP%20based%20on%20federated%20learning.pdf)。
