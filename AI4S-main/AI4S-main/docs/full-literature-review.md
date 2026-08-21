# VPP-EV碳效可信计算系统 — 全量文献调研汇编

**项目**: AI4S驱动的电动汽车-虚拟电厂协同调度、碳效优化关键技术
**建设任务三**: 基于碳效可信计算的个性化充电策略推送与跨市场收益共享引擎
**日期**: 2026-04-13
**覆盖范围**: 三个子任务的全链路文献调研
**检索平台**: Semantic Scholar API, Exa Neural Search, Web Search, IEEE Xplore, arXiv
**时间范围**: 2018–2026（重点2023–2025）
**论文总量**: ~75篇初筛 → **50篇高度相关** → 本报告收录47篇

---

## 搜索统计

| 平台 | 发现 | 相关 | 拒绝 |
|------|------|------|------|
| Semantic Scholar | 40 | 28 | 12 |
| Exa Neural Search | 25 | 18 | 7 |
| Web Search (LCA专项) | 32 | 25 | 7 |
| 引用挖掘 | 10 | 6 | 4 |
| **合计(去重后)** | **~75** | **50** | ~25 |

---

# 第一部分: 子任务一 — VPP-EV全链路碳效可信追溯

## A. EV充电生命周期评价 (LCA)

### [1] A Comparative Life Cycle Assessment of Carbon Emissions for Battery Electric Vehicle Types
- **作者**: Zhu Y, Yan X, et al.
- **年份**: 2026
- **期刊**: Energies, 19(2), 377
- **DOI**: 10.3390/en19020377
- **核心内容**: 三种BEV类型的cradle-to-grave LCA，总排放25-31 t CO2-eq/150,000 km。材料生产和电池制造主导上游影响。电网脱碳可降低生命周期排放约30%，电池回收进一步降低15-18%。LFP电池占2023年中国市场76.3%。
- **与项目的关联**: 提供中国本土化LCA参数、LFP电池数据、cradle-to-grave框架。

### [2] Life Cycle Assessment of Electric and Gasoline Vehicles Considering Grid Differences and Cold Climate in China
- **作者**: (Scientific Reports研究团队)
- **年份**: 2026
- **期刊**: Scientific Reports (Nature)
- **DOI**: 10.1038/s41598-026-38471-1
- **核心内容**: 针对中国不同区域和季节的LCA。**寒冷地区冬季充电效率降至59%**，季节排放差异高达70%。使用Ecoinvent v3.9.1配合省级电网数据，采用国家电网六大区域模型。
- **与项目的关联**: 直接建模了中国电网区域、温度依赖效率、季节变化——对上海系统至关重要。证明电池内阻的温度校正不可或缺。

### [3] Life-Cycle GHG Emissions from Passenger Cars in the European Union
- **作者**: ICCT Research Team
- **年份**: 2025
- **期刊**: ICCT Report
- **URL**: https://theicct.org/wp-content/uploads/2025/07/ID-392-report_final.pdf
- **核心内容**: BEV比ICEV全生命周期减排73%。包含输配电损耗、充电效率损耗、电池耐久性数据（3,000-5,000等效完整循环）。提供发电基础设施排放数据。
- **与项目的关联**: 金标准LCA方法论参考；项目的电网损耗、充电效率、电池循环寿命处理方式与其对齐。

### [4] Context Matters: Life-Cycle Emissions and Policy Implications of Electric Vehicle Technologies
- **作者**: Alwosheel A, et al.
- **年份**: 2025
- **期刊**: Energy (Elsevier)
- **核心内容**: 遵循ISO 14040/14044的时序化LCA。BEV排放因充电时段和季节不同，差异达45%。动态LCA方法显示BEV排放在不同时间段和电力结构下变化显著。
- **与项目的关联**: 提供了ISO 14040/14044对齐的时序LCA框架，证明了时间分辨排放因子对EV充电的重要性。

### [5] Carbon Footprint of Electric Vehicles — Review of Methodologies and Determinants
- **作者**: Burchart D, Przytula I
- **年份**: 2024
- **期刊**: Energies, 17(22), 5667
- **DOI**: 10.3390/en17225667
- **核心内容**: EV碳足迹方法论的系统性综述。**充电阶段是BEV碳足迹最大的影响因素**，直接取决于能源结构。综述了well-to-wheel vs 全生命周期方法。
- **与项目的关联**: 涵盖ISO 14040/14044和GHG Protocol等关键标准的全面方法论综述。

### [6] Aligning Vehicle Electrification with Power Sector Transitions: Life Cycle Insights Across Diverse Grids
- **作者**: (npj Sustainable Mobility and Transport团队)
- **年份**: 2026
- **DOI**: 10.1038/s44333-025-00076-y
- **核心内容**: **中国电网2022年~663 gCO2e/kWh**，预测2022-2035平均~447 gCO2e/kWh。BEV排放每降低100 gCO2e/kWh的电网强度，减少22-30 gCO2e/vkm。五个地区的时序LCA框架。
- **与项目的关联**: 提供中国电网强度预测和电网CI对BEV排放的弹性系数，可验证模型输出。

### [7] Dynamic LCA of Electric Vehicles' Use Phase: A Python-Based Approach Using Real-World Data
- **作者**: Innocenti E, et al.
- **年份**: 2026
- **期刊**: Engineering Proceedings, 131(1), 26
- **DOI**: 10.3390/engproc2026131026
- **核心内容**: 基于Python的动态LCA框架，使用真实数据。动态电网结构相比静态数据库降低33%的气候影响。小时级电网结构从接近零（光伏峰值）到0.30-0.33 kg CO2-eq/kWh（晚高峰）不等。
- **与项目的关联**: 与本系统最接近的现有工作——基于Python、小时级分辨率、动态碳强度。可作为方法对比的标杆。

