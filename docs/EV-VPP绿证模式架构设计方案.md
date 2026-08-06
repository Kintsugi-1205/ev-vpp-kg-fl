# EV-VPP 绿证模式架构设计方案

> 文档版本：v1.0  
> 适用项目：EV-VPP 跨机构协同治理与碳效调度系统  
> 设计状态：建议方案  
> 关联文档：`EV-VPP整体技术文档.md`、`carbon_credit_policy_v2.md`

---

## 1. 设计背景

EV-VPP 系统面向负荷聚合平台、电网、充电运营商及商业、高速、办公、居民等公共充电场景，形成“数据贡献与授权—联邦训练—贡献评分—治理存证—碳核算—调度约束输出”的闭环。

现有碳核算采用位置口径与市场口径双轨设计：

- **位置口径**根据充电时段和区域电力排放因子计算调度减排量及内部碳效积分；
- **市场口径**根据已核销、可追溯并完成匹配的绿证，确认可再生能源环境属性；
- 绿证只进入市场口径排放和绿电得分，不替代位置口径减排计算；
- 碳效积分属于项目内部治理指标，不是绿证、CCER、碳配额或其他可交易碳资产；
- 综合碳效分影响 VPP 调度优先权，但收益分成仍只按数据贡献分计算。

本方案解决以下核心问题：

1. 绿证由谁采购、持有和享有环境属性；
2. 聚合平台、VPP主体、充电运营商和车主分别承担什么角色；
3. 绿证如何与充电会话、核算周期及VPP主体匹配；
4. 如何防止同一绿证被重复分配、重复核销或重复声明；
5. 绿证数据如何接入现有碳核算、治理账本和调度评分；
6. 如何兼顾工程可实现性、跨机构公平性和后续扩展能力。

---

## 2. 模式选择

### 2.1 推荐模式

本项目采用：

> **VPP主体确权、聚合平台托管、充电会话匹配、核算周期汇总的机构级绿证模式。**

具体含义如下：

- 绿证对应的环境属性归实际承担采购成本的VPP主体、充电运营商、车队企业或其他委托机构；
- 聚合平台可以统一代购、登记、分配、匹配和核销绿证，但不因提供技术服务而自动取得环境属性；
- 当前版本不将绿证环境属性直接拆分并确权给个人车主；
- 车主的有序充电、延迟充电和V2G响应贡献，通过充电优惠、调度补偿或内部激励单独结算；
- 已完成核验、核销和匹配的绿证电量，进入对应VPP的市场口径排放及绿电得分；
- 同一绿证或同一绿证电量份额只能用于一个最终环境属性声明主体。

### 2.2 不采用的模式

#### 个人车主直接持证模式

当前不采用，原因包括：

- 现有治理和评分粒度为VPP或机构级，而非个人账户级；
- 公共充电单次电量较小，绿证需要跨大量会话分摊；
- 车辆ID在系统中进行哈希化处理，不具备个人绿证实名账户管理能力；
- 尚未建立车主绿证购买、退出、转让、声明和争议处理机制；
- 会显著增加合同、隐私、核销及审计复杂度。

#### 中心平台统一占有模式

当前不采用，原因包括：

- 可能造成成本承担者与环境权益受益者不一致；
- 不利于跨VPP公平评分；
- 容易出现平台集中使用其他机构出资绿证进行自身披露的风险；
- 与跨机构协同治理和可追溯确权目标不一致。

---

## 3. 设计原则

### 3.1 权责一致

绿证环境属性原则上归采购成本承担主体。平台代购不改变最终权益归属，除非合同明确约定转让。

### 3.2 物理用电与环境属性分离

充电电量是物理电能消费记录，绿证是可再生能源环境属性凭证。二者必须建立关联，但不得混同。

### 3.3 位置口径与市场口径分离

- 位置口径反映实际电网时空排放强度；
- 市场口径反映经绿证确认的环境属性；
- 有绿证不等于发生了低碳调度；
- 低碳时段充电也不自动取得绿证权益。

### 3.4 不重复计算

同一绿证编号、同一可分配电量份额和同一核销用途不得重复使用。

### 3.5 证据优先

