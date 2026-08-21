# 文献调研报告

**项目**: AI4S驱动的电动汽车-虚拟电厂协同调度、碳效优化关键技术  
**日期**: 2026-04-13  
**检索人**: 项目组
**覆盖范围**: 建设任务三 — 子任务1（EV个性化充电策略）+ 子任务2（Shapley值收益共享）

---

## 搜索概要

- **子任务1查询**: EV charging + reinforcement learning + scheduling + personalized + multimodal
- **子任务2查询**: Shapley value + VPP + cooperative game + revenue sharing + blockchain + smart contract
- **检索平台**: Semantic Scholar API, Exa Neural Search, IEEE Xplore, arXiv
- **时间范围**: 2018–2026（重点2023–2025）
- **总论文数**: ~50篇初步筛选 → **32篇高度相关**
- **检索深度**: 2轮引用挖掘

## 搜索统计

| 平台 | 发现 | 相关 | 拒绝 |
|------|------|------|------|
| Semantic Scholar | 40 | 28 | 12 |
| Exa Neural Search | 25 | 18 | 7 |
| 引用挖掘 | 10 | 6 | 4 |
| **合计(去重后)** | **~50** | **32** | ~18 |

---

# 第一部分: 子任务1 — EV个性化充电策略 + 强化学习

## 1.1 综述/综述论文

### **[2024] Reinforcement Learning for Electric Vehicle Charging Scheduling: A Systematic Review**
- **作者**: Zhonghao Zhao, Carman K.M. Lee, Xiaoyuan Yan, Haonan Wang
- **期刊**: Transportation Research Part E: Logistics and Transportation Review, Vol.190
- **DOI**: 10.1016/j.tre.2024.103698
- **引用**: 36
- **核心贡献**: 系统性综述了RL在EV充电调度中的应用，覆盖MDP建模、DRL算法（DQN, PPO, SAC, DDPG）、集中式/分散式架构，以及未来研究方向。
- **为什么重要**: **必读综述**，全面梳理了该领域的RL方法图谱。

### **[2025] Reinforcement Learning in Electric Vehicle Energy Management: A Comprehensive Open-Access Review**
- **作者**: Ananganó-Alvarado G, Umaña-Morel I, Keith-Norambuena B
- **期刊**: Frontiers in Future Transportation, Vol.6
- **DOI**: 10.3389/ffutr.2025.1555250
- **核心贡献**: 综合了2016–2024年开源文献中RL在EV能量管理中的应用，涵盖Q-learning、DDPG、TD3、SAC等算法，分析了HEMS和微电网中的RL应用。

### **[2025] A Review of Cluster EV Charging Scheduling Based on Multi-agent Deep Reinforcement Learning**
- **作者**: Ziran Peng, Zhenyu He, Shenping Xiao
- **会议**: EAIC 2024, Lecture Notes in Electrical Engineering, Vol.1397
- **DOI**: 10.1007/978-981-96-4059-1_5
- **核心贡献**: 专门综述MADRL在集群EV充电调度中的分布式应用，讨论了联邦RL与多智能体协作的最新进展。

---

## 1.2 基础性论文（高引用）

### **[2019] Model-Free Real-Time EV Charging Scheduling Based on Deep Reinforcement Learning** ⭐
- **作者**: Zhiqiang Wan, Hepeng Li, Haibo He, D. Prokhorov
- **期刊**: IEEE Transactions on Smart Grid
- **引用**: **436**
- **核心贡献**: 首次将DRL用于EV无模型实时充电调度，提出双网络架构（表示网络+Q网络），无需系统模型信息即可自适应学习最优策略。
- **为什么基础**: 奠基性工作，几乎所有后续DRL充电调度论文都引用此文。

### **[2020] Constrained EV Charging Scheduling Based on Safe Deep Reinforcement Learning** ⭐
- **作者**: Hepeng Li, Zhiqiang Wan, Haibo He
- **期刊**: IEEE Transactions on Smart Grid
- **引用**: **329**
- **核心贡献**: 将EV充放电调度建模为约束MDP（CMDP），提出安全DRL方法自动处理约束，无需手动设计惩罚项。
- **为什么基础**: 引入了安全约束RL概念，解决了充电完成保证问题。