---

## B. 动态碳强度建模

### [8] Quantifying Weather's Share in Dynamic Grid Emission Factors via SHAP: A Multi-Timescale Attribution Framework
- **作者**: Zhang Z, et al.
- **年份**: 2025
- **期刊**: Processes, 13(11), 3393
- **DOI**: 10.3390/pr13113393
- **核心内容**: ML框架量化天气对动态碳强度的影响，使用中国南方电网数据（2024.8-2025.2）。**天气变量解释21.64%的小时级碳强度变化**。气温和太阳辐射是最主要的天气驱动因子。
- **与项目的关联**: 直接验证了使用天气数据估算动态碳强度的方法。提供了天气-碳强度非线性关系的定量证据。是创新点1（SHAP解释的ML碳强度预测）的核心文献。

### [9] Dynamic Tracking of Life Cycle Carbon Emissions in Power Grids Based on a Flow Network Model
- **作者**: (Scientific Reports团队)
- **年份**: 2025
- **期刊**: Scientific Reports
- **DOI**: 10.1038/s41598-025-08053-8
- **核心内容**: 基于潮流网络的碳排动态追踪模型，包含输电损耗。负荷和输电线路的排放因子随可再生能源发电波动显著变化。靠近可再生能源的负荷响应强，远离的响应弱。
- **与项目的关联**: 为将碳排放归因到单个充电会话（含输电损耗碳核算）提供了理论基础。是创新点4（碳流追踪）的核心文献。

### [10] Increasing Temporal Resolution in Greenhouse Gas Accounting of Electricity Consumption
- **作者**: (IJLCA研究团队)
- **年份**: 2023
- **期刊**: The International Journal of Life Cycle Assessment
- **DOI**: 10.1007/s11367-023-02240-3
- **核心内容**: 归因LCA框架下高达15分钟分辨率的时序化温室气体排放因子。德国消费结构EF从499(2017)降至377 g CO2e/kWh(2020)。15分钟变异性增加12%。将EF按阶段分解：净发电、抽水蓄能消费、净消费、终端供应。
- **与项目的关联**: 为系统使用的小时级碳归因计算提供了方法论模板。

### [11] Hourly Attributional Prospective Life Cycle Assessment of the Italian Electricity Grid
- **作者**: Famiglietti J, et al.
- **年份**: 2026
- **期刊**: Sustainability (MDPI)
- **DOI**: 10.3390/su18031506
- **核心内容**: 从成本优化能源模型和ecoinvent v3.11数据库导出小时级排放因子。气候变化影响从255 gCO2e/kWhe降至2024-2040年的141-100 gCO2e/kWhe。证明年均值不足以反映真实情况，小时分辨率揭示显著日内和季节变化。
- **与项目的关联**: 按电源类型分别计算小时级排放因子的标准方法模板，证明动态（非静态）排放因子的必要性。

### [12] Calculation of Time- and Area-Specific Electric Carbon Factor and Its Application in Product Carbon Footprint Accounting
- **作者**: Lu X, et al.
- **年份**: 2025
- **期刊**: 战略与工程研究 (中国工程院), 27(5): 93-102
- **DOI**: 10.15302/J-SSCAE-2025.06.026
- **核心内容**: 以江苏省为案例（属华东电网，与上海相同电网）。展示了碳排放因子的时空变化，包括季节性变化和日内差异。分析了地级市的分布特征。
- **与项目的关联**: 直接关联上海/华东电网背景。提供了中国省级时空排放因子方法论。

---

## C. 平均排放因子 vs 边际排放因子

### [13] Cascading Marginal Emissions Signals for Green Charging with Growing Electric Vehicle Adoption
- **作者**: Martin S, Powell S, Rajagopal R
- **年份**: 2025
- **期刊**: Nature Communications, 16:10150
- **DOI**: 10.1038/s41467-025-64979-7
- **核心内容**: 当管理EV超过50万辆时，现有MEF方法失效，在150万辆以上可能无意中增加排放。提出级联MEF策略，在多种电网情景下减少10-28%的额外排放。AEF和MEF在大规模下都有关键失效模式。
- **与项目的关联**: 对理解VPP系统中何时使用AEF/MEF至关重要，尤其随着EV规模扩大。

### [14] Are EVs Cleaner Than We Think? Evaluating Consequential Greenhouse Gas Emissions from EV Charging
- **作者**: Bhandarkar R, et al. (Princeton)
- **年份**: 2025
- **期刊**: arXiv preprint, 2504.17632
- **核心内容**: 短期边际排放率显著低估了EV普及带来的减排效果。平均排放率可能高估或低估影响。长期边际排放给出最准确的结果。灵活的充电时间选择大幅降低排放强度。
- **与项目的关联**: 为LCA模型选择排放因子类型提供框架，支持归因LCA使用平均排放因子。

### [15] Prospective Dynamic Average and Marginal Electricity Emission Factors for Germany
- **作者**: (Energy, Sustainability and Society团队)
- **年份**: 2026
- **DOI**: 10.1186/s13705-026-00562-2
- **核心内容**: 德国小时级AEF和MEF对比。边际排放因子始终高于平均排放因子。储能表示强烈影响时变电力排放因子。储能承载时变充电影响对准确性至关重要。
- **与项目的关联**: 为EV充电归因LCA选择AEF提供方法论依据。

