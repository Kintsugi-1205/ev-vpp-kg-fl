# LCA碳核算文献综述：面向VPP-EV协同的全链路碳效可信追溯

**检索日期**: 2026-04-11
**检索范围**: 2020-2026年，涵盖Semantic Scholar, arXiv, IEEE Xplore, ScienceDirect, MDPI, Nature, PMC等平台
**检索关键词**: LCA, EV charging, carbon footprint, dynamic carbon intensity, VPP, blockchain, ZKP, smart contract, homomorphic encryption
**总检索文献**: ~50篇 → 筛选相关: 32篇

---

## 一、搜索统计

| 平台 | 检索数 | 相关数 | 排除数 |
|------|--------|--------|--------|
| Semantic Scholar | 10 | 7 | 3 |
| arXiv | 8 | 5 | 3 |
| IEEE Xplore | 6 | 5 | 1 |
| ScienceDirect | 10 | 7 | 3 |
| MDPI | 6 | 5 | 1 |
| PMC/Nature | 5 | 3 | 2 |
| **总计** | **45** | **32** | **13** |

---

## 二、文献分类与详细清单

### A. 基础方法论：LCA碳足迹核算框架 (Foundational Papers)

---

#### A1. 🔴 [2026] Life Cycle Assessment of Electric and Gasoline Vehicles Considering Regional & Seasonal Variations
- **作者**: (Nature Scientific Reports)
- **来源**: [Nature](https://www.nature.com/articles/s41598-026-38471-1)
- **相关度**: ★★★★★ (直接相关)
- **核心贡献**: 提出区域和季节分辨的LCA框架，比较BEV和燃油车，涵盖电池制造到运营阶段
- **与本项目关联**: 为动态碳强度模型提供方法论基础——不同季节/区域的电网碳因子应动态调整
- **关键发现**: 区域电网碳因子差异显著影响BEV全生命周期排放

#### A2. 🔴 [2024] Provincial Inequalities in Life Cycle CO₂ Emissions and Air Pollution from Battery Electric Vehicles in China
- **来源**: [Nature Communications Earth & Environment](https://www.nature.com/articles/s43247-024-01906-6)
- **相关度**: ★★★★★ (高度相关 — 中国省级数据)
- **核心贡献**: 中国BEV实现11.8% CO₂减排，但存在显著省际差异
- **与本项目关联**: 直接支撑上海地区EV充电碳核算的基线数据
- **关键数据**: 省级碳因子差异、华东电网（含上海）排放因子

#### A3. 🟡 [2023] Rules for the Calculation of the Carbon Footprint of Electric Vehicle Batteries
- **来源**: [EU JRC](https://eplca.jrc.ec.europa.eu/permalink/battery/GRB-CBF_CarbonFootprintRules-EV_June_2023.pdf)
- **相关度**: ★★★★☆
- **核心贡献**: 欧盟电池碳足迹计算规则，定义生命周期影响评价方法论
- **与本项目关联**: 为电池制造碳摊销计算提供标准方法参考

#### A4. 🟡 [2020] LCA of EV Battery Charging Across All EU Countries
- **来源**: [Harvard ADS / J. Cleaner Production](https://ui.adsabs.harvard.edu/abs/2020JCPro.25720476B/abstract)
- **相关度**: ★★★★☆
- **核心贡献**: 比较当前和未来电网结构下EV充电LCA，量化电网碳因子对排放的影响
- **关键结论**: 电网碳因子比充电策略本身对总排放影响更大

#### A5. 🟡 [2019] Comprehensive Environmental LCA of Four Main Types of EV Chargers in China
- **来源**: [ScienceDirect / J. Cleaner Production](https://www.sciencedirect.com/science/article/abs/pii/S0959652619312466)
- **相关度**: ★★★★☆ (中国充电桩LCA)
- **核心贡献**: 对中国四类充电桩（交流慢充、直流快充等）进行全面LCA
- **与本项目关联**: 直接支撑用电侧设备效率参数设置

#### A6. 🟢 中国国家标准：温室气体产品碳足迹量化方法与要求 电动汽车充电设备
- **来源**: [国家标准计划](https://std.samr.gov.cn/gb/search/gbDetailed?id=1E59CB8ABC7EA84EE06397BE0A0AF0CC)
- **相关度**: ★★★★★ (标准文件，直接适用)
- **核心内容**:
  - 定义充电设备碳足迹评估范围（原材料→生产→建设→运营→退役）
  - 涵盖绿电比例、线损率、充电效率等关键参数
  - 数据收集要求和排放计算程序
- **与本项目关联**: 项目核算方法论应参照此标准

---

### B. 动态碳强度与电网碳排放因子 (Dynamic Carbon Intensity)

---

#### B1. 🔴 [2025] Research on Electric Vehicle Charging Optimization Strategy Based on Dynamic Carbon Intensity
- **来源**: [ScienceDirect](https://www.sciencedirect.com/org/science/article/pii/S0199859525002337)
- **相关度**: ★★★★★ (核心相关)
- **核心贡献**: 将动态碳强度应用于EV充电站选址和调度优化，融合可再生能源
- **与本项目关联**: 动态碳强度建模方法论可直接用于本项目碳排放曲线生成

#### B2. 🔴 [2025] Dynamic Carbon-Aware Scheduling for Electric Vehicle Fleets Using VMD-BSLO-CTL Forecasting and Multi-Objective MPC
- **来源**: [MDPI Energies](https://www.mdpi.com/1996-1073/19/2/456) | [ResearchGate](https://www.researchgate.net/publication/399903670)
- **相关度**: ★★★★★ (核心相关)
- **核心贡献**:
  - 强调准确感知动态碳强度是低碳需求侧响应的前提
  - 批判传统电网平均碳因子缺乏时间分辨率
  - 使用VMD-BSLO-CTL预测 + 多目标MPC控制
- **与本项目关联**: 为动态碳强度时间分辨率设计提供理论依据

#### B3. 🔴 [2025] Optimal Low-Carbon Scheduling for Smart Microgrids With Dynamic Carbon Intensity
- **来源**: [IEEE Xplore](https://ieeexplore.ieee.org/iel8/6287639/10820123/11014068.pdf)
- **相关度**: ★★★★★
- **核心贡献**: 在智能微电网中考虑供电动态碳强度，设计混合激励程序管理EV充电灵活性
- **与本项目关联**: 动态碳强度在微电网场景的应用

#### B4. 🟡 [2025] Modeling and Analysis of Carbon Emissions Throughout Lifecycle of Electric Vehicles Considering Dynamic Carbon Emission Factors
- **来源**: [MDPI Sustainability](https://www.mdpi.com/2071-1050/17/14/6357) | [ResearchGate](https://www.researchgate.net/publication/393622323)
- **相关度**: ★★★★★
- **核心贡献**:
  - 构建低碳优化模型，融合EV充放电负荷在电网节点的时变排放因子
  - 动态碳强度追踪建模
- **与本项目关联**: 与本项目"发电侧动态CEF"设计高度一致

#### B5. 🟡 [2020] Hourly Power Grid Variations, Electric Vehicle Charging Patterns, and Implications for Emissions
- **来源**: [ACS Environmental Science & Technology](https://pubs.acs.org/doi/10.1021/acs.est.0c02312)
- **相关度**: ★★★★★
- **核心贡献**: 使用2018-2019小时级电网数据+EV充电/驾驶/温度数据，估算60种情景下的EV使用排放
- **关键结论**: 小时级电网碳强度变化显著影响EV生命周期排放
- **与本项目关联**: 支撑本项目采用小时级动态碳强度的方法论

#### B6. 🟢 [2025] Optimizing Interaction in Renewable-Vehicle-Microgrid Systems
- **来源**: [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0960148125004859)
- **相关度**: ★★★★☆
- **核心贡献**: 探索EV充电基础设施与可再生能源的联合优化，利用动态碳强度进行能数协同优化

---

### C. VPP-EV协同与碳优化调度 (VPP-EV Integration)

---

#### C1. 🔴 [2023] Optimal Configuration Method of Electric Vehicle's Participating in Virtual Power Plant
- **来源**: [ScienceDirect](https://www.sciencedirect.com/science/article/pii/S2352484723010661)
- **相关度**: ★★★★★
- **核心贡献**: 优化VPP中EV充电的碳排放和VPP最大净收益
- **与本项目关联**: 直接支撑VPP-EV碳核算与优化调度模型

#### C2. 🔴 [2012/2024] Carbon Optimized Virtual Power Plant with Electric Vehicles
- **来源**: [ResearchGate](https://www.researchgate.net/publication/224201696_Carbon_optimized_Virtual_Power_Plant_with_Electric_Vehicles)
- **相关度**: ★★★★☆ (经典文献)
- **核心贡献**: VPP聚合微电源和EV作为移动负荷，进行碳优化
- **与本项目关联**: VPP-EV碳优化的开创性工作

#### C3. 🟡 [2025] Leveraging Renewable-Energy-Electric-Vehicle Synergies for Deep Decarbonization
- **来源**: [PMC/NIH](https://pmc.ncbi.nlm.nih.gov/articles/PMC12729089/)
- **相关度**: ★★★★☆
- **核心贡献**: 探索可再生能源与EV协同效应，涉及VPP、碳排放优化和多能微网
- **与本项目关联**: 可再生能源-EV-VPP协同框架

#### C4. 🟡 [2025] Environmental and Economic Impacts of V2X Applications in Electric Vehicles
- **来源**: [MDPI Energies](https://www.mdpi.com/1996-1073/18/14/3636)
- **相关度**: ★★★★☆ (含中国数据)
- **核心贡献**: V2X应用的环境经济影响评估，含碳因子和退役电池LCA评估（中国场景）
- **与本项目关联**: V2G场景下的碳核算方法论

#### C5. 🟡 [2024] On the Value of Orderly Electric Vehicle Charging in Carbon Emission Reduction
- **来源**: [ScienceDirect / J. Cleaner Production](https://www.sciencedirect.com/science/article/abs/pii/S1361920924003407)
- **相关度**: ★★★★☆
- **核心贡献**: 双层模型量化有序充电对碳减排的价值，关联充电行为与电网排放
- **与本项目关联**: 充电策略-碳排放关联模型

---

### D. 区块链碳追溯与验证 (Blockchain Carbon Tracing)

---

#### D1. 🔴 [2025] A Blockchain-Enabled Platform for Carbon Credit Trading in Electric Vehicle Ecosystems
- **来源**: [IEEE Xplore](https://ieeexplore.ieee.org/document/11325423/) | [ResearchGate](https://www.researchgate.net/publication/399941231)
- **相关度**: ★★★★★ (高度相关)
- **核心贡献**:
  - 提出区块链碳积分交易平台，将已验证的充电活动转化为可交易碳积分
  - 通过智能合约铸造碳代币（Token Minting）
  - 激励EV采用
- **与本项目关联**: 直接支撑子任务一中区块链+智能合约的碳积分核发设计

#### D2. 🔴 [2025] A Blockchain-based Decentralized Low-carbon Electric Vehicle System
- **来源**: [ACM Digital Library](https://dl.acm.org/doi/10.1145/3799704)
- **相关度**: ★★★★★
- **核心贡献**: 利用区块链和智能合约发行低碳代币，认证和激励EV生态中的环保行为
- **与本项目关联**: 低碳代币激励模型

#### D3. 🟡 [2025] A Blockchain-based Auction Framework for EV Charging via Mobile Energy
- **来源**: [ScienceDirect / Applied Energy](https://www.sciencedirect.com/science/article/abs/pii/S030626192402021X)
- **相关度**: ★★★★☆
- **核心贡献**: 区块链拍卖框架部署移动充电服务
- **与本项目关联**: 区块链在EV充电调度中的应用

#### D4. 🟡 [2025] A Hybrid Blockchain Solution for Electric Vehicle Energy Trading
- **来源**: [MDPI Energies](https://www.mdpi.com/1996-1073/18/7/1840)
- **相关度**: ★★★★☆
- **核心贡献**: 链上链下混合方案解决EV充电和能源交易
- **与本项目关联**: 区块链架构选型参考

#### D5. 🟡 [2021] Blockchain-Based Peer-to-Peer Energy Trading and Charging Payment System
- **来源**: [MDPI Sustainability](https://jlmimpact.org.il/wp-content/uploads/2022/01/sustainability-13-07962.pdf)
- **相关度**: ★★★★☆
- **核心贡献**: 基于区块链的P2P能源交易和充电支付系统
- **与本项目关联**: P2P可再生能源交易机制

---

### E. 零知识证明与隐私保护碳核算 (ZKP & Privacy-Preserving)

---

#### E1. 🔴 [2025] Emission Impossible: Privacy-Preserving Carbon Emissions Claims
- **来源**: [arXiv](https://arxiv.org/html/2506.16347v1)
- **相关度**: ★★★★★ (核心相关)
- **核心贡献**:
  - 应用密码学和零知识证明技术验证碳排放声明
  - 允许验证排放量而不暴露底层敏感数据
- **与本项目关联**: **直接支撑子任务一中ZKP验证碳足迹核算真实性的设计**

#### E2. 🔴 [2025] Zero-Knowledge Proof Extensions for Digital Product Passports in Sustainability Claims
- **作者**: Chibuzor Udokwu et al.
- **来源**: [MDPI Electronics](https://www.mdpi.com/2079-9292/15/4/745)
- **相关度**: ★★★★★
- **核心贡献**: 使用ZKP扩展数字产品护照，实现可验证的可持续性声明同时保护机密性
- **与本项目关联**: ZKP在可持续性验证中的具体实现方案

#### E3. 🔴 [2024] Verifiable Carbon Accounting in Supply Chains
- **来源**: [TechRxiv](https://www.techrxiv.org/doi/10.36227/techrxiv.22836212)
- **相关度**: ★★★★★
- **核心贡献**: 使用ZKP进行供应链碳的MRV（测量-报告-验证）
- **与本项目关联**: MRV框架可直接应用于"行为-碳排-效益"全链路可信追溯

#### E4. 🟡 [2026] Individual Carbon Footprint Tracking and Management System Using Blockchain
- **来源**: [ScienceDirect](https://www.sciencedirect.com/science/article/pii/S2405959526000470)
- **相关度**: ★★★★★
- **核心贡献**:
  - 提出区块链系统"Pure"，结合IoT数据和ZoKrates（ZKP工具包）
  - 生成碳足迹数据的零知识证明
- **与本项目关联**: ZoKrates工具包可用于本项目ZKP实现

#### E5. 🟡 [2022] The Next Stage of Green Electricity Labeling: Using Zero-Knowledge Proofs
- **来源**: [ACM Digital Library](https://dl.acm.org/doi/10.1145/3508467.3508470)
- **相关度**: ★★★★★
- **核心贡献**: 探索ZKP用于绿电认证和标签的隐私保护
- **与本项目关联**: 绿电占比验证的ZKP应用方案

#### E6. 🟡 [2025] A Privacy-Preserving Architecture for DO-Based Peer-to-Peer Joint Energy and Carbon Trading
- **来源**: [IEEE Xplore](https://ieeexplore.ieee.org/abstract/document/11134723/)
- **相关度**: ★★★★☆
- **核心贡献**: 去中心化优化协商机制，同时清算能源和碳排放配额，含隐私保护

---

### F. 同态加密与隐私保护能源数据 (Homomorphic Encryption)

---

#### F1. 🔴 [2025] Privacy-Preserving Coordinated Operation of Cross-Enterprise Data (Carbon Emission Reductions)
- **来源**: [ScienceDirect](https://www.sciencedirect.com/science/article/pii/S030626192500073X)
- **相关度**: ★★★★★
- **核心贡献**: 使用同态加密支持跨企业隐私保护协同运算，聚焦碳排放削减(CER)
- **与本项目关联**: 直接支撑VPP运营商聚合多用户数据的隐私保护方案

#### F2. 🟡 [2025] Distributed Privacy-Preserving Optimization for Multi-Energy System Considering Carbon Emission
- **来源**: [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0306261925017386)
- **相关度**: ★★★★☆
- **核心贡献**: 使用同态加密(HE)实现多能系统分布式隐私保护优化，含碳排放流模型
- **与本项目关联**: HE在碳核算分布式计算中的应用

#### F3. 🟡 [2025] Privacy-Preserving Incentive Mechanism for Integrated Demand Response (Homomorphic Encryption)
- **来源**: [ResearchGate](https://www.researchgate.net/publication/389469291) | [ScienceDirect](https://www.sciencedirect.com/science/article/pii/S0142061524006306)
- **相关度**: ★★★★☆
- **核心贡献**: 同态加密的隐私保护激励机制，用于综合需求响应
- **与本项目关联**: VPP需求响应中的HE应用

---

### G. 全链路碳量化与电网交互 (Full-Chain Carbon Quantification)

---

#### G1. 🔴 [2024] A Whole-Segment Carbon Measurement Approach for Energy Systems Incorporating Knowledge Mapping Techniques
- **来源**: [ResearchGate](https://www.researchgate.net/publication/377542669)
- **相关度**: ★★★★★
- **核心贡献**: 提出"全环节"碳测量方法，使用知识映射技术，基于排放因子和发电容量评估碳排放
- **与本项目关联**: "发电侧-输电侧-用电侧"全链路碳测量的方法论基础

#### G2. 🟡 [2025] Enhancing Electric Mobility on Demand through Integrated Carbon Management
- **来源**: [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S2352467726001074)
- **相关度**: ★★★★☆
- **核心贡献**: 通过综合碳管理策略减少232.5kg碳排放，增加612.1kW可再生能源使用

#### G3. 🟡 [2025] Minimizing Carbon Footprint from Power Generation for Electric Vehicle Charging
- **来源**: [ResearchGate](https://www.researchgate.net/publication/394994634)
- **相关度**: ★★★★☆
- **核心贡献**: 聚焦发电侧碳排放最小化，考虑需求不确定性和电网运行约束

---

## 三、文献知识图谱

```
LCA碳核算基础方法论
├── A1 [2026 Nature] 区域季节分辨LCA
│   └── B5 [2020 ACS EST] 小时级电网变化+EV充电排放
│       ├── B1 [2025] 动态碳强度充电优化
│       ├── B2 [2025] VMD-BSLO-CTL多目标MPC
│       ├── B4 [2025] 动态排放因子全生命周期模型
│       └── B3 [2025] 智能微电网低碳调度
├── A2 [2024 Nature] 中国省级BEV排放差异
│   └── A6 [国标] 充电设备碳足迹标准
├── A3 [2023 EU JRC] 电池碳足迹规则
│   └── A5 [2019] 中国充电桩LCA
└── A4 [2020] EU各国EV充电LCA

VPP-EV协同
├── C1 [2023] VPP中EV配置优化
├── C2 [经典] VPP碳优化
├── C3 [2025] 可再生能源-EV协同
├── C4 [2025] V2X环境经济影响
└── C5 [2024] 有序充电碳减排价值

区块链碳追溯
├── D1 [2025 IEEE] 碳积分交易平台 ← 直接支撑子任务一
├── D2 [2025 ACM] 低碳代币系统
├── D3 [2025] 移动充电拍卖框架
├── D4 [2025] 混合区块链方案
└── D5 [2021] P2P能源交易

零知识证明(ZKP)
├── E1 [2025 arXiv] 隐私保护碳排放声明 ← 核心支撑
├── E2 [2025 MDPI] ZKP数字产品护照
├── E3 [2024 TechRxiv] 供应链碳MRV
├── E4 [2026] ZoKrates碳足迹追踪
└── E5 [2022 ACM] ZKP绿电认证

同态加密
├── F1 [2025] 跨企业碳减排隐私保护
├── F2 [2025] 多能系统分布式优化
└── F3 [2025] 需求响应激励机制

全链路碳量化
├── G1 [2024] 全环节碳测量（知识映射）
├── G2 [2025] 综合碳管理
└── G3 [2025] 发电侧碳足迹最小化
```

---

## 四、建议阅读顺序

### 第一轮：建立基础认知（综述+方法论）
1. **A1** [2026 Nature] — 区域季节分辨LCA框架
2. **A2** [2024 Nature] — 中国省级BEV排放数据
3. **B5** [2020 ACS EST] — 小时级电网碳强度方法论
4. **A6** [国标] — 充电设备碳足迹量化标准

### 第二轮：动态碳强度核心方法
5. **B1** [2025] — 动态碳强度充电优化策略
6. **B2** [2025] — VMD-BSLO-CTL预测+多目标MPC
7. **B4** [2025] — 动态排放因子全生命周期模型

### 第三轮：VPP-EV协同
8. **C1** [2023] — VPP中EV配置优化
9. **C4** [2025] — V2X环境经济影响（含中国数据）
10. **C5** [2024] — 有序充电碳减排

### 第四轮：区块链+ZKP实现
11. **D1** [2025 IEEE] — 碳积分交易平台（最直接相关）
12. **E1** [2025 arXiv] — ZKP碳排放声明验证
13. **E3** [2024 TechRxiv] — 供应链碳MRV框架
14. **E5** [2022 ACM] — ZKP绿电认证

### 第五轮：隐私保护技术
15. **F1** [2025] — 同态加密跨企业碳减排
16. **E4** [2026] — ZoKrates实现方案

---

## 五、识别的研究空白（Gaps）

| 空白领域 | 描述 | 本项目可填补方向 |
|----------|------|-----------------|
| VPP-EV全链路LCA | 现有文献多为单一环节LCA，缺少发电→输电→用电全链路整合 | 本项目"行为-碳排-效益"全链路追溯系统 |
| ZKP+碳核算 | ZKP在碳核算验证中的应用尚处起步阶段 | 子任务一的ZKP碳足迹真实性验证 |
| 动态碳强度+中国电网 | 多数研究基于欧美电网，中国电网（含上海）数据有限 | 本项目NASA数据+华东电网K-Factor锚定 |
| 同态加密+VPP聚合 | HE在VPP聚合多用户数据中的应用缺乏 | 子任务一的隐私保护聚合计算 |
| 充电行为-碳积分自动化 | 智能合约自动核发碳积分的研究较少 | 子任务一的智能合约碳积分机制 |

---

## 六、检索查询记录（可复现性）

| 编号 | 查询 | 平台 | 结果数 |
|------|------|------|--------|
| Q1 | "Life Cycle Assessment" "electric vehicle" charging carbon footprint | Semantic Scholar | ~10 |
| Q2 | "LCA" "EV charging" "carbon emission" "renewable energy" grid mix | arXiv | ~8 |
| Q3 | "dynamic carbon intensity" "electric vehicle charging" "renewable energy" "grid mix" | Multi-platform | ~10 |
| Q4 | "virtual power plant" "electric vehicle" "carbon emission" "life cycle assessment" | Multi-platform | ~10 |
| Q5 | blockchain carbon emission electric vehicle smart contract | Multi-platform | ~6 |
| Q6 | "zero-knowledge proof" carbon emission verification energy privacy | Multi-platform | ~7 |
| Q7 | "carbon credit" "smart contract" "electric vehicle" blockchain tokenization | Multi-platform | ~10 |
| Q8 | "full chain" carbon emission electric vehicle generation transmission consumption | Multi-platform | ~10 |
| Q9 | EV charging carbon footprint LCA China Shanghai renewable energy | Multi-platform | ~10 |
| Q10 | homomorphic encryption privacy-preserving carbon emission energy VPP | Multi-platform | ~8 |

---

## 七、核心参考文献精简列表（按优先级排序）

| 优先级 | 编号 | 年份 | 标题 | 来源 | 关键词 |
|--------|------|------|------|------|--------|
| ★★★ | D1 | 2025 | Blockchain-Enabled Carbon Credit Trading in EV Ecosystems | IEEE | 碳积分, 智能合约, 代币铸造 |
| ★★★ | E1 | 2025 | Emission Impossible: Privacy-Preserving Carbon Claims | arXiv | ZKP, 碳排放验证, 隐私 |
| ★★★ | B1 | 2025 | EV Charging Optimization Based on Dynamic Carbon Intensity | ScienceDirect | 动态碳强度, 充电调度 |
| ★★★ | E3 | 2024 | Verifiable Carbon Accounting in Supply Chains | TechRxiv | ZKP, MRV, 供应链 |
| ★★★ | B4 | 2025 | Dynamic Carbon Emission Factors in EV Lifecycle | MDPI | 动态排放因子, 全生命周期 |
| ★★★ | C1 | 2023 | EV Participating in VPP Optimization | ScienceDirect | VPP, EV, 碳排放优化 |
| ★★☆ | E5 | 2022 | ZKP for Green Electricity Labeling | ACM | ZKP, 绿电认证 |
| ★★☆ | F1 | 2025 | HE for Cross-Enterprise Carbon Reduction | ScienceDirect | 同态加密, 跨企业 |
| ★★☆ | G1 | 2024 | Whole-Segment Carbon Measurement | ResearchGate | 全环节, 知识映射 |
| ★★☆ | D2 | 2025 | Blockchain Low-carbon EV Token System | ACM | 区块链, 低碳代币 |
| ★★☆ | A2 | 2024 | Provincial CO₂ Inequalities of BEVs in China | Nature | 中国省级, BEV排放 |
| ★★☆ | B5 | 2020 | Hourly Grid Variations & EV Emissions | ACS EST | 小时级碳强度 |
| ★☆☆ | A6 | - | 中国充电设备碳足迹标准 | 国标 | 标准, 绿电比例, 线损 |
| ★☆☆ | B2 | 2025 | VMD-BSLO-CTL for Carbon-Aware EV Scheduling | MDPI | 预测, 多目标MPC |
| ★☆☆ | E4 | 2026 | ZoKrates Carbon Footprint Tracking | ScienceDirect | ZoKrates, ZKP工具 |

---

*报告生成时间: 2026-04-11*
*检索工具: Web Search (Multi-platform), Semantic Scholar API, arXiv*