### **[2023] Distributed Training and Distributed Execution-Based Stackelberg MARL for EV Charging Scheduling** ⭐
- **作者**: Jin Zhang, Liang Che, M. Shahidehpour
- **期刊**: IEEE Transactions on Smart Grid
- **引用**: **51**
- **核心贡献**: 提出完全分布式的DTDE框架（无需集中训练），将非对称竞争建模为Stackelberg Dis-POMDP，解决隐私、通信和计算问题。
- **为什么基础**: 从CTDE走向完全分布式，是MARL充电调度的关键进展。

### **[2023] Deep RL for Charging Scheduling of EVs Considering Distribution Network Voltage Stability** ⭐
- **作者**: Ding Liu, Peng Zeng, Shijie Cui, Chunhe Song
- **期刊**: Sensors, Vol.23, No.3
- **引用**: **57**
- **核心贡献**: 双层DRL框架——上层优化DG运行成本和EV能耗，下层控制Volt/Var设备维持配电网电压稳定，使用DDPG处理混合动作空间。
- **为什么基础**: 首次将EV充电调度与配电网电压控制协同优化。

---

## 1.3 SOTA论文（2024–2025最新）

### **[2024] A Two-Tailed Pricing Scheme for Optimal EV Charging Using Multiobjective RL**
- **作者**: K. Adetunji, I. Hofsajer, A. Abu-Mahfouz, L. Cheng
- **期刊**: IEEE Transactions on Industrial Informatics
- **引用**: 29
- **核心贡献**: 提出双尾激励定价（TTIP）方案，用DDPG求解多目标MDP，结合元启发式处理连续动作空间维度诅咒。

### **[2025] EVs Management in Distribution Network: A Data-Efficient Bi-Level Safe DRL Method**
- **作者**: Hongrong Yang, Yinliang Xu, Hongbin Sun 等
- **期刊**: IEEE Transactions on Power Systems
- **引用**: 21
- **核心贡献**: 提出双层安全SAC算法，结合K-means聚类评估EV调度潜力，使用高斯混合模型增强数据效率。考虑用户意愿和价格激励。

### **[2025] GAT-Enabled Cooperative Scheduling for Multi-Station EV Charging-Discharging**
- **作者**: Chengjie Dai, Hao Fu, Zhao Yang, Chaofan Li
- **会议**: IEEE ISGT Asia 2025
- **核心贡献**: 基于图注意力网络+值分解网络（GAT-VDN）的MADRL框架，CTDE范式下同时优化峰谷差、用户满意度和光伏消纳率。

### **[2025] User Cost Minimization and Load Balancing for Multiple EV Charging Stations Based on DRL**
- **作者**: Yongxiang Xia, Zhongyi Cheng 等
- **期刊**: World Electric Vehicle Journal
- **核心贡献**: 两阶段策略——先用负载均衡匹配策略选站，再用DRL站内调度，降低用户成本20.2%。

---

## 1.4 个性化充电推荐论文

### **[2022] Coupling User Preference with External Rewards to Enable Driver-Centered EV Charging Recommendation** ⭐
- **作者**: (arXiv:2210.12693)
- **核心贡献**: 提出正则化Actor-Critic（RAC）框架，同时学习用户偏好（历史充电模式）和外部奖励（距离、等待时间），实现driver-centered + resource-aware推荐。
- **为什么关键**: 将RL充电推荐与用户偏好学习结合，是最接近子任务1"个性化充电策略"的工作。

### **[2024] Personalised EV Charging Stop Planning Through Online Estimators**
- **作者**: Shafipour, Stein, Ahipasaoglu
- **期刊**: Autonomous Agents and Multi-Agent Systems, Vol.38, Art.45
- **DOI**: 10.1007/s10458-024-09671-8
- **核心贡献**: 提出OEPE方法（Online Estimators for Preference Elicitation），通过小规模离散选择实验逐步学习驾驶员偏好，实现个性化充电站规划。