绿证进入市场口径和绿电得分前，必须具备可核验的证书、主体、交易、匹配与核销证据。

### 3.6 最小披露

链上或链式账本仅保存必要审计元数据和哈希，不保存个人身份、完整证书文件或原始交易隐私数据。

### 3.7 版本化与可重放

绿证规则、匹配规则、核算周期、评分公式及排放因子均应版本化，确保历史结果可复算、可审计。

---

## 4. 参与主体与职责

| 主体 | 核心职责 | 是否可拥有绿证环境属性 | 是否直接获得绿电得分 |
| --- | --- | ---: | ---: |
| EV-VPP聚合平台 | 代购、托管、匹配、核销、核算、存证和接口服务 | 仅限自费采购或合同明确转让部分 | 仅限平台作为被评分VPP主体时 |
| VPP主体 | 提交授权、承担采购成本、确认用途、接受审计 | 是 | 是 |
| 充电运营商/场站 | 提供计量、会话和场站数据，可作为采购主体 | 是 | 视治理主体划分而定 |
| 企业车队 | 承担专项绿电采购成本，声明车队绿电消费 | 是 | 可映射至所属VPP |
| 个人车主 | 提供充电灵活性和调度响应 | 当前版本默认否 | 不直接获得机构级绿电得分 |
| 电网或第三方核验机构 | 提供电量、排放因子、绿证或交易核验依据 | 否 | 否 |
| 治理合约/账本 | 执行规则、记录摘要、保证可追溯性 | 否 | 否 |

---

## 5. 总体架构

```mermaid
flowchart LR
    A[绿证交易或采购渠道] --> B[绿证接入网关]
    B --> C[绿证登记与权属服务]
    C --> D[绿证库存与份额台账]

    E[VPP/运营商采购委托] --> C
    F[充电会话与计量数据] --> G[会话资格校验]
    H[时段/区域排放因子] --> I[双轨碳核算服务]

    D --> J[绿证-会话匹配引擎]
    G --> J
    J --> K[核销编排与状态管理]
    K --> L[经验证绿电电量]

    F --> I
    L --> I
    I --> M[周期碳效与绿电得分]
    M --> N[治理与调度优先评分]

    C --> O[审计证据仓]
    J --> O
    K --> O
    I --> O
    O --> P[链式账本/区块链存证]

    N --> Q[Priority_Mask与碳敏感调度]
```

### 5.1 分层结构

#### 接入层

负责连接绿证交易平台、VPP、充电运营商、场站计量系统和排放因子来源。

#### 权属与库存层

负责绿证登记、权益主体识别、证书电量库存、可用份额和状态管理。

#### 匹配与核销层

负责将绿证电量与合格充电会话匹配，生成核销批次并保证不可重复使用。

#### 核算与评分层

负责市场口径排放、绿电比例、内部碳效分和综合调度优先分计算。

#### 治理与审计层

负责授权校验、证据哈希、规则版本、异常记录和不可篡改存证。

#### 调度输出层

将碳效结果与数据贡献评分共同转换为调度准入及优先级约束。

---

## 6. 核心业务对象

### 6.1 GreenCertificate

表示一张可核验绿证。

```yaml
certificate_id: string
issuer: string
project_id: string
energy_source: wind | solar | hydro | biomass | other
generation_region: string
generation_start: datetime
generation_end: datetime
certificate_kwh: decimal
owner_subject_id: string
custodian_subject_id: string
acquisition_type: self_purchase | entrusted_purchase | transfer
transaction_ref: string
status: registered | available | partially_allocated | fully_allocated | retired | invalid
issued_at: datetime
registered_at: datetime
source_document_hash: string
```

### 6.2 CertificateLot

用于处理一张绿证对应电量的内部份额化分配。该对象是项目内部记账单元，不改变外部绿证证书本体。

```yaml
lot_id: string
certificate_id: string
owner_subject_id: string
total_kwh: decimal
available_kwh: decimal
allocated_kwh: decimal
retired_kwh: decimal
policy_version: string
created_at: datetime
```

### 6.3 ChargingSession

复用现有充电会话对象，并补充绿证匹配字段。