### [16] Ensuring Greenhouse Gas Reductions from Electric Vehicles
- **作者**: Singh M, Yuksel T, Michalek J, Azevedo I
- **年份**: 2024
- **期刊**: Scientific Reports, 14:1639
- **DOI**: 10.1038/s41598-024-51697-1
- **核心内容**: 提出"关键排放因子"指标——BEV达到与高效混动生命周期持平时的电网碳强度。同时使用consequential（边际）和attributional（平均）方法。美国县级分析。
- **与项目的关联**: 为项目煤电基准对比(798 g/kWh)提供框架，验证了与化石基准对比的方法。

---

## D. 中国电网碳排放因子

### [17] Research on Carbon Emission Factors of Regional and Provincial Power Grids from 2005 to 2021
- **作者**: Wei XK, et al.
- **年份**: 2024
- **期刊**: 气候变化研究, 20(3): 337-350
- **DOI**: 10.12006/j.issn.1673-1719.2023.276
- **核心内容**: 使用发改委方法计算2005-2021年区域和省级电网碳排放因子。显示长期下降趋势。提供华东电网相关因子。
- **与项目的关联**: 直接提供华东电网（含上海）历史排放因子数据。

### [18] Electricity Carbon Accounting Framework for China's Regional Power Grids: A Case Study of the Southern Power Grid
- **作者**: Huang Y, et al.
- **年份**: 2024
- **期刊**: Frontiers in Energy Research, 12:1479316
- **DOI**: 10.3389/fenrg.2024.1479316
- **核心内容**: 整合Scope 1和Scope 2的碳核算框架，包含电网内部能量流。使用单位电力标准煤耗和排放因子（煤2.66 tCO2/tce）。调整后国家电网碳强度0.5810 tCO2/MWh。
- **与项目的关联**: 中国电网碳核算方法论框架。

### [19] Impacts of Dynamic Province-Level Power-Grid CO2 Emission Factor on Regional Carbon-Peaking Pathways
- **作者**: Jia M, et al.
- **年份**: 2024
- **期刊**: 战略与工程研究, 26(4): 121-133
- **DOI**: 10.15302/J-SSCAE-2024.04.007
- **核心内容**: **上海和浙江的间接排放（电力消费）占比最大**。动态省级因子相比国家级静态因子可显著改变达峰年份预测。
- **与项目的关联**: 确认了对上海使用动态、位置特定排放因子的必要性。

### [20] Carbon Emission Factors of Power Grid of Provinces in East China
- **年份**: 2025
- **期刊**: Scientific Reports (Nature) 补充数据
- **URL**: https://www.nature.com/articles/s41598-025-90834-2/tables/2
- **核心数据**:
  - 上海: 0.7934 kgCO2/kWh
  - 江苏: 0.7356 kgCO2/kWh
  - 浙江: 0.6822 kgCO2/kWh
  - 安徽: 0.7913 kgCO2/kWh
  - 福建: 0.5439 kgCO2/kWh
- **与项目的关联**: 最新的上海电网排放因子数据，可直接用于验证模型基线。

### [21] Heterogeneity of Grid Emission Factor Accounting in China
- **作者**: Dong HC, et al.
- **年份**: 2024
- **期刊**: E3S Web of Conferences, 580: 02008
- **DOI**: 10.1051/e3sconf/202458002008
- **核心内容**: 时间分辨率、空间分辨率和能源分配分别导致5.01%、20.59%和4.38%的排放因子差异。为Scope 2温室气体核算提供指导。
- **与项目的关联**: 量化了排放因子计算的不确定性来源，支持小时级时间分辨率的选择。

---

## E. 电池制造碳排放与摊销

### [22] Carbon Footprint Distributions of Lithium-Ion Batteries and Their Materials
- **作者**: Peiseler L, et al.
- **年份**: 2024
- **期刊**: Nature Communications
- **DOI**: 10.1038/s41467-024-54634-y
- **核心内容**:
  - NMC811电池: 59, 74, 115 kgCO2/kWh（第5, 50, 95百分位）
  - **LFP电池: 54, 62, 69 kgCO2/kWh**
  - 材料来源对碳足迹影响大于生产地点
  - 镍和锂是方差的最大贡献者
- **与项目的关联**: 为摊销模型提供电池制造碳强度分布数据。LFP数据直接适用于中国市场（76.3%份额）。当前代码使用90 kgCO2/kWh偏高，应调整为LFP的62 kgCO2/kWh。

### [23] Meta-Analysis of Life Cycle Assessments for Li-Ion Batteries Production Emissions
- **作者**: (IJLCA研究团队)
- **年份**: 2025
- **期刊**: The International Journal of Life Cycle Assessment
- **DOI**: 10.1007/s11367-025-02541-9
- **核心内容**: 电池GWP中位数17.63 kg CO2-eq/kg（标准差7.34）。中国: 17.33 kg CO2-eq/kg。使用生产量和电网碳强度的多元线性回归解释排放(R² = 0.6034)。
- **与项目的关联**: 提供中国电池制造排放的统计鲁棒参数，证明电网碳强度与电池生产排放的关联。