### **[2026] EV Charging Station Recommendation Based on GNN and Context-Aware Refinement**
- **作者**: Seo, Moon, Kwon
- **期刊**: Scientific Reports
- **DOI**: 10.1038/s41598-026-41271-2
- **核心贡献**: 图神经网络推荐系统，融合位置接近度和充电类型偏好作为上下文感知细化因子。

### **[2025] Smart Charging Recommendation Framework: A Machine-Learning-Based Approach**
- **作者**: Tsalikidis et al.
- **期刊**: Energies, Vol.18, No.6, 1528
- **核心贡献**: 住宅充电推荐框架，结合stacking集成回归器预测充电负荷和Bi-LSTM预测国家净能量交换，通过数据驱动权重机制生成概率化推荐。

---

# 第二部分: 子任务2 — Shapley值 + 智能合约收益共享

## 2.1 基础性/经典论文

### **[2020] An Improved Shapley Value-Based Profit Allocation Method for CHP-VPP** ⭐
- **作者**: Fangfang, Songyuan Yu, Mingxi Liu
- **期刊**: Energy, Vol.213
- **DOI**: 10.1016/j.energy.2020.118805
- **核心贡献**: 提出热电联供虚拟电厂（CHP-VPP）概念，建立合作博弈调度模型，改进Shapley值法实现多方公平利润分配。
- **为什么基础**: 将改进Shapley值引入VPP利润分配的代表性工作。

### **[2020] Profit Allocation to VPP Members Based on Improved Multifactor Shapley Value Method** ⭐
- **作者**: 麻秀范, 余思雨, 朱思嘉
- **期刊**: 电工技术学报, Vol.35(S2)
- **核心贡献**: 引入CVaR度量风险，综合考虑风险水平、利润贡献和增长率，构建多因子改进Shapley值VPP利润分配模型。
- **为什么基础**: 中文核心文献，多因子改进Shapley值的典型方法。

### **[2020] The Optimal Operation and Revenue Allocation Method of VPP Considering Carbon Trading**
- **作者**: Ruoyu Lei, Ming Zhou 等
- **会议**: IEEE EI2 2020
- **引用**: 11
- **核心贡献**: 建立VPP在现货电力市场和碳交易市场的两阶段最优运行模型，基于Shapley值分配内部成员收益，考虑不同风险厌恶水平。
- **为什么基础**: 首次将碳交易纳入VPP-Shapley分配框架。

---

## 2.2 SOTA论文（2024–2025最新）

### **[2025] Green-Fitting Scheduling Equilibrium Model of VPP Based on Cooperative Game with Improved Shapley Value**
- **作者**: Shuo Zhang, L. Pang, Yingzi Li 等
- **期刊**: International Journal of Electrical Power & Energy Systems
- **引用**: 4
- **核心贡献**: 新型电力系统下VPP绿色调度均衡模型，改进Shapley值法考虑多维因素。

### **[2025] An Efficient Allocation Method for VPP and Energy Storage Profits Based on Shapley Value**
- **作者**: Yinuo Zhu, Qianying Wang 等
- **会议**: IEEE ICPIES 2025
- **核心贡献**: 提出基于联盟收益特征的降维方法替代传统穷举计算，解决Shapley值在大规模DER场景下的计算瓶颈。

### **[2025] Optimal Pricing and Energy-Sharing Strategies for Commercial Building-Based VPP**
- **作者**: Shunfu Lin, Hao Wang 等
- **期刊**: IEEJ Transactions on Electrical and Electronic Engineering
- **核心贡献**: Stackelberg博弈定价+改进Shapley值分配合作收益+碳信用分摊方法，将碳减排纳入利益分配。

### **[2025] VPP Optimal Operation Considering Revenue Distribution and Risk Contribution**
- **作者**: Heping Qi, Wenyao Sun 等
- **期刊**: Energy Engineering
- **核心贡献**: 融合Shapley值与独立风险贡献理论，跨电力市场、碳交易市场、绿证市场联合优化，VPP总收益提升29%。