```yaml
session_id: string
episode_key: string
vpp_id: string
station_id: string
vehicle_hash: string
start_time: datetime
end_time: datetime
charge_kwh: decimal
meter_quality: verified | platform | manual
region: string
grid_ci_g_per_kwh: decimal
eligible_green_kwh: decimal
```

### 6.4 CertificateAllocation

表示绿证电量份额与充电会话之间的匹配关系。

```yaml
allocation_id: string
certificate_id: string
lot_id: string
session_id: string
beneficiary_subject_id: string
allocated_kwh: decimal
match_rule_version: string
match_score: decimal
status: proposed | validated | locked | retired | reversed
created_at: datetime
validated_at: datetime
```

### 6.5 RetirementBatch

表示一次核销批次。

```yaml
retirement_batch_id: string
owner_subject_id: string
accounting_period: string
certificate_ids: list[string]
allocation_ids: list[string]
retired_kwh: decimal
retirement_ref: string
status: pending | submitted | confirmed | rejected | reversed
retired_at: datetime
evidence_hash: string
```

### 6.6 GreenClaim

表示最终环境属性声明及其受益主体。

```yaml
claim_id: string
beneficiary_subject_id: string
accounting_period: string
verified_green_kwh: decimal
total_eligible_kwh: decimal
green_ratio: decimal
retirement_batch_ids: list[string]
claim_scope: vpp | station | fleet
status: draft | verified | published | revoked
policy_version: string
```

---

## 7. 权属模型

### 7.1 三类角色分离

系统必须分别记录：

1. **环境属性所有者 `owner_subject_id`**：承担采购成本并拥有环境权益的主体；
2. **托管方 `custodian_subject_id`**：负责技术管理、分配和核销的主体；
3. **最终声明受益人 `beneficiary_subject_id`**：使用该环境属性进行绿电核算或披露的主体。

通常情况下：

```text
owner_subject_id = beneficiary_subject_id
custodian_subject_id = 聚合平台
```

若发生合法转让，所有者与最终受益人可不同，但必须保存合同和交易依据。

### 7.2 默认权属规则

| 场景 | 所有者 | 托管方 | 最终受益人 |
| --- | --- | --- | --- |
| VPP自行购买 | VPP | VPP或平台 | VPP |
| VPP委托平台代购并付款 | VPP | 平台 | VPP |
| 平台自费采购用于自营业务 | 平台 | 平台 | 平台 |
| 充电运营商采购并接入VPP | 运营商 | 平台 | 运营商或合同约定VPP |
| 企业车队专项采购 | 车队企业 | 平台 | 车队企业 |
| 车主仅参与调度未支付绿证费用 | 对应采购机构 | 平台 | 对应采购机构 |

### 7.3 禁止规则

- 平台不得将VPP委托采购的绿证用于平台自身绿电声明；
- 同一绿证电量不得同时分配给多个最终受益主体；
- 已核销电量不得再次进入可用库存；
- 仅有电网新能源占比，不得推定任何主体拥有绿证环境属性；
- 车主的调度行为积分不得自动转化为绿证所有权。

---

## 8. 绿证生命周期

```mermaid
stateDiagram-v2
    [*] --> Registered: 登记并核验
    Registered --> Available: 权属与交易证据通过
    Available --> PartiallyAllocated: 部分电量匹配
    Available --> FullyAllocated: 全部电量匹配
    PartiallyAllocated --> FullyAllocated: 剩余电量继续匹配
    PartiallyAllocated --> Retired: 已分配部分完成核销
    FullyAllocated --> Retired: 全部完成核销
    Registered --> Invalid: 核验失败
    Available --> Invalid: 被撤销或证书异常
    PartiallyAllocated --> Invalid: 异常冻结并人工处理
    Retired --> [*]
    Invalid --> [*]
```

### 8.1 登记

平台接收绿证编号、证书文件、交易凭证、采购主体和用途信息，并进行格式及完整性校验。

### 8.2 核验

验证以下内容：

- 证书编号唯一；
- 核发机构和项目有效；
- 证书电量与时间范围有效；
- 采购、转让或委托关系完整；
- 当前状态未被核销、撤销或重复导入；
- 环境权益主体与资金承担主体一致或具有合法转让依据。