### [24] Cradle-to-Gate Carbon Footprint of Lithium-Ion Batteries Across 26 Chinese Provinces
- **作者**: Kallitsis E, et al. (Chalmers University)
- **年份**: 2024
- **期刊**: 研究报告 (Chalmers)
- **核心内容**: 碳足迹中位数0.1到69.5 kg CO2-eq/kWh，取决于生产地点。煤电比例高的省份碳足迹最高。全球电池产业碳足迹预计达0.5-1.0 Gt CO2-eq/年。
- **与项目的关联**: 中国省级电池制造碳数据，可细化摊销计算。

---

## F. 风电功率曲线与气象-发电建模

### [25] A Parametric Model for Wind Turbine Power Curves Incorporating Environmental Conditions
- **作者**: Saint-Drenan YM, et al.
- **年份**: 2020
- **期刊**: Renewable Energy, 157: 754-768
- **DOI**: 10.1016/j.renene.2020.04.123
- **核心内容**: 开源参数化模型，从有限参数（额定功率、转子直径）生成风机功率曲线。纳入切入风速、切出风速、额定风速、空气密度、湍流强度和风剪切。对91条厂商功率曲线验证。
- **与项目的关联**: 为项目风电模型（切入3m/s、额定12m/s、切出25m/s）提供理论基础，但指出还应考虑空气密度和湍流。

### [26] A Database of Hourly Wind Speed and Modeled Generation for US Wind Plants (PLUSWIND)
- **作者**: (Scientific Data团队)
- **年份**: 2023
- **期刊**: Scientific Data
- **DOI**: 10.1038/s41597-023-02804-w
- **核心内容**: 风电功率曲线方法论文档：切入~3 m/s，额定9-13 m/s，切出~25 m/s。切入到额定之间功率呈S曲线。年均风速通常落在曲线部分。
- **与项目的关联**: 验证了风电功率曲线参数和风速-功率立方关系。

### [27] Assessing Renewable Wind and Solar Energy Yield with Gridded Climate Datasets
- **年份**: 2026
- **期刊**: npj Climate Action
- **核心内容**: 将网格化气象数据（再分析、卫星）转换为可再生能源发电的综合综述。覆盖ERA5、MERRA-2和NASA POWER数据集。**卫星辐照数据在云变异性表现上优于再分析数据**。
- **与项目的关联**: 验证了使用NASA POWER卫星数据估算风电和光伏发电的合理性。

---

## G. VPP碳追踪与EV-VPP集成

### [28] Carbon-Billed Future for Virtual Power Plants: A Comprehensive Review
- **作者**: PolyU研究团队 (香港)
- **年份**: 2025
- **期刊**: Renewable and Sustainable Energy Reviews, 217: 115719
- **DOI**: 10.1016/j.rser.2025.115719
- **核心内容**: 综述VPP运营中的碳流建模方法。分析电力-碳市场通过VPP的集成。强调需要统一的碳核算机制和电力-碳协调调度方法。
- **与项目的关联**: 提供VPP碳核算框架的整体背景，识别了项目研究填补的空白。

### [29] Operation Strategy of Multi-VPPs Participating in Joint Electricity-Carbon Market Based on Carbon Emission Theory
- **作者**: Hu W, et al.
- **年份**: 2025
- **期刊**: Energies, 18(11): 2820
- **DOI**: 10.3390/en18112820
- **核心内容**: VPP预调度减少31.3%碳排放。碳交易成本集成到VPP优化中。基于山西省示范项目。使用煤电机组碳排放因子alpha_c0。
- **与项目的关联**: 中国VPP碳排放核算方法论，含实际调度集成案例。

### [30] Optimization Strategy for Aggregating Electric Vehicles Through VPP to Participate in the Carbon Market
- **年份**: 2023
- **期刊**: 电力工程技术, 42(4): 13-22
- **DOI**: 10.12158/j.2096-3203.2023.04.002
- **核心内容**: VPP将EV聚合为可控负荷和储能参与碳认证和减排市场。分析VPP中不同聚合资源的碳排放特征。通过碳市场参与增加VPP收益。
- **与项目的关联**: 直接涉及EV-VPP-碳市场集成。

---

## H. 电网传输损耗与充电基础设施LCA

### [31] Life Cycle Assessment of the Transmission Network in Great Britain
- **作者**: Harrison GPH, et al.
- **年份**: 2010
- **期刊**: Energy Policy, 38(7): 3622-3631
- **DOI**: 10.1016/j.enpol.2010.02.039
- **核心内容**: 输电网排放~11 gCO2-eq/kWh传输电量。运营排放占96%，其中输电损耗占85%。SF6开关设备排放显著。传输能量是建设/运营消耗的19倍。
- **与项目的关联**: 为grid_loss参数(3-6%)提供实证基础，确认传输损耗是重要碳贡献源。

### [32] Life Cycle Assessment of EV Charging Infrastructure
- **年份**: 2024
- **期刊**: 研究报告 (Quebec/Canada)
- **URL**: https://www.lab-recherche-environnement.org/wp-content/uploads/rapport-ami-ve-volet-2.pdf
- **核心内容**: 充电桩交付1 kWh的碳足迹: Level 1 = 5.60E-04 gCO2e/kWh, Level 2 = 1.91E-03, Level 3 = 3.18E-03。遵循ISO 14040/14044。假设90%电池效率和28,000 kWh终身吞吐量。
- **与项目的关联**: 按ISO 14040/14044提供充电桩级LCA数据，验证充电效率参数(0.90-0.96)。

---

# 第二部分: 子任务二 — EV个性化充电策略 + 强化学习

## I. 综述论文

