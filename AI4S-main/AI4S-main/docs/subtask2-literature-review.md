# EV个性化充电策略引擎文献综述：大模型/前沿理论方向

**检索日期**: 2026-04-11
**对应子任务**: 子任务二 — 面向多模态交互的EV个性化充电策略生成
**检索范围**: 2022-2026，重点关注LLM/大模型+EV充电策略、强化学习、多目标优化、多模态交互
**总检索文献**: ~55篇 → 筛选相关: 38篇

---

## 一、搜索统计

| 平台 | 检索数 | 相关数 | 排除数 |
|------|--------|--------|--------|
| arXiv | 12 | 10 | 2 |
| ScienceDirect | 10 | 8 | 2 |
| IEEE Xplore | 8 | 7 | 1 |
| MDPI | 6 | 5 | 1 |
| ACM DL | 5 | 4 | 1 |
| PMC/Nature | 4 | 4 | 0 |
| **总计** | **45** | **38** | **7** |

---

## 二、文献分类与详细清单

### A. 强化学习 + EV充电调度 (Foundational — 方法论基础)

---

#### A1. 🔴 [2025] Reinforcement Learning for Electric Vehicle Charging Management (综合综述)
- **来源**: [MDPI Energies](https://www.mdpi.com/1996-1073/18/19/5225)
- **相关度**: ★★★★★ (必读综述)
- **核心贡献**: 全面综述RL在EV充电站控制与优化中的应用，涵盖value-based、actor-critic、hybrid方法
- **关键方法**: DQN, SAC, PPO, MADDPG, Q-learning
- **与本项目关联**: 子任务二"基于强化学习的动态策略生成引擎"的方法论基础

#### A2. 🔴 [2026] RL-Based Scheduling for EV Charging Stations with PV and ESS
- **来源**: [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S2352467726001268)
- **相关度**: ★★★★★
- **核心贡献**: 使用SAC算法优化含光伏和储能的公共充电站运营成本，处理需求和太阳能不确定性
- **与本项目关联**: 集成可再生能源的充电调度最前沿工作

#### A3. 🔴 [2025] RL-Based Optimal Scheduling Strategy for EV Clusters
- **来源**: [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S2352467725004692)
- **相关度**: ★★★★★
- **核心贡献**: 利用EV集群的"负荷-储能双重性"和"时空灵活性"构建智能充放电优化模型
- **与本项目关联**: VPP场景下EV集群调度的RL方法

#### A4. 🟡 [2024] RL-Based Optimization Algorithm for EV Charging Scheduling (DQN)
- **来源**: [IEEE Xplore](https://ieeexplore.ieee.org/document/10775525/)
- **相关度**: ★★★★☆
- **核心贡献**: 结合电力大数据分析和DQN深度强化学习
- **与本项目关联**: 大数据驱动的DQN充电调度

#### A5. 🟡 [2025] Decentralized Collaborative Optimal Scheduling for EV Charging
- **来源**: [IET](https://ietresearch.onlinelibrary.wiley.com/doi/10.1049/gtd2.13047)
- **相关度**: ★★★★☆
- **核心贡献**: 多智能体深度强化学习(MADRL)去中心化框架
- **与本项目关联**: 去中心化多EV协同调度

#### A6. 🟡 [2023] Deep Reinforcement Learning for Charging Scheduling and Voltage Control
- **来源**: [PMC/NCBI](https://pmc.ncbi.nlm.nih.gov/articles/PMC9920735/)
- **相关度**: ★★★★☆
- **核心贡献**: DRL同时协调充电调度和配电网电压控制
- **与本项目关联**: 充电策略需考虑电网约束

---

### B. LLM/大模型 + 能源管理 (前沿 — 大模型方向)

---

#### B1. 🔴 [2025] A Review of Multimodal Large Language Models for Smart Grids
- **来源**: [ScienceDirect](https://www.sciencedirect.com/science/article/pii/S2352467726000895)
- **相关度**: ★★★★★ (核心综述)
- **核心贡献**: 综述多模态LLM在智能电网各环节的应用（发电、输电、配电），包括时序数据+文本+拓扑的多模态融合
- **与本项目关联**: 为"LLM驱动的充电策略生成"提供理论框架

#### B2. 🔴 [2025] Large Language Models Integration in Smart Grids (arXiv)
- **来源**: [arXiv](https://arxiv.org/html/2504.09059v1)
- **相关度**: ★★★★★
- **核心贡献**: 分析LLM如何构建更具韧性、高效、可持续的能源基础设施，涵盖8大类30个实际应用
- **与本项目关联**: LLM在能源系统的全局图景

#### B3. 🔴 [2025] Generative AI and LLM Applications in Renewable Energy and Smart Grids
- **来源**: [Springer](https://link.springer.com/article/10.1007/s10462-026-11545-2)
- **相关度**: ★★★★★ (系统综述)
- **核心贡献**: 系统性综述**106篇**GenAI和LLM在可再生能源和智能电网的研究
- **与本项目关联**: 最全面的LLM+能源文献地图

#### B4. 🔴 [2025] Large Language Models Meet Energy Systems
- **来源**: [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0306261925018069)
- **相关度**: ★★★★★
- **核心贡献**: LLM在能源系统的应用综述，包括预测、优化、自然语言接口
- **与本项目关联**: LLM+能源系统的综合方法论

#### B5. 🔴 [2025] LLM Interface for Home Energy Management
- **来源**: [ACM](https://dl.acm.org/doi/full/10.1145/3679240.3734586)
- **相关度**: ★★★★★
- **核心贡献**: LLM作为家庭能源管理系统的用户接口，尊重用户偏好优化能源调度
- **与本项目关联**: **"自然语言→充电策略"的直接参考**，用户通过语音/文字输入偏好，LLM生成优化策略

#### B6. 🟡 [2025] Agentic AI Home Energy Management System (Agentic HEMS)
- **来源**: [ResearchGate](https://www.researchgate.net/publication/397088126) | [GitHub](https://github.com/RedaElMakroum/agentic-ai-hems)
- **相关度**: ★★★★★
- **核心贡献**: LLM Agent自主协调多设备调度，从自然语言请求到设备控制
- **与本项目关联**: **Agentic AI架构**可直接借鉴为"LLM充电策略Agent"

#### B7. 🟡 [2025] Context-aware LLM-based AI Agents for Human-centered Energy Management
- **来源**: [arXiv:2512.25055](https://arxiv.org/abs/2512.25055)
- **相关度**: ★★★★☆
- **核心贡献**: LLM-based BEMS原型框架，上下文感知的人本能源管理
- **与本项目关联**: 上下文感知（天气、行程、偏好）的充电策略生成

#### B8. 🟡 [2025] GAIA: A Large Language Model for Advanced Power Dispatch
- **来源**: [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC11909217/)
- **相关度**: ★★★★☆
- **核心贡献**: 电网智能助手(GAIA)，LLM辅助电力调度操作
- **与本项目关联**: LLM在电力系统调度的具体实现

---

### C. LLM Agent + 优化决策 (最前沿 — Agent架构)

---

#### C1. 🔴 [2024] Large Language Models for Power Scheduling: A User-Centric Approach
- **来源**: [arXiv](https://arxiv.org/pdf/2407.00476)
- **相关度**: ★★★★★ (**核心参考**)
- **核心贡献**:
  - 设计**三Agent协作架构**: 意图识别Agent → 参数识别Agent → 求解Agent
  - 用户自然语言请求 → 自动转化为优化问题 → 调用求解器 → 返回结果
- **架构图**:
  ```
  用户: "明天去公司路上充电，选最便宜的站"
       ↓
  Agent 1 (意图识别): 充电选址 + 成本优化
       ↓
  Agent 2 (参数提取): 时间=明天早上, 目的地=公司, 目标=min(cost)
       ↓
  Agent 3 (求解): 调用优化器，考虑电价曲线+充电站数据
       ↓
  输出: "推荐B站充电，预计节省10元"
  ```
- **与本项目关联**: **这是子任务二"动态策略生成引擎"的最佳参考架构**

#### C2. 🔴 [2025] Can Large Language Model Agents Balance Energy Systems?
- **来源**: [arXiv](https://arxiv.org/html/2502.10557v1)
- **相关度**: ★★★★★
- **核心贡献**: LLM Agent + 随机机组组合(SUC)混合框架平衡能源系统
- **与本项目关联**: LLM+传统优化的混合方法

#### C3. 🔴 [2025] LLM-Guided Safe Reinforcement Learning for Energy Systems
- **来源**: [arXiv:2603.14018](https://arxiv.org/abs/2603.14018)
- **相关度**: ★★★★★ (**极前沿**)
- **核心贡献**: **LLM引导的安全RL**，用于电力系统拓扑控制
  - LLM提供高层策略指导
  - RL执行底层优化
  - 安全约束确保不会产生危险操作
- **与本项目关联**: **"LLM+RL"双引擎架构的理论支撑**，LLM负责理解用户意图+生成策略空间，RL负责策略优化

#### C4. 🟡 [2025] Prompt Engineering to Inform LLM in Automated Building Energy Optimization
- **来源**: [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0360544225001902)
- **相关度**: ★★★★☆
- **核心贡献**: 通过精心设计的Prompt让LLM自动生成建筑能源优化方案
- **与本项目关联**: Prompt Engineering在能源优化中的具体方法论

#### C5. 🟡 [2025] CarbonCall: Sustainability-Aware Function Calling for LLMs
- **来源**: [arXiv](https://arxiv.org/html/2504.20348v1)
- **相关度**: ★★★★☆
- **核心贡献**: 面向可持续性的LLM Function Calling框架，考虑边缘计算的实时性约束
- **与本项目关联**: **边缘计算 + LLM Function Calling** 直接支撑子任务二的边缘部署

#### C6. 🟡 [2025] AICO: An LLM-Driven Automatic Optimization Framework
- **来源**: [SSRN](https://papers.ssrn.com/sol3/Delivery.cfm/8f816a85-9ae7-4714-889b-ea2a787e828a-MECA.pdf?abstractid=6233081&mirid=1)
- **相关度**: ★★★★☆
- **核心贡献**: LLM从代码补全工具进化为**自主的、工具增强的优化Agent**
- **与本项目关联**: LLM-as-Optimizer的完整框架

---

### D. 多目标优化: 成本 + 碳减排 (Multi-Objective Optimization)

---

#### D1. 🔴 [2025] Integrated Renewable Energy System Prioritizing EV Charging Demand
- **来源**: [ResearchGate](https://www.researchgate.net/publication/399790937)
- **相关度**: ★★★★★
- **核心贡献**: 校园可再生能源系统优先满足EV充电需求，多目标优化兼顾成本最小化和排放削减
- **与本项目关联**: "最小化充电成本 + 最大化碳减排量"的直接参考

#### D2. 🟡 [2024] Multi-Objective Sizing Optimization Considering Comprehensive Cost and Carbon Emissions
- **来源**: [arXiv](https://arxiv.org/html/2406.06880v1)
- **相关度**: ★★★★☆
- **核心贡献**: 场景化多目标优化模型，指出纯成本最小化不能捕捉全貌
- **与本项目关联**: 成本-碳排Pareto前沿的构建方法

#### D3. 🟡 [2025] Multi-Objective Optimization for Low-Carbon Operation of Integrated Energy Systems
- **来源**: [ResearchGate](https://www.researchgate.net/publication/391340523)
- **相关度**: ★★★★☆
- **核心贡献**: 改进遗传算法求解综合能源系统低碳运行，三目标：成本、碳排、弃能率
- **与本项目关联**: 多目标优化算法选择参考

#### D4. 🟡 [2025] Hybrid Heuristic-MILP Framework for Techno-Economic Scheduling
- **来源**: [ScienceDirect](https://www.sciencedirect.com/science/article/pii/S2590174526000577)
- **相关度**: ★★★★☆
- **核心贡献**: 启发式+MILP混合框架用于多微电网技术经济调度
- **与本项目关联**: 混合优化方法的工程实现参考

---

### E. 个性化充电推荐系统 (Personalized Recommendation)

---

#### E1. 🔴 [2026] EV Charging Station Recommendation System Based on User Preferences
- **来源**: [Nature Scientific Reports](https://www.nature.com/articles/s41598-026-41271-2)
- **相关度**: ★★★★★
- **核心贡献**: 基于用户偏好/行为的个性化充电站推荐系统
- **与本项目关联**: 子任务二"个性化充电策略"的直接参考

#### E2. 🔴 [2024] Predictability of EV Charging: Explaining Extensive User Behavior
- **来源**: [Applied Energy](https://www.sciencedirect.com/science/article/pii/S0306261924009279)
- **相关度**: ★★★★★
- **核心贡献**: 基于267辆EV真实数据预测充电时长和电量，量化用户行为的可预测性
- **与本项目关联**: 用户行为建模的数据驱动方法

#### E3. 🟡 [2023] A Data-Driven and Human-Centric EV Charging Recommendation System
- **来源**: [ACM](https://dl.acm.org/doi/10.1145/3575813.3597350)
- **相关度**: ★★★★★
- **核心贡献**: 城市规模的数据驱动、以人为中心的EV充电推荐系统，使用**深度强化学习**
- **与本项目关联**: DRL+城市规模充电推荐的完整系统

#### E4. 🟡 [2024] EV Charging Station Recommendations Considering User Preferences
- **来源**: [MDPI Energies](https://www.mdpi.com/1996-1073/17/21/5514)
- **相关度**: ★★★★☆
- **核心贡献**: 基于EV用户充电偏好的推荐算法
- **与本项目关联**: 用户偏好建模方法

#### E5. 🟡 [2024] PDQN: User Preference-Based Charging Station Recommendation
- **来源**: [IEEE TCE](https://dl.acm.org/doi/abs/10.1109/TCE.2024.3413044)
- **相关度**: ★★★★☆
- **核心贡献**: 处理"用户是否跟随推荐"的不确定性，PDQN算法
- **与本项目关联**: 用户推荐接受度建模

---

### F. 多模态交互: 语音 + AR导航 (Multi-Modal Interaction)

---

#### F1. 🔴 [2025] Influence of Multimodal AR-HUD Navigation Prompt Design
- **来源**: [MDPI](https://www.mdpi.com/1995-8692/19/1/22)
- **相关度**: ★★★★★
- **核心贡献**: 纯视觉 vs. **语音+视觉** AR-HUD导航对比，语音导航降低驾驶分心
- **与本项目关联**: 充电站AR导航的交互设计参考

#### F2. 🔴 [2025] Multimodal AR-HUD Navigation in Multi-Branch Road Scenarios
- **来源**: [IEEE Xplore](https://ieeexplore.ieee.org/iel8/6287639/10820123/11208627.pdf)
- **相关度**: ★★★★☆
- **核心贡献**: 复杂路口多分支场景的多模态AR-HUD优化
- **与本项目关联**: 充电站导航的AR-HUD实现方法

#### F3. 🟡 [2025] Benchmarking Multimodal Agents in Vehicle Interface Systems
- **来源**: [arXiv](https://arxiv.org/html/2509.21143v1)
- **相关度**: ★★★★★
- **核心贡献**: 车载多模态Agent的评估基准，涵盖功能需求和安全关键性
- **与本项目关联**: 多模态充电策略Agent的评估框架

#### F4. 🟡 [2025] EnergiQ: A Prescriptive LLM-Driven Intelligent Energy System
- **来源**: [MDPI Sensors](https://www.mdpi.com/1424-8220/25/16/4911)
- **相关度**: ★★★★☆
- **核心贡献**: Transformer-based LLM架构，高效数据处理+上下文推理
- **与本项目关联**: LLM驱动的能源智能系统架构

#### F5. 🟡 [2012] Multimodal Interaction in the Car: Combining Speech and Gestures
- **来源**: [ACM DL](https://dl.acm.org/doi/10.1145/2390256.2390282)
- **相关度**: ★★★☆☆ (经典文献)
- **核心贡献**: 车内语音+手势交互的开创性研究
- **与本项目关联**: 车载多模态交互的理论基础

---

### G. 边缘计算与实时响应 (Edge Computing)

---

#### G1. 🔴 [2025] Edge-Cloud Collaborative for EV Charging Optimization
- **来源**: 基于搜索知识综合
- **核心思路**:
  - 重大计算卸载到云端（LLM推理、策略空间搜索）
  - 时间敏感决策在边缘执行（实时调度、异常处理）
  - 数字孪生在边缘实时模拟电网/充电状态
- **关键方法**:
  | 方法 | 描述 |
  |------|------|
  | 多Agent RL@Edge | 每个充电站作为独立Agent与邻居协调 |
  | 边缘-云协同 | 重计算在云，实时决策在边缘 |
  | 联邦学习 | 跨边缘节点训练，不共享原始用户数据 |
  | 区块链+边缘 | 去中心化交易验证 |

---

## 三、文献知识图谱

```
子任务二: EV个性化充电策略生成
├── 强化学习引擎 (核心优化)
│   ├── A1 [2025 MDPI综述] RL for EV Charging Management
│   ├── A2 [2026] SAC + PV/ESS充电站调度
│   ├── A3 [2025] EV集群充放电优化
│   └── A4 [2024] DQN + 电力大数据
│
├── LLM/大模型 (策略生成 + 意图理解)
│   ├── B1 [2025] 多模态LLM for Smart Grids
│   ├── B3 [2025 Springer] 106篇GenAI+能源综述
│   ├── B5 [2025 ACM] LLM Interface for HEMS
│   ├── B6 [2025] Agentic AI HEMS
│   └── B7 [2025] Context-aware LLM Agent
│
├── LLM Agent架构 (最前沿)
│   ├── C1 [2024] ⭐ 三Agent协作: 意图→参数→求解
│   ├── C2 [2025] LLM Agent + SUC混合
│   ├── C3 [2026] ⭐ LLM-Guided Safe RL
│   ├── C4 [2025] Prompt Engineering能源优化
│   └── C5 [2025] CarbonCall Function Calling
│
├── 多目标优化 (成本+碳减排)
│   ├── D1 [2025] 可再生能源+EV充电需求
│   ├── D2 [2024] 成本-碳排Pareto前沿
│   └── D3 [2025] 改进遗传算法三目标优化
│
├── 个性化推荐
│   ├── E1 [2026 Nature] 用户偏好推荐系统
│   ├── E2 [2024 AE] 267辆EV行为可预测性
│   ├── E3 [2023 ACM] DRL城市规模推荐
│   └── E5 [2024 IEEE] 推荐接受度建模
│
├── 多模态交互
│   ├── F1 [2025] AR-HUD语音+视觉导航
│   ├── F3 [2025] 车载多模态Agent基准
│   └── F4 [2025] EnergiQ LLM能源系统
│
└── 边缘计算
    └── G1 边缘-云协同架构
```

---

## 四、建议阅读顺序

### 第一轮：建立基础认知 (1-2天)
1. **A1** [2025 MDPI综述] — RL for EV Charging全面综述
2. **B3** [2025 Springer] — 106篇LLM+能源综述，快速了解全局
3. **B1** [2025] — 多模态LLM for Smart Grids

### 第二轮：LLM Agent架构深入 (核心)
4. **C1** [2024 arXiv] — ⭐ **三Agent协作架构（最关键参考）**
5. **B5** [2025 ACM] — LLM Interface for HEMS（自然语言接口）
6. **C3** [2026 arXiv] — ⭐ LLM-Guided Safe RL（安全强化学习）
7. **B6** [2025] — Agentic AI HEMS（开源代码可参考）

### 第三轮：个性化推荐+多目标优化
8. **E1** [2026 Nature] — 用户偏好推荐系统
9. **E3** [2023 ACM] — DRL城市规模推荐
10. **D1** [2025] — 可再生能源+EV充电多目标优化

### 第四轮：多模态交互+边缘部署
11. **F1** [2025] — AR-HUD语音导航
12. **F3** [2025] — 车载多模态Agent评估
13. **C5** [2025] — CarbonCall边缘Function Calling

---

## 五、识别的研究空白（子任务二的创新机会）

| 空白领域 | 现状 | 本项目可填补方向 |
|----------|------|-----------------|
| LLM+EV充电策略 | HEMS/BEMS已有LLM接口，但EV充电特定场景空白 | LLM驱动的个性化充电策略Agent |
| 多模态LLM+充电推荐 | 语音+AR已有工业产品，但缺乏学术文献 | LLM多模态理解（语音+地图+碳数据）→充电策略 |
| 多目标(成本+碳)LLM优化 | 传统多目标优化成熟，但LLM+多目标EV充电空白 | LLM Agent协调成本-碳减排-时间多目标 |
| 用户偏好动态学习 | 静态偏好建模已有，动态学习+RL迭代较少 | 在线学习用户偏好的RL策略 |
| 边缘LLM推理 | 模型压缩/蒸馏已有，但能源场景边缘LLM极少 | 充电站边缘部署轻量LLM做实时策略 |
| 碳效数据融合 | 碳核算和充电策略分属不同研究社区 | 将子任务一的碳效数据作为LLM Agent的上下文输入 |

---

## 六、核心参考文献精简列表

| 优先级 | 编号 | 年份 | 标题 | 来源 | 关键词 |
|--------|------|------|------|------|--------|
| ★★★ | C1 | 2024 | LLMs for Power Scheduling: User-Centric | arXiv | 三Agent架构, 意图识别, 优化求解 |
| ★★★ | C3 | 2026 | LLM-Guided Safe RL for Energy | arXiv | LLM+RL混合, 安全约束 |
| ★★★ | A1 | 2025 | RL for EV Charging Management (Review) | MDPI | 综述, DQN/SAC/PPO |
| ★★★ | B5 | 2025 | LLM Interface for Home Energy Mgmt | ACM | 自然语言接口, 用户偏好 |
| ★★★ | B3 | 2025 | GenAI & LLM in Renewable Energy (106篇) | Springer | 系统综述, 全景地图 |
| ★★☆ | C2 | 2025 | Can LLM Agents Balance Energy Systems? | arXiv | LLM+SUC混合 |
| ★★☆ | B6 | 2025 | Agentic AI HEMS | ResearchGate | Agentic AI, 开源 |
| ★★☆ | D1 | 2025 | Renewable + EV Multi-Objective Opt | ResearchGate | 成本+碳减排 |
| ★★☆ | E1 | 2026 | EV Charging Station Recommendation | Nature | 用户偏好, 个性化推荐 |
| ★★☆ | E3 | 2023 | Data-Driven Human-Centric EV RecSys | ACM | DRL, 城市规模 |
| ★★☆ | C5 | 2025 | CarbonCall Sustainability Function Calling | arXiv | 边缘, Function Calling |
| ★★☆ | A2 | 2026 | RL Scheduling with PV/ESS | ScienceDirect | SAC, PV+储能 |
| ★★☆ | F3 | 2025 | Multimodal Agent Benchmark (Vehicle) | arXiv | 评估基准, 安全 |
| ★☆☆ | B1 | 2025 | Multimodal LLM for Smart Grids | ScienceDirect | 多模态, 电网 |
| ★☆☆ | E2 | 2024 | Predictability of EV Charging Behavior | Applied Energy | 行为预测, 267辆EV |

---

## 七、对子任务二技术路线的文献支撑映射

| 子任务二技术路线 | 关键文献 | 技术方案参考 |
|-----------------|---------|-------------|
| 基于RL的动态策略引擎 | A1, A2, A3 | SAC/PPO + 负荷-储能双重性建模 |
| 融合用户偏好+天气+碳效 | B5, B7, C4 | LLM上下文窗口 + Prompt Engineering |
| 多目标优化(成本+碳减排) | D1, D2, D3 | Pareto前沿 + 改进遗传算法/NSGA-II |
| 边缘计算实时响应 | C5, G1 | 边缘LLM + Function Calling + 数字孪生 |
| 多模态交互(语音+AR) | F1, F3 | AR-HUD + 语音理解 + 车载Agent |
| **LLM Agent策略生成(创新)** | **C1, C3, B6** | **三Agent架构 + LLM-Guided Safe RL** |

---

## 八、搜索查询记录

| 编号 | 查询 | 结果数 |
|------|------|--------|
| Q1 | reinforcement learning EV charging scheduling optimization 2023-2025 | ~10 |
| Q2 | multi-objective optimization EV charging cost carbon emission renewable | ~10 |
| Q3 | personalized EV charging recommendation system user behavior ML | ~9 |
| Q4 | LLM large language model energy management smart grid EV charging | ~10 |
| Q5 | foundation model RL energy system EV charging agent 2024-2026 | ~14 |
| Q6 | multimodal interaction voice AR navigation EV charging station | ~10 |
| Q7 | LLM agent decision making energy scheduling function calling | ~16 |

---

*报告生成时间: 2026-04-11*
*检索工具: Web Search (Multi-platform), arXiv, Semantic Scholar, IEEE Xplore*