### 8.3 入库

核验通过后创建绿证库存份额，状态设置为 `available`。

### 8.4 匹配

匹配引擎依据主体、核算周期、区域、时间和可用电量，将绿证份额分配给合格充电会话。

### 8.5 锁定

进入核销批次的分配记录转换为 `locked`，禁止其他任务再次占用。

### 8.6 核销

外部核销确认后，更新证书、份额、分配和核销批次状态，并生成绿电声明记录。

### 8.7 审计与撤销

若发现证书无效、交易撤销或匹配错误：

- 未核销记录可解除锁定并重新分配；
- 已核销记录原则上不得直接回滚，应建立冲正记录；
- 已发布绿电声明应标记为撤销，并重新计算受影响周期评分。

---

## 9. 绿证与充电会话匹配规则

### 9.1 会话准入条件

只有满足以下条件的充电会话才能参与绿证匹配：

- 会话归属VPP或受益主体明确；
- 充电电量大于0；
- 起止时间有效；
- 场站、区域和计量来源可追溯；
- 会话未被删除、冲正或重复核算；
- 会话未被其他绿证全额覆盖；
- 数据授权范围允许用于市场口径核算。

### 9.2 匹配优先级

推荐按以下顺序匹配：

1. 主体完全一致；
2. 发电与用电核算周期一致；
3. 区域一致或满足允许的跨区域规则；
4. 时间距离最小；
5. 数据质量更高的会话优先；
6. 已承诺绿色充电产品或企业车队合同的会话优先；
7. 在相同条件下按会话开始时间排序，确保结果可重放。

### 9.3 匹配电量约束

对绿证份额 `c` 和会话 `i`：

```text
0 <= allocation_kWh[c,i]
allocation_kWh[c,i] <= certificate_available_kWh[c]
allocation_kWh[c,i] <= session_uncovered_kWh[i]
```

受益主体周期内经验证绿电量：

```text
verified_green_kWh = sum(allocation_kWh)
```

并满足：

```text
verified_green_kWh <= retired_certificate_kWh
verified_green_kWh <= eligible_charging_kWh
```

### 9.4 时段匹配等级

| 等级 | 匹配范围 | 建议用途 |
| --- | --- | --- |
| L1 | 同一小时或调度时段 | 高可信实时绿色充电产品 |
| L2 | 同一自然日 | 日内绿电匹配 |
| L3 | 同一自然月 | 常规机构级绿电核算 |
| L4 | 同一年度 | 仅用于过渡或披露，不建议获得满额绿电得分 |

建议将匹配等级写入策略配置，并对宽松匹配设置质量折扣。

### 9.5 建议匹配评分

```text
match_score =
    w_subject * subject_match
  + w_time * time_match
  + w_region * region_match
  + w_meter * meter_quality
  + w_contract * contract_priority
```

建议默认：

```yaml
w_subject: 0.35
w_time: 0.25
w_region: 0.15
w_meter: 0.15
w_contract: 0.10
minimum_match_score: 0.70
```

主体不一致时不得通过评分补偿，必须作为硬约束处理。

---

## 10. 双轨碳核算接入

### 10.1 位置口径

位置口径继续用于计算低碳调度产生的减排量和内部碳效积分：

```text
B = E * EF_base / 1000
L = E * EF_location / 1000
Delta = max(0, B - L)
r = Delta / B
q = min(q_meter, q_factor)
P = 10 * Delta * (1 + 0.5 * r) * q
```

绿证不改变 `EF_location`，也不直接增加 `Delta`。

### 10.2 市场口径

市场口径用于体现经核销绿证对应的环境属性：

```text
M = E * ((1 - g) * EF_residual + g * EF_green) / 1000
```

其中：

```text
g = verified_green_kWh / eligible_charging_kWh
```

只有满足以下条件时，`g` 才可大于0：

- 绿证编号存在且有效；
- 权属和受益主体清晰；
- 绿证已完成核销；
- 绿证电量已与合格会话匹配；
- 核销电量没有重复使用；
- 匹配策略版本和证据哈希可追溯。