### [33] Reinforcement Learning for Electric Vehicle Charging Scheduling: A Systematic Review
- **作者**: Zhao ZH, Lee CKM, Yan XY, Wang HN
- **年份**: 2024
- **期刊**: Transportation Research Part E, Vol.190
- **DOI**: 10.1016/j.tre.2024.103698
- **引用**: 36
- **核心内容**: 系统性综述RL在EV充电调度中的应用，覆盖MDP建模、DRL算法(DQN, PPO, SAC, DDPG)、集中式/分散式架构。
- **与项目的关联**: **必读综述**，全面梳理RL充电调度方法图谱。

### [34] Reinforcement Learning in Electric Vehicle Energy Management: A Comprehensive Open-Access Review
- **作者**: Ananganó-Alvarado G, Umaña-Morel I, Keith-Norambuena B
- **年份**: 2025
- **期刊**: Frontiers in Future Transportation, Vol.6
- **DOI**: 10.3389/ffutr.2025.1555250
- **核心内容**: 综合2016-2024年RL在EV能量管理中的应用，涵盖Q-learning、DDPG、TD3、SAC等算法。

### [35] A Review of Cluster EV Charging Scheduling Based on Multi-agent Deep Reinforcement Learning
- **作者**: Peng ZR, He ZY, Xiao SP
- **年份**: 2025
- **会议**: EAIC 2024, LNEE Vol.1397
- **DOI**: 10.1007/978-981-96-4059-1_5
- **核心内容**: 专门综述MADRL在集群EV充电调度中的分布式应用，讨论联邦RL与多智能体协作。

---

## J. 奠基性论文（高引用）

### [36] Model-Free Real-Time EV Charging Scheduling Based on Deep Reinforcement Learning
- **作者**: Wan ZQ, Li HP, He HB, Prokhorov D
- **年份**: 2019
- **期刊**: IEEE Transactions on Smart Grid
- **引用**: **436**
- **核心内容**: 首次将DRL用于EV无模型实时充电调度，提出双网络架构（表示网络+Q网络），无需系统模型信息即可自适应学习最优策略。
- **与项目的关联**: 奠基性工作，几乎所有后续DRL充电调度论文都引用此文。

### [37] Constrained EV Charging Scheduling Based on Safe Deep Reinforcement Learning
- **作者**: Li HP, Wan ZQ, He HB
- **年份**: 2020
- **期刊**: IEEE Transactions on Smart Grid
- **引用**: **329**
- **核心内容**: 将EV充放电调度建模为约束MDP(CMDP)，提出安全DRL方法自动处理约束，无需手动设计惩罚项。
- **与项目的关联**: 引入安全约束RL概念，解决充电完成保证问题。

### [38] Distributed Training and Distributed Execution-Based Stackelberg MARL for EV Charging Scheduling
- **作者**: Zhang J, Che L, Shahidehpour M
- **年份**: 2023
- **期刊**: IEEE Transactions on Smart Grid
- **引用**: **51**
- **核心内容**: 完全分布式DTDE框架（无需集中训练），将非对称竞争建模为Stackelberg Dis-POMDP，解决隐私、通信和计算问题。
- **与项目的关联**: 从CTDE走向完全分布式的关键进展。

### [39] Deep RL for Charging Scheduling of EVs Considering Distribution Network Voltage Stability
- **作者**: Liu D, Zeng P, Cui SJ, Song CH
- **年份**: 2023
- **期刊**: Sensors, Vol.23, No.3
- **引用**: **57**
- **核心内容**: 双层DRL框架——上层优化DG运行成本和EV能耗，下层控制Volt/Var设备维持配电网电压稳定，使用DDPG处理混合动作空间。
- **与项目的关联**: 首次将EV充电调度与配电网电压控制协同优化。

---

## K. SOTA论文（2024-2025）

### [40] A Two-Tailed Pricing Scheme for Optimal EV Charging Using Multiobjective RL
- **作者**: Adetunji K, Hofsajer I, Abu-Mahfouz A, Cheng L
- **年份**: 2024
- **期刊**: IEEE Transactions on Industrial Informatics
- **引用**: 29
- **核心内容**: 双尾激励定价(TTIP)方案，用DDPG求解多目标MDP，结合元启发式处理连续动作空间维度诅咒。

### [41] EVs Management in Distribution Network: A Data-Efficient Bi-Level Safe DRL Method
- **作者**: Yang HR, Xu YL, Sun HB, et al.
- **年份**: 2025
- **期刊**: IEEE Transactions on Power Systems
- **引用**: 21
- **核心内容**: 双层安全SAC算法，结合K-means聚类评估EV调度潜力，使用高斯混合模型增强数据效率。考虑用户意愿和价格激励。

### [42] GAT-Enabled Cooperative Scheduling for Multi-Station EV Charging-Discharging
- **作者**: Dai CJ, Fu H, Yang Z, Li CF
- **年份**: 2025
- **会议**: IEEE ISGT Asia 2025
- **核心内容**: 基于图注意力网络+值分解网络(GAT-VDN)的MADRL框架，CTDE范式下同时优化峰谷差、用户满意度和光伏消纳率。

### [43] User Cost Minimization and Load Balancing for Multiple EV Charging Stations Based on DRL
- **作者**: Xia YX, Cheng ZY, et al.
- **年份**: 2025
- **期刊**: World Electric Vehicle Journal
- **核心内容**: 两阶段策略——先用负载均衡匹配策略选站，再用DRL站内调度，降低用户成本20.2%。