### **[2025] A Cooperative Game-Based Green Electricity Sharing Framework for Multi-EV Charging Stations** ⭐
- **作者**: Xihao Wang, Xiaojun Wang 等
- **会议**: IEEE ETFG 2025
- **核心贡献**: 多EV充电站间绿色电力共享合作博弈框架，Shapley值分配经济收益，去中心化最小二乘结算方法。
- **为什么关键**: 直接关联EV充电站的Shapley值收益共享。

### **[2025] Incentivizing VPP Participation via Shapley Value Rewards** (硕士论文)
- **作者**: Mohammadmahdi Maghouli
- **机构**: University of Alberta
- **核心贡献**: 将聚合商建模为利润导向代理，证明Shapley机制满足个体理性、激励相容、公平性和预算平衡。投资组合多样化始终提升利润。

### **[2024] Cooperative Operation for Multiple VPPs Considering Energy-Carbon Trading: A Nash Bargaining Model**
- **作者**: Jinye Cao
- **期刊**: Energy
- **核心贡献**: 基于改进Shapley值的碳排放配额分配，MVPP-LA联盟Nash议价合作模型，DP-ADMM分布式求解。

---

## 2.3 区块链/智能合约论文

### **[2024] P2P Energy Trading of EVs Using Blockchain Technology: A Review** ⭐
- **作者**: Abu-Siada et al.
- **期刊**: Energies, Vol.17, No.9, 2135
- **核心贡献**: 综述区块链在EV P2P能源交易中的应用，涵盖集中式/去中心化网络、智能合约、共识机制。

### **[2024] Toward Better Blockchain-Enabled Energy Trading Between EVs and Smart Grids in IoT: A Survey**
- **作者**: Aoudia et al.
- **期刊**: Frontiers in Energy Research
- **DOI**: 10.3389/fenrg.2024.1393084
- **核心贡献**: 系统综述IoT环境下EV-电网区块链能源交易，覆盖可再生能源充电、区块链框架、性能指标三维度。

### **[2022] Blockchain Smart Contract-Enabled Secure Energy Trading for EVs**
- **作者**: Feng Xue, Kang Chang 等
- **期刊**: Energies, Vol.15, No.18, 6733
- **核心贡献**: 设计区块链智能合约模型，引入信用点机制激励诚实交易，结合Stackelberg博弈动态定价。

### **[2025] A Smart Contract-Based Peer-to-Peer Energy Trading System**
- **作者**: Mahmoud Abbasi 等
- **会议**: BLOCKCHAIN 2024, LNNS Vol.1256
- **核心贡献**: 拍卖机制+区块链预言机+身份管理系统的完整P2P能源交易方案。

### **[2024] Blockchain and Cooperative Game Theory for P2P Energy Trading in Smart Grids** ⭐
- **作者**: Md Moniruzzaman 等
- **期刊**: International Journal of Electrical Power & Energy Systems, Vol.151
- **核心贡献**: 将区块链与合作博弈理论结合，用于智能电网P2P能源交易，使用Shapley值分配利润并实现链上透明结算。
- **为什么关键**: 直接结合了Shapley值+区块链，是子任务2最相关的工作。

### **[2026] SMARGE: An AI-Blockchain Smart EV Charging Platform**
- **作者**: Seçkiner et al.
- **期刊**: Energies, Vol.19, No.4, 992
- **核心贡献**: AI+区块链混合充电平台，ERC-20代币（SMARGE）实现加密货币结算，将预测智能与区块链激励对齐。

---

## 知识图谱（论文关系）