### 10.3 周期评分

```text
P_period = sum(P)
G = verified_green_kWh / total_kWh
S_carbon = 0.8 * (1 - exp(-P_period / 200)) + 0.2 * G
S_priority = 0.7 * S_contribution + 0.3 * S_carbon
```

绿证只影响 `G`，不直接改变数据贡献分，也不直接参与收益分成。

### 10.4 匹配质量折扣扩展

为区分不同匹配精度，可选引入：

```text
G_effective = G * q_certificate * q_temporal * q_audit
```

其中：

- `q_certificate`：证书和交易证据质量；
- `q_temporal`：时段匹配等级折扣；
- `q_audit`：审计完整性折扣。

第一版可保持现有 `G` 公式不变，仅将质量系数作为审计字段，为后续版本升级保留接口。

---

## 11. 服务与模块设计

建议在 `src/ev_vpp` 下新增或扩展以下模块：

```text
src/ev_vpp/
  carbon/
    certificates.py            # 绿证、份额、匹配和核销领域模型
    certificate_registry.py    # 登记、核验和状态管理
    certificate_inventory.py   # 证书电量库存与并发锁
    certificate_matching.py    # 绿证-会话匹配引擎
    certificate_retirement.py  # 核销批次编排
    market_accounting.py       # 市场口径排放与绿电比例
    credits.py                 # 周期碳效分和综合评分接入

  governance/
    certificate_policy.py      # 权属、授权与使用规则
    certificate_attestation.py # 绿证证据与哈希存证
    blockchain_ledger.py       # 账本写入与验证

  pipelines/
    certificate_import.py      # 绿证批量导入
    certificate_match.py       # 周期匹配任务
    certificate_retire.py      # 核销任务
    certificate_audit.py       # 一致性和重复使用检查
```

建议新增配置：

```text
configs/
  green_certificate_policy.yaml
```

配置示例：

```yaml
policy_version: GC-1.0
ownership_mode: institutional
personal_owner_enabled: false
custodian_mode: platform

matching:
  temporal_level: monthly
  require_same_beneficiary: true
  require_region_match: false
  minimum_match_score: 0.70
  allow_partial_allocation: true

retirement:
  require_external_confirmation: true
  lock_before_submission: true
  reversal_mode: compensating_record

scoring:
  green_weight_in_carbon_score: 0.20
  certificate_quality_discount_enabled: false

privacy:
  hash_vehicle_id: true
  store_certificate_document_on_chain: false
  store_transaction_amount_on_chain: false
```

---

## 12. 接口设计

### 12.1 绿证登记

```http
POST /api/v1/green-certificates
```

请求示例：

```json
{
  "certificate_id": "GC-2026-000001",
  "owner_subject_id": "VPP-COMMERCIAL-01",
  "custodian_subject_id": "EV-VPP-PLATFORM",
  "certificate_kwh": 1000,
  "energy_source": "solar",
  "generation_region": "REGION-A",
  "generation_start": "2026-06-01T00:00:00+08:00",
  "generation_end": "2026-06-30T23:59:59+08:00",
  "transaction_ref": "TX-001",
  "source_document_hash": "sha256:..."
}
```

### 12.2 查询库存

```http
GET /api/v1/green-certificates/inventory?owner_subject_id={id}
```

### 12.3 执行匹配

```http
POST /api/v1/green-certificates/match
```

```json
{
  "beneficiary_subject_id": "VPP-COMMERCIAL-01",
  "accounting_period": "2026-06",
  "policy_version": "GC-1.0"
}
```

### 12.4 创建核销批次

```http
POST /api/v1/green-certificates/retirement-batches
```

### 12.5 确认核销

```http
POST /api/v1/green-certificates/retirement-batches/{batch_id}/confirm
```

### 12.6 查询绿电声明

```http
GET /api/v1/green-claims?beneficiary_subject_id={id}&accounting_period={period}
```

### 12.7 审计检查

```http
POST /api/v1/green-certificates/audit
```

审计结果至少包含：

- 重复证书编号；
- 证书电量超分配；
- 已核销电量重复使用；
- 主体不一致；
- 会话超覆盖；
- 缺失核销证据；
- 无效或过期证书；
- 评分结果与绿电声明不一致。