---

## L. 个性化充电推荐

### [44] Coupling User Preference with External Rewards to Enable Driver-Centered EV Charging Recommendation
- **年份**: 2022
- **来源**: arXiv:2210.12693
- **核心内容**: 提出正则化Actor-Critic(RAC)框架，同时学习用户偏好（历史充电模式）和外部奖励（距离、等待时间），实现driver-centered + resource-aware推荐。
- **与项目的关联**: 将RL充电推荐与用户偏好学习结合，是最接近子任务二"个性化充电策略"的工作。

### [45] Personalised EV Charging Stop Planning Through Online Estimators
- **作者**: Shafipour, Stein, Ahipasaoglu
- **年份**: 2024
- **期刊**: Autonomous Agents and Multi-Agent Systems, Vol.38, Art.45
- **DOI**: 10.1007/s10458-024-09671-8
- **核心内容**: OEPE方法（在线偏好估计器），通过小规模离散选择实验逐步学习驾驶员偏好，实现个性化充电站规划。

### [46] EV Charging Station Recommendation Based on GNN and Context-Aware Refinement
- **作者**: Seo, Moon, Kwon
- **年份**: 2026
- **期刊**: Scientific Reports
- **DOI**: 10.1038/s41598-026-41271-2
- **核心内容**: 图神经网络推荐系统，融合位置接近度和充电类型偏好作为上下文感知细化因子。

### [47] Smart Charging Recommendation Framework: A Machine-Learning-Based Approach
- **作者**: Tsalikidis et al.
- **年份**: 2025
- **期刊**: Energies, Vol.18, No.6, 1528
- **核心内容**: 住宅充电推荐框架，结合stacking集成回归器预测充电负荷和Bi-LSTM预测国家净能量交换，通过数据驱动权重机制生成概率化推荐。

---

# 第三部分: 子任务三 — Shapley值 + 区块链收益共享

*(注：此部分文献在之前的调研报告中已详细整理，此处保持引用编号连续)*

## M. Shapley值VPP利润分配

### [48] An Improved Shapley Value-Based Profit Allocation Method for CHP-VPP
- **作者**: Fangfang, Yu SY, Liu MX
- **年份**: 2020
- **期刊**: Energy, Vol.213
- **DOI**: 10.1016/j.energy.2020.118805
- **核心内容**: 热电联供虚拟电厂(CHP-VPP)概念，建立合作博弈调度模型，改进Shapley值法实现多方公平利润分配。
- **与项目的关联**: 将改进Shapley值引入VPP利润分配的代表性工作。

### [49] Profit Allocation to VPP Members Based on Improved Multifactor Shapley Value Method
- **作者**: 麻秀范, 余思雨, 朱思嘉
- **年份**: 2020
- **期刊**: 电工技术学报, Vol.35(S2)
- **核心内容**: 引入CVaR度量风险，综合考虑风险水平、利润贡献和增长率，构建多因子改进Shapley值VPP利润分配模型。
- **与项目的关联**: 中文核心文献，多因子改进Shapley值的典型方法。

### [50] The Optimal Operation and Revenue Allocation Method of VPP Considering Carbon Trading
- **作者**: Lei RY, Zhou M, et al.
- **年份**: 2020
- **会议**: IEEE EI2 2020
- **引用**: 11
- **核心内容**: VPP在现货电力市场和碳交易市场的两阶段最优运行模型，基于Shapley值分配内部成员收益，考虑不同风险厌恶水平。
- **与项目的关联**: 首次将碳交易纳入VPP-Shapley分配框架。

### [51] Green-Fitting Scheduling Equilibrium Model of VPP Based on Cooperative Game with Improved Shapley Value
- **作者**: Zhang S, Pang L, Li YZ, et al.
- **年份**: 2025
- **期刊**: International Journal of Electrical Power & Energy Systems
- **引用**: 4
- **核心内容**: 新型电力系统下VPP绿色调度均衡模型，改进Shapley值法考虑多维因素。

### [52] An Efficient Allocation Method for VPP and Energy Storage Profits Based on Shapley Value
- **作者**: Zhu YN, Wang QY, et al.
- **年份**: 2025
- **会议**: IEEE ICPIES 2025
- **核心内容**: 基于联盟收益特征的降维方法替代传统穷举计算，解决Shapley值在大规模DER场景下的计算瓶颈。

### [53] Optimal Pricing and Energy-Sharing Strategies for Commercial Building-Based VPP
- **作者**: Lin SF, Wang H, et al.
- **年份**: 2025
- **期刊**: IEEJ Transactions on Electrical and Electronic Engineering
- **核心内容**: Stackelberg博弈定价+改进Shapley值分配合作收益+碳信用分摊方法，将碳减排纳入利益分配。

### [54] VPP Optimal Operation Considering Revenue Distribution and Risk Contribution
- **作者**: Qi HP, Sun WY, et al.
- **年份**: 2025
- **期刊**: Energy Engineering
- **核心内容**: 融合Shapley值与独立风险贡献理论，**跨电力市场、碳交易市场、绿证市场联合优化**，VPP总收益提升29%。

### [55] A Cooperative Game-Based Green Electricity Sharing Framework for Multi-EV Charging Stations
- **作者**: Wang XH, Wang XJ, et al.
- **年份**: 2025
- **会议**: IEEE ETFG 2025
- **核心内容**: 多EV充电站间绿色电力共享合作博弈框架，Shapley值分配经济收益，去中心化最小二乘结算方法。
- **与项目的关联**: 直接关联EV充电站的Shapley值收益共享。