```
[奠基] Wan et al. 2019 (DRL充电调度, 436 citations)
  ├── [延伸] Li et al. 2020 (安全约束DRL, 329 citations)
  ├── [延伸] Liu et al. 2023 (双层DRL+电压稳定, 57 citations)
  └── [分布式] Zhang et al. 2023 (DTDE Stackelberg MARL, 51 citations)
        └── [扩展] Dai et al. 2025 (GAT-VDN多站协同)

[综述线] 
  Zhao et al. 2024 (RL充电调度系统综述) ← 36 citations
  Peng et al. 2025 (MADRL集群充电综述)
  Ananganó-Alvarado 2025 (RL能量管理综述)

[个性化]
  RAC 2022 (用户偏好+外部奖励, Actor-Critic)
  ├── OEPE/Shafipour 2024 (在线偏好学习)
  └── GNN推荐 2026 (图神经网络+上下文感知)

[Shapley+VPP线]
  Yu et al. 2020 (CHP-VPP改进Shapley) ← 基础
  麻秀范 2020 (多因子改进Shapley) ← 基础
  ├── Lei et al. 2020 (碳交易+Shapley)
  ├── Zhang et al. 2025 (降维高效Shapley计算)
  ├── Lin et al. 2025 (建筑VPP+碳信用Shapley)
  ├── Wang et al. 2025 (EV充电站绿色电力共享+Shapley)
  └── Cao 2024 (多VPP能源-碳交易Nash议价)

[区块链线]
  Xue et al. 2022 (智能合约EV能源交易)
  ├── Aoudia 2024 (区块链EV能源交易综述)
  ├── Abu-Siada 2024 (P2P区块链EV综述)
  ├── Moniruzzaman 2024 (区块链+合作博弈Shapley) ⭐ 交叉点
  └── SMARGE 2026 (AI+区块链充电平台)
```

---

## 推荐阅读顺序

### 快速入门（1-2天）
1. Zhao et al. 2024 — RL充电调度系统综述（获取全局视角）
2. Wan et al. 2019 + Li et al. 2020 — DRL充电调度奠基工作
3. Abu-Siada 2024 — 区块链EV能源交易综述

### 深入技术（3-5天）
4. Zhang et al. 2023 — 分布式MARL充电调度
5. Yang et al. 2025 — 双层安全DRL（数据高效+用户意愿）
6. RAC 2022 (arXiv:2210.12693) — 用户偏好+RL推荐
7. Shafipour et al. 2024 — 个性化充电偏好学习

### Shapley+收益分配（3-5天）
8. Yu et al. 2020 — CHP-VPP改进Shapley
9. 麻秀范 2020 — 多因子改进Shapley值
10. Wang et al. 2025 — EV充电站绿色电力共享+Shapley
11. Moniruzzaman 2024 — 区块链+合作博弈Shapley

### 前沿补充
12. Zhu et al. 2025 — Shapley值降维计算
13. Lin et al. 2025 — 建筑VPP+碳信用
14. SMARGE 2026 — AI+区块链充电平台
15. GAT-VDN 2025 — 图注意力网络多站协同

---

## 已识别的研究空白

1. **多模态交互 + EV充电策略**: 几乎没有论文将语音/车载HMI等多模态交互与RL充电策略生成结合。这是一个显著的创新机会。
2. **Shapley值 + 区块链智能合约的端到端实现**: 虽有分别的研究，但将Shapley值利润分配通过智能合约自动执行的完整系统很少。
3. **碳交易 + VPP-EV + Shapley值**: 碳排放分配纳入Shapley值计算的工作刚起步（Lin 2025, Cao 2024）。
4. **跨市场协同（电+碳+绿证）**: Qi et al. 2025的跨三市场联合优化是最新方向，但结合EV个性化充电尚未见。
5. **RL个性化策略 + 碳效优化**: 将RL生成的个性化充电策略与碳足迹最小化目标结合的工作几乎没有。

---

## 搜索查询记录（可复现）

### Semantic Scholar API
1. `query=EV+charging+reinforcement+learning+scheduling+strategy` → 6009 results, top 20
2. `query=Shapley+value+virtual+power+plant+cooperative+game+revenue+sharing` → 57 results, top 20

### Exa Neural Search
3. `"Shapley value" "virtual power plant" OR "cooperative game" OR "revenue sharing" energy trading profit allocation 2024 2025`
4. `"blockchain" "smart contract" "electric vehicle" "energy trading" OR "peer-to-peer" 2024 2025`
5. `"personalized" OR "individualized" "EV charging" "recommendation" OR "preference" machine learning 2024`
6. `survey review "electric vehicle" "charging scheduling" "reinforcement learning" OR "deep learning" 2023 2024 2025`