---

## 13. 数据库与唯一约束

建议采用关系数据库保存链下业务数据，账本保存摘要和证据哈希。

### 13.1 核心表

```text
green_certificates
certificate_lots
certificate_allocations
retirement_batches
retirement_batch_items
green_claims
certificate_audit_events
```

### 13.2 关键唯一约束

```text
UNIQUE(certificate_id)
UNIQUE(allocation_id)
UNIQUE(retirement_ref)
UNIQUE(beneficiary_subject_id, accounting_period, policy_version)
```

### 13.3 电量一致性约束

```text
allocated_kwh + available_kwh + invalidated_kwh = total_kwh
retired_kwh <= allocated_kwh
session_allocated_kwh <= session_charge_kwh
```

建议使用数据库事务和行级锁，避免多个匹配任务并发占用同一绿证份额。

---

## 14. 账本与审计存证

### 14.1 链上或链式账本字段

```yaml
record_type: green_certificate_registration | allocation | retirement | claim | reversal
subject_hash: string
beneficiary_hash: string
certificate_id_hash: string
allocation_hash: string
retirement_batch_hash: string
accounting_period: string
verified_green_kwh: decimal
policy_version: string
transaction_ref_hash: string
evidence_hash: string
previous_hash: string
created_at: datetime
```

### 14.2 链下保存内容

- 证书原始文件；
- 采购合同和委托协议；
- 交易凭证；
- 匹配明细；
- 会话计量记录；
- 外部核销回执；
- 核算报告和异常处理记录。

### 14.3 隐私原则

- 车辆ID仅保存哈希；
- 不在账本中保存车主姓名、手机号或支付信息；
- 不在账本中公开采购价格；
- 跨机构查询遵循最小权限和用途授权；
- 原始证书和合同仅保存在授权证据仓。

---

## 15. 异常与冲正机制

| 异常 | 处理方式 |
| --- | --- |
| 重复导入同一绿证 | 拒绝导入并记录审计事件 |
| 证书电量超分配 | 阻断事务，回滚本次匹配 |
| 会话电量被重复覆盖 | 仅允许分配剩余未覆盖电量 |
| 证书核验失败 | 标记为 `invalid`，不得进入库存 |
| 核销提交失败 | 解除锁定或保持待处理状态，由策略决定 |
| 已核销后发现错误 | 新增冲正记录，不改写历史账本 |
| VPP退出系统 | 未核销库存按合同退回、转移或冻结 |
| 会话数据被修正 | 重算影响范围，必要时撤销声明并重新评分 |
| 外部证书状态变化 | 冻结相关声明并触发审计告警 |

---

## 16. 与车主激励的边界

当前绿证模式不直接向个人车主确权，但车主的调度贡献必须单独计量和激励。

建议车主激励由以下部分构成：

```text
车主激励 = 调度响应补偿 + V2G能量补偿 + 电池损耗补偿 + 可选绿色产品优惠
```

其中：

- 调度响应补偿依据延迟充电、削峰填谷和响应完成度计算；
- V2G补偿依据实际回馈电量和服务时段计算；
- 电池损耗补偿独立于绿证核算；
- 车主购买明确标识的绿色充电产品时，可在后续版本建立个人绿电消费凭证，但不得与机构级声明重复。

---

## 17. 安全与权限控制

建议采用基于角色和资源归属的权限模型：

| 角色 | 主要权限 |
| --- | --- |
| PlatformAdmin | 配置规则、管理核销接口、查看全局审计 |
| CertificateCustodian | 登记、托管、匹配和提交核销 |
| VPPOwner | 查看本主体库存、分配、声明和评分 |
| StationOperator | 提交会话与计量证据 |
| Auditor | 只读访问证据摘要、匹配和核销记录 |
| DispatchService | 只读取已验证绿电比例和碳效评分 |

关键操作要求：

- 绿证导入、权属变更和核销需双人复核或数字签名；
- 核销批次提交前必须冻结对应份额；
- 所有状态变更写入不可变审计日志；
- API请求包含请求ID，保证幂等性；
- 外部核销回执必须验证签名或可信来源。