### [56] Incentivizing VPP Participation via Shapley Value Rewards
- **作者**: Mohammadmahdi Maghouli
- **年份**: 2025
- **类型**: 硕士论文, University of Alberta
- **核心内容**: 将聚合商建模为利润导向代理，证明Shapley机制满足个体理性、激励相容、公平性和预算平衡。

### [57] Cooperative Operation for Multiple VPPs Considering Energy-Carbon Trading: A Nash Bargaining Model
- **作者**: Cao JY
- **年份**: 2024
- **期刊**: Energy
- **核心内容**: 基于改进Shapley值的碳排放配额分配，MVPP-LA联盟Nash议价合作模型，DP-ADMM分布式求解。

---

## N. 区块链/智能合约

### [58] P2P Energy Trading of EVs Using Blockchain Technology: A Review
- **作者**: Abu-Siada et al.
- **年份**: 2024
- **期刊**: Energies, Vol.17, No.9, 2135
- **核心内容**: 综述区块链在EV P2P能源交易中的应用，涵盖集中式/去中心化网络、智能合约、共识机制。

### [59] Toward Better Blockchain-Enabled Energy Trading Between EVs and Smart Grids in IoT: A Survey
- **作者**: Aoudia et al.
- **年份**: 2024
- **期刊**: Frontiers in Energy Research
- **DOI**: 10.3389/fenrg.2024.1393084
- **核心内容**: IoT环境下EV-电网区块链能源交易系统综述，覆盖可再生能源充电、区块链框架、性能指标。

### [60] Blockchain Smart Contract-Enabled Secure Energy Trading for EVs
- **作者**: Xue F, Chang K, et al.
- **年份**: 2022
- **期刊**: Energies, Vol.15, No.18, 6733
- **核心内容**: 区块链智能合约模型，引入信用点机制激励诚实交易，结合Stackelberg博弈动态定价。

### [61] A Smart Contract-Based Peer-to-Peer Energy Trading System
- **作者**: Abbasi M, et al.
- **年份**: 2025
- **会议**: BLOCKCHAIN 2024, LNNS Vol.1256
- **核心内容**: 拍卖机制+区块链预言机+身份管理系统的完整P2P能源交易方案。

### [62] Blockchain and Cooperative Game Theory for P2P Energy Trading in Smart Grids
- **作者**: Moniruzzaman M, et al.
- **年份**: 2024
- **期刊**: International Journal of Electrical Power & Energy Systems, Vol.151
- **核心内容**: 将区块链与合作博弈理论结合，用于智能电网P2P能源交易，使用Shapley值分配利润并实现链上透明结算。
- **与项目的关联**: 直接结合了Shapley值+区块链，是子任务三最相关的交叉工作。

### [63] SMARGE: An AI-Blockchain Smart EV Charging Platform
- **作者**: Seçkiner et al.
- **年份**: 2026
- **期刊**: Energies, Vol.19, No.4, 992
- **核心内容**: AI+区块链混合充电平台，ERC-20代币(SMARGE)实现加密货币结算，将预测智能与区块链激励对齐。

---

# 第四部分: 知识图谱（论文关系）

```
[LCA碳核算主线]
  Zhu 2026 (中国BEV类型对比) ← LFP 76.3%市场份额
  ├── Scientific Reports 2026 (中国EV温度效率) → 温度依赖内阻修正
  ├── ICCT 2025 (标准LCA方法论) → ISO 14040对齐
  ├── Peiseler 2024 (Nature Comm. 电池碳足迹分布) → MC不确定性
  └── Innocenti 2026 (Python动态LCA) → 最接近的现有系统

[动态碳强度主线]
  Zhang 2025 (天气SHAP归因) → 创新点1基础
  ├── Lu 2025 (华东时空碳因子) → 上海基线
  ├── Wei 2024 (中国区域排放因子历史) → 验证数据
  ├── Dong 2024 (排放因子异质性) → 不确定性量化
  └── Scientific Reports 2025 (碳流网络) → 创新点4基础

[AEF vs MEF主线]
  Martin 2025 (Nature Comm. 级联MEF) → 大规模失效分析
  ├── Bhandarkar 2025 (Princeton consequential排放) → 长期MEF
  └── Singh 2024 (关键排放因子) → 基准对比框架

[RL充电调度主线]
  [奠基] Wan 2019 (DRL充电调度, 436 citations)
    ├── [延伸] Li 2020 (安全约束DRL, 329 citations)
    ├── [延伸] Liu 2023 (双层DRL+电压稳定, 57 citations)
    └── [分布式] Zhang 2023 (DTDE Stackelberg MARL, 51 citations)
          └── [扩展] Dai 2025 (GAT-VDN多站协同)

[个性化推荐主线]
  RAC 2022 (用户偏好+外部奖励, Actor-Critic)
    ├── OEPE/Shafipour 2024 (在线偏好学习)
    └── GNN推荐 2026 (图神经网络+上下文感知)

[Shapley+VPP主线]
  Yu 2020 (CHP-VPP改进Shapley) ← 基础
  麻秀范 2020 (多因子改进Shapley) ← 基础
    ├── Lei 2020 (碳交易+Shapley) ← 首次碳交易纳入
    ├── Zhang 2025 (降维高效Shapley计算)
    ├── Lin 2025 (建筑VPP+碳信用Shapley)
    ├── Wang 2025 (EV充电站绿色电力共享+Shapley)
    ├── Qi 2025 (跨三市场联合优化) → 电+碳+绿证
    └── Cao 2024 (多VPP能源-碳交易Nash议价)

[区块链主线]
  Xue 2022 (智能合约EV能源交易)
    ├── Aoudia 2024 (区块链EV综述)
    ├── Moniruzzaman 2024 (区块链+合作博弈Shapley) ⭐ 交叉点
    └── SMARGE 2026 (AI+区块链充电平台)
```