---

## 18. 运行流程

### 18.1 日常数据流程

```text
充电会话入库
-> 会话完整性和授权校验
-> 位置口径排放及调度积分计算
-> 形成待匹配绿电电量池
```

### 18.2 周期绿证流程

```text
导入或同步绿证
-> 核验权属和证书状态
-> 形成可用库存
-> 按VPP和核算周期匹配会话
-> 锁定绿证份额
-> 提交并确认核销
-> 生成verified_green_kWh和G
-> 重算S_carbon与S_priority
-> 写入治理账本和报告
```

### 18.3 调度接入流程

```text
读取S_contribution
-> 读取P_period和G
-> 计算S_carbon
-> 计算S_priority
-> 校验容量、数据质量和授权硬门槛
-> 生成Priority_Mask
-> 下发碳敏感调度规则
```

---

## 19. 验收标准

### 19.1 功能验收

- 能登记、核验和查询绿证；
- 能区分所有者、托管方和受益主体；
- 能进行部分电量分配；
- 能按主体和周期匹配充电会话；
- 能创建、锁定和确认核销批次；
- 能生成 `verified_green_kWh` 和 `G`；
- 能接入现有市场口径排放和综合调度评分；
- 能输出完整审计报告。

### 19.2 一致性验收

- 同一绿证编号只能登记一次；
- 总分配电量不得超过证书电量；
- 同一会话的绿证覆盖不得超过实际充电电量；
- 未核销绿证不得进入正式绿电得分；
- 已核销电量不得再次进入库存；
- 绿电得分所属主体必须与声明受益主体一致；
- 重复执行相同任务不得产生重复分配或重复核销。

### 19.3 审计验收

任一周期绿电得分均应可追溯至：

```text
VPP主体
-> GreenClaim
-> RetirementBatch
-> CertificateAllocation
-> GreenCertificate
-> 交易与核销证据
-> ChargingSession
-> 计量与授权证据
```

### 19.4 测试用例

至少覆盖：

1. 单张证书完整匹配多个会话；
2. 单个会话由多张证书覆盖；
3. 证书电量不足时部分匹配；
4. 多VPP并发匹配同一库存；
5. 重复证书导入；
6. 核销失败后恢复；
7. 已核销证书重复使用；
8. 会话数据冲正后重算；
9. 主体不一致时拒绝匹配；
10. 无绿证时 `g=0`，但位置口径积分正常计算。

---

## 20. 分阶段实施路线

### 阶段一：最小可用版本

- 机构级确权；
- 手工或文件导入绿证；
- 月度匹配；
- 平台托管；
- 核销状态人工确认；
- JSONL链式账本存证；
- 接入 `G` 和现有调度评分公式。

### 阶段二：自动核验与精细匹配

- 对接绿证交易或核销平台；
- 自动验证证书状态；
- 日级或小时级匹配；
- 匹配质量评分；
- 可视化库存与核销报告；
- 异常告警和自动审计。

### 阶段三：跨机构交易与可选个人凭证

- 支持VPP间绿证委托与转移；
- 支持企业车队独立声明；
- 支持经合同授权的绿色充电产品；
- 为车主生成不可交易的个人绿色充电凭证；
- 确保个人凭证与机构声明采用互斥核算边界。

---

## 21. 最终设计结论

本项目不应把绿证默认归属个人车主，也不应由中心平台无条件占有所有绿证。最适合当前EV-VPP治理结构的模式是：

> **绿证环境属性归实际承担采购成本的VPP、充电运营商、车队企业或其他委托机构；聚合平台负责集中托管、登记、匹配、核销和审计；完成核销的绿证电量与具体充电会话建立可追溯关系，并按核算周期汇总进入对应VPP的市场口径排放和绿电得分。**

该模式保持以下边界：

- 调度减排依靠位置口径和实际充电行为；
- 绿色环境属性依靠绿证；
- 车主调度贡献通过独立激励机制结算；
- 绿证不参与数据贡献收益分成；
- 同一环境属性只能被一个最终主体声明；
- 全流程具备版本化、可追溯、不可重复和可审计能力。