---

# 第五部分: 已识别的研究空白与创新机会

| 编号 | 研究空白 | 相关文献 | 创新方向 |
|------|----------|----------|----------|
| G1 | 多模态交互+EV充电策略 | 无直接文献 | 子任务二的独特创新点 |
| G2 | Shapley值+区块链智能合约端到端 | Moniruzzaman 2024部分涉及 | 子任务三的整合机会 |
| G3 | 碳交易+VPP-EV+Shapley值 | Lei 2020, Qi 2025起步中 | 子任务一+三的交叉 |
| G4 | 跨市场协同(电+碳+绿证) | Qi 2025最新方向 | 子任务三的核心 |
| G5 | RL个性化策略+碳效优化 | 无直接文献 | 子任务一+二的交叉 |
| G6 | EV充电LCA不确定性量化 | Dong 2024部分涉及 | 创新点3 |
| G7 | 天气ML碳强度+VPP-EV | Zhang 2025未延伸 | 创新点1 |
| G8 | 碳流追踪到充电会话级 | Scientific Reports 2025未到终端 | 创新点4 |

---

# 第六部分: 推荐阅读顺序

## 第一阶段: LCA核算基础（1-2天）
1. **[5] Burchart 2024** — EV碳足迹方法论综述（获取方法论全局视角）
2. **[1] Zhu 2026** — 中国BEV LCA对比（中国本土化参数）
3. **[2] Scientific Reports 2026** — 中国EV温度效率（温度修正依据）
4. **[7] Innocenti 2026** — Python动态LCA（最接近的现有系统对比）

## 第二阶段: 动态碳强度方法（2-3天）
5. **[8] Zhang 2025** — 天气SHAP碳强度归因（创新点1核心）
6. **[12] Lu 2025** — 华东电网时空碳因子（上海基线）
7. **[20] East China Grid 2025** — 上海排放因子数据（验证数据）
8. **[9] Scientific Reports 2025** — 碳流网络模型（创新点4基础）

## 第三阶段: 电池与排放因子（1-2天）
9. **[22] Peiseler 2024** — 电池碳足迹分布（MC参数来源）
10. **[13] Martin 2025** — 级联MEF（AEF/MEF选择）
11. **[17] Wei 2024** — 中国区域排放因子历史（长期趋势）
12. **[21] Dong 2024** — 排放因子异质性（不确定性来源）

## 第四阶段: RL充电策略（3-5天）
13. **[33] Zhao 2024** — RL充电调度系统综述
14. **[36] Wan 2019 + [37] Li 2020** — DRL充电调度奠基工作
15. **[44] RAC 2022** — 用户偏好+RL推荐（个性化关键）
16. **[41] Yang 2025** — 双层安全DRL（数据高效+用户意愿）

## 第五阶段: Shapley+收益分配（3-5天）
17. **[48] Yu 2020** — CHP-VPP改进Shapley
18. **[49] 麻秀范 2020** — 多因子改进Shapley值
19. **[55] Wang 2025** — EV充电站绿色电力共享+Shapley
20. **[62] Moniruzzaman 2024** — 区块链+合作博弈Shapley

## 前沿补充
21. **[54] Qi 2025** — 跨三市场联合优化
22. **[63] SMARGE 2026** — AI+区块链充电平台
23. **[42] GAT-VDN 2025** — 图注意力网络多站协同
24. **[53] Lin 2025** — 建筑VPP+碳信用

---

# 附录: 搜索查询记录（可复现）

## Semantic Scholar API
1. `query=EV+charging+reinforcement+learning+scheduling+strategy` → 6009 results, top 20
2. `query=Shapley+value+virtual+power+plant+cooperative+game+revenue+sharing` → 57 results, top 20
3. `query=life+cycle+assessment+electric+vehicle+charging+carbon+footprint+China` → 4231 results, top 20
4. `query=dynamic+carbon+emission+factor+power+grid+hourly+China` → 289 results, top 20

## Exa Neural Search
5. `"Shapley value" "virtual power plant" OR "cooperative game" OR "revenue sharing" energy trading profit allocation 2024 2025`
6. `"blockchain" "smart contract" "electric vehicle" "energy trading" OR "peer-to-peer" 2024 2025`
7. `"personalized" OR "individualized" "EV charging" "recommendation" OR "preference" machine learning 2024`
8. `survey review "electric vehicle" "charging scheduling" "reinforcement learning" OR "deep learning" 2023 2024 2025`
9. `"dynamic carbon intensity" "electricity grid" "weather" OR "renewable" hourly emission factor 2024 2025`
10. `"battery manufacturing" "carbon footprint" "life cycle" lithium iron phosphate China 2024`

## Web Search
11. `上海电网碳排放因子 2024 华东电网 电源结构`
12. `NASA POWER API renewable energy estimation wind solar accuracy validation`
13. `EV charging LCA ISO 14040 system boundary attributional consequential`
14. `marginal emission factor vs average emission factor EV charging 2025`
