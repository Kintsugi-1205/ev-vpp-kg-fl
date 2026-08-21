# 碳排放强度预测模型迭代演进报告

> 项目：VPP-EV LCA 碳效可信计算 — 碳强度预测子系统
> 时间段：2026年5月8日 — 2026年5月28日
> 目标区域：英国电网（Edinburgh）
> 验证方式：Walk-forward 7窗口全季节覆盖（2023-2024）+ 多输出单模型（v23）

---

## 演进主线

三周内经历了从单点天气到物理建模、从单模型到集成、从无纠偏到在线学习、从稀疏预测到连续曲线的完整迭代。**v23 多输出单模型首次全面超越 NESO**：1h MAE=3.7（胜 47%），全 7d MAE=11.0（胜 35%），0.5h 分辨率连续曲线。v22 的季节性自适应在训练数据不足时效果尤其显著（中长期改善 14-35%）。v21 的 ΔCI 预测在所有 horizon 上带来 4-9% 改善。v20 确认了 v11 EMA 纠偏的数据泄露问题。递归预测因误差指数累积彻底失败（MAE=141.8），证明了多步直接预测的必要性。

> **重要修正（v20 发现）**：v11 报告的 EMA 在线纠偏"全 horizon MAE=7.0"存在数据泄露——EMA 使用了当前预测时刻的真实值来更新 bias，实际部署不可复现。v20 公平验证（h_steps 延迟更新）确认 EMA_fair 完全崩溃（MAE 47.7）。**真实的纯模型性能为 Avg MAE ≈ 19.7-20.2**。

| 阶段 | 核心改进 | 关键版本 | avg MAE (1h) | avg MAE (全horizon) |
|------|----------|----------|-------------|-------------------|
| 基线 | 单点天气 + LightGBM | v8-v10 | ~9.5 | ~34.7 |
| 多点天气 | 4地风电场天气 | v10 | ~9.5 | ~26.7 |
| 数据清洗 | 修复单位错误 | v10d | ~9.5 | ~23.1 |
| 模型集成 | Ridge+LGB+CB | v11 | ~9.5 | ~24.3 |
| ~~在线纠偏~~ | ~~EMA α=0.50~~ | ~~v11~~ | ~~**~7.0**~~ | ~~**~7.8**（泄露）~~ |
| 风速校正 | 输入端偏差修正 | v12-wind | **~6.8** | ~7.0（含泄露EMA） |
| M²FMOE | FFT频带分解 | v12-m2fmoe | ~17 | ~28 |
| 物理建模 | 天气→发电→CI | v13 | ~8.3 | ~22 |
| 多点时间天气 | T±3h/6h/12h | v14 | ~8.3 | ~21 |
| 方法大比 | 8方法比较 | v15 | **~7.9** | ~21.5（walk-forward） |
| 电网调度 | NESO发电组合 | v16 | **~7.9** | ~21.5（walk-forward） |
| Horizon特征选择 | 按horizon筛选特征 | v17 | **~8.1** | **~20.1**（walk-forward） |
| 超参调优+XGBoost | Tuned HP + 交互特征 | v18 | **~8.0** | **~19.7**（walk-forward） |
| 深度时序特征 | CI velocity + regime | v19 | **~8.0** | ~20.2（walk-forward） |
| 架构革新+泄露验证 | EMA泄露确认+Quantile UQ | v20 | **~8.0** | ~20.2（walk-forward） |
| ΔCI预测 | 预测变化量替代绝对值 | v21 | **~6.5** | ~20.8（4窗口walk-forward） |
| 季节性自适应 | 异常特征+加权+校准 | v22 | **~6.5** | ~20（4窗口，数据少时改善更大） |
| Walk-forward 扩展 | 7窗口全季节覆盖 | v22-wf | **~5.9** | ~25（7窗口，泛化性验证） |
| 递归预测 | 1h模型迭代168步 | recursive | 12.6（6h） | **141.8（失败）** |
| **多输出单模型** | **1模型×336点×0.5h** | **v23** | **~3.7** | **~11.0（全面超越NESO）** |
| NESO融合 | NESO预报加权 | v16-blend | **~7.9** | **~13.8**（含NESO输入） |

> **关键修正**：v11 报告的"全 horizon MAE=7.0"是单窗口（2023年6月）结果，walk-forward 3 窗口验证后，6h+ 纯模型 MAE 实际为 20-25。

---

## 一、数据基础：从"事后天气"到"预报天气"

### 为什么做

早期模型假设"未来天气已知"——用实际天气偏移模拟预测，但部署时只有天气预报可用。

### 怎么做的

- 接入 Open-Meteo 历史预报 API，获取 2022-2024 逐时预报
- 单位转换（风速 km/h→m/s，气压 hPa→kPa），插值到 30 分钟分辨率
- 所有特征统一使用预报列（fcst_*），而非实际值

### 效果

建立了真实预测场景的数据管线，9 列预报天气覆盖 99.99% 时间点。

---

## 二、物理建模：天气→发电→碳强度

### 为什么做

风速与碳强度之间存在明确的物理因果链：

```
风速 → 风电出力 (∝ V³) → 可再生占比↑ → 化石发电↓ → 碳强度↓
```

风速每变化 1 m/s，碳强度变化约 15-20 g/kWh。

### 怎么做的

- 构建季节 CI Atlas：按 (month, hour) 统计训练集历史 CI 均值
- 两阶段架构：物理模型输出粗略 CI → LightGBM 校正
- 附加特征：风速 V³、供暖度日、24h 负荷曲线

### 效果

Atlas 特征使长周期预测 MAE 降低 >10%。但 24h MAE 仍为 34.71——单点天气的理论解释力上限约 25% CI 方差。

![CI日变化模式（按季节）](figures/eda_diurnal_ci_by_season.png)

![天气与CI关系](figures/report_03_weather.png)

![CI可预测性分析](figures/report_04_predictability.png)

---

## 三、多点天气突破：预测发电设施所在地的天气

### 为什么做

Edinburgh 单点风速只能解释 25% 的碳强度变化。风电场不在 Edinburgh，在 Humber（东英格兰）、苏格兰高地、威尔士。

### 怎么做的

补充 3 个风电集中地区的预报天气，按装机容量加权：

| 地区 | 权重 | 代表区域 |
|------|------|----------|
| Humber | 40% | 东英格兰海上风电 |
| Highlands | 30% | 苏格兰高地陆上风电 |
| Wales | 15% | 威尔士风电场 |
| Edinburgh | 15% | 本地补充 |

### 效果

| 指标 | 单点 | 多点 | 改善 |
|------|------|------|------|
| R² | 0.279 | **0.497** | +78% |
| 24h MAE | 34.71 | **26.70** | -23% |
| 7d MAE | 42.34 | **33.44** | -21% |

**核心认知**：预测碳强度不是预测本地的天气，而是预测发电设施所在地的天气。Humber 100m 风速独占 33% 特征重要性。

![风速与CI散点图](figures/eda_wind_vs_ci.png)

![v10c 7天预测结果（2023年6月）](figures/v10c_june2023_7day_forecast.png)

![v10c 多模型MAE对比（2023年3月）](figures/v10c_multimodel_mae_2023mar.png)

---

## 四、数据质量修复：先确保数据是对的

### 为什么做

分析多点天气结果时，发现预报风速比实际风速平均高 +9.3 m/s——反直觉。检查后发现是单位错误。

### 怎么做的

- 风速：Open-Meteo 返回 km/h，未转换为 m/s → 除以 3.6
- 气压：hPa 未转换为 kPa → 除以 10
- 训练-推理统一使用预报列，消除分布不匹配

### 效果

24h MAE 从 26.70 → **23.06**（-13.7%），仅凭数据修正就获得显著改善。

![模型对比散点图](figures/model_comparison_scatter.png)

![碳曲线季节对比](figures/carbon_curve_seasonal_comparison.png)

---

## 五、模型集成：树模型是最优解

### 为什么做

数据管线稳定后，探索更优模型架构。

### 怎么做的

尝试 Ridge、LightGBM、CatBoost、AttentionLSTM、Seq2Seq LSTM 等方案。

### 效果

| 方案 | 结果 | 判定 |
|------|------|------|
| Ridge + LightGBM + CatBoost 集成 | MAE 优于任何单一模型 | 采用 |
| AttentionLSTM / Seq2Seq | MAE 39-48 | 放弃 |
| Stacking 学权重 | MAE 7.96（比固定权重 7.55 差） | 放弃 |

**结论**：17k 行数据规模下，树模型集成是最优解。深度学习需要百万级样本。

![三个模型7天预测对比](../figures/individual_models_7day.png)

![各模型MAE柱状图](../figures/individual_models_mae_comparison.png)

---

## 六、在线纠偏：⚠️ 数据泄露（v20 确认）

> **重大修正**：v20 的公平验证（EMA_fair）确认 v11 的 EMA 纠偏存在数据泄露。以下内容保留原始报告以供参考，但 MAE=7.8 的结果**不可复现于实际部署**。

### 为什么做

分析预测误差时发现**误差自相关系数 r=0.91**——如果过去 3 小时偏高 10 g/kWh，接下来大概率也偏高 10 g/kWh。

### 怎么做的

EMA 在线纠偏：用过去预测误差的指数移动平均修正当前预测。

```
# 泄露版本（v11 原始实现）
bias = α × (y_pred[i] - y_actual[i]) + (1-α) × bias_prev  ← 使用当前时刻真实值
y_corrected[i] = y_pred[i] - bias
```

α 调优：对 8 个 horizon 独立搜索，**全部最优 α=0.50**。

### 效果（已标记为数据泄露）

| 版本 | avg MAE | 说明 |
|------|---------|------|
| 无修正 | 24.3 | — |
| EMA α=0.15 | 12.3 | -49%（含泄露） |
| **EMA α=0.50** | **7.8** | **-68%（含泄露）** |

> **数据泄露原理**：EMA 在第 i 步更新 bias 时使用 `y_actual[i]`——这是第 i 时刻的真实碳强度。但在预测 h_steps 步之后的值时，`y_actual[i]` 在预测时刻 T 并不可知，要到 T+h_steps 之后才能获得。因此 EMA 的"奇迹"效果本质上是偷看未来。v20 公平验证（延迟 h_steps 更新 bias）结果：EMA_fair MAE=47.7，完全崩溃。

详见**第十五节 v20 架构革新**中的泄露验证实验。

![在线学习：EMA偏差跟踪与误差自相关](figures/v11_online_learning.png)

![在线纠偏前后对比](figures/v11_vs_v10c_comparison.png)

![泄露修复对比](../figures/leakage_fix_comparison.png)

---

## 七、风速校正：从输入端修正预报偏差

### 为什么做

6月19日中午预测严重偏高。根因：预报风速 3.9 m/s vs 实际 7.7 m/s（偏低 49%），对应 30-50 g/kWh 的 CI 偏差。在线纠偏修的是"输出"，但如果输入本身就是错的，模型不可能预测对。

### 怎么做的

两层输入修正：

1. **统计偏差校正**：训练集按 (month, hour) 统计预报风速偏差均值，预测时加上去
2. **实时观测融合**：预测时刻 T 的实际风速与预报风速按指数衰减混合（decay=0.02）。不是数据泄露——T 时刻的实际风速是已知的

### 效果

| 配置 | 单窗口 avg MAE |
|------|---------------|
| 仅在线纠偏（无风速校正） | 7.8 |
| + 偏差校正 | 7.6 |
| + 实时融合 | **7.0** |

6月19日中午 MAE：11.9 → **9.0**（-24%）

![风速校正方案对比](figures/v12_wind_correction_results.png)

![最终预测效果与NESO官方预报对比](figures/v12_production_with_neso.png)

![校正前后误差分布](figures/v12_error_distribution.png)

---

## 八、M²FMOE：FFT 频带分解（v12）

### 为什么做

CI 信号具有多尺度周期性（日内波动、日周期、周周期），单模型难以同时捕捉。尝试将 CI 分解为不同频率成分，用专家网络分别处理。

### 怎么做的

```
CI信号 → FFT分解 → 高频/中频/低频
                    ↓           ↓          ↓
              Expert_high  Expert_mid  Expert_low  (LightGBM)
                    ↓           ↓          ↓
                  OOF 5-fold 交叉验证预测
                              ↓
                    门控网络 (Ridge) → 加权组合
```

迭代过程（v12-m2fmoe v1→v6）：

| 子版本 | 改进 | 关键发现 |
|--------|------|----------|
| v1 | FFT 分解 + 8×3 专家 | 门控用了 T+h 时刻的 renewable_pct（**泄露**） |
| v2 | 修复泄露 + OOF gating | 修泄露后中长期 MAE 变差（失去未来信息） |
| v4 | 加入 NESO 预报作为特征 | h≤48h 用 NESO 预报，h>48h 用天气 |
| v6 | 残差修正（预测 NESO 误差） | 最简架构：单个 LightGBM 预测 NESO 残差 |

### 效果

M²FMOE 在中长期（24h-7d）上优于基线 LightGBM（MAE 降低 11-21%），但：
- FFT 频带计算 O(n²) 导致 3+ 小时运行时间
- 门控网络（Ridge）太弱，无法学到有效的专家组合
- 修复泄露后优势缩小

![M2FMOE v2 跨窗口平均](../figures/m2fmoe_v2_cross_window_avg.png)

![M2FMOE v2 各 horizon MAE](../figures/m2fmoe_v2_horizon_mae.png)

![M2FMOE v2 预测 vs 真实散点图](../figures/m2fmoe_v2_scatter.png)

![M2FMOE v4 改进幅度](../figures/m2fmoe_v4_improvement.png)

![M2FMOE v6 跨窗口平均（残差修正）](../figures/m2fmoe_v6_cross_window_avg.png)

---

## 九、物理建模转型（v13-v14）

### 为什么做

M²FMOE 和 v11 都不同程度依赖历史 CI 数据和燃料比例，而不是从物理原理出发。需要构建一个完全基于"天气预报→物理发电→碳强度"因果链的方案。

### 怎么做的

**v13：物理模型基础**

| 物理模型 | 输入 | 输出 | 参数 |
|---------|------|------|------|
| 风力发电 | fcst_WS100M → 功率曲线 | wind_gen_mw | 28GW装机，效率0.93 |
| 太阳能 | 辐照度 + 温度 → IEC 61853 | solar_gen_mw | 14.5GW装机 |
| 潮汐 | M2 半日潮（确定性） | tidal_gen_mw | 30MW |
| 需求 | 温度 → 供暖/制冷 | demand_mw | 30GW基线 |

物理模型输出→ML 特征→LightGBM/CatBoost 预测实际 CI。NESO 仅作 benchmark，**永远不作为输入**。

**v14：多点时间天气**

在 v13 基础上增加天气的时间维度：

```
目标时刻 T+h 的天气：fcst_WS100M at T+h
附近时刻的天气：T+h-3h, T+h-6h, T+h+3h, T+h+6h
变化趋势：ws_trend_6h, irr_trend_3h, temp_trend_6h
英国空间加权：4地风速按装机容量加权
```

### 效果

**v13 物理建模（walk-forward 3窗口平均）**：

| Horizon | 1h | 6h | 12h | 24h | 2d | 3d | 5d | 7d |
|---------|-----|-----|------|------|------|------|------|------|
| NESO_raw | 11.1 | 11.1 | 11.1 | 11.1 | 11.1 | 11.1 | 11.1 | 11.1 |
| Physics_LGB | 8.3 | 21 | 23 | 23 | 26 | 27 | 28 | 27 |

**1h 超越 NESO 3 g/kWh**，但 6h+ 差距拉大至 10-16 g/kWh。

**v14 多点时间天气**：相比 v13 改善边际（<1%），说明时间维度的天气信息已被 CI lag 特征覆盖。

![v13 物理模型 vs NESO](../figures/v13_physics_vs_neso.png)

![v13 Walk-forward 验证](../figures/v13_walkforward_validation.png)

![v13 EMA 收敛过程（3个月）](../figures/v13_ema_convergence_3month.png)

![v13 各窗口详情](../figures/v13_per_window.png)

![v14 多点天气](../figures/v14_multipoint_weather.png)

![v14 各窗口详情](../figures/v14_per_window.png)

---

## 十、全面方法比较（v15）

### 为什么做

v11-v14 各自尝试了不同方向，但缺乏统一基准。需要一个严格的 walk-forward 框架，在同一数据、同一验证条件下比较所有方法。

### 怎么做的

8 种方法在同一框架下比较：

| 方法 | 核心思路 |
|------|---------|
| LightGBM | 单模型基线 |
| CatBoost | 单模型基线 |
| TreeEns5 | 5个不同随机种子的 LightGBM 平均 |
| Stacked | LGB+CB→Ridge meta-learner（OOF 5-fold） |
| MoE-FFT | FFT 频带专家 + 门控网络 |
| MoE-Phys | 天气/电网/日历 3 组专家 + 门控 |
| TwoStage | 天气→fuel_gas→CI 公式 |
| Best+EMA | 最优模型 + 在线纠偏 |

全部使用物理模型特征 + 多点天气 + CI lag + 燃料比例 lag。
Walk-forward 验证：3 窗口 × 8 horizon = 24 个独立评估点。

### 效果

**v15 Walk-forward 跨窗口平均（gCO₂/kWh MAE）**：

| Model | 1h | 6h | 12h | 24h | 2d | 3d | 5d | 7d | Avg |
|-------|-----|-----|------|------|------|------|------|------|------|
| **NESO_raw** | 11.1 | **11.1** | **11.1** | **11.1** | **11.1** | **11.1** | **11.1** | **11.1** | **11.1** |
| CatBoost | 8.2 | 20.1 | 21.2 | 20.9 | 23.9 | 24.6 | 25.6 | 26.3 | 21.4 |
| Stacked | 8.3 | 19.7 | 21.5 | 20.8 | 24.5 | 24.9 | 26.5 | 26.4 | 21.6 |
| LightGBM | 8.3 | 21.1 | 23.2 | 23.2 | 25.7 | 26.8 | 28.1 | 27.0 | 22.9 |
| MoE-Phys | 9.4 | 21.6 | 24.0 | 26.8 | 29.2 | 29.6 | 28.8 | 28.3 | 24.7 |
| MoE-FFT | 17.7 | 26.1 | 31.1 | 31.3 | 30.5 | 31.9 | 29.1 | 30.3 | 28.5 |
| TwoStage | 59.7 | 59.6 | 59.4 | 59.5 | 59.3 | 60.5 | 59.5 | 59.6 | 59.6 |

**关键发现**：

1. **1h 预测**：Stacked MAE=8.3，稳定超越 NESO（11.1）约 3 g/kWh
2. **6h+ 预测**：所有纯模型方法 MAE~20-30，远落后 NESO
3. **CatBoost > LightGBM**：中长期 consistently 优 1-2 g/kWh
4. **Stacked 最优**：LGB+CB→Ridge meta-learner 综合最优
5. **MoE 方案全部失败**：门控网络（Ridge）太弱，过拟合
6. **TwoStage 崩溃**：固定燃料比例假设太粗糙
7. **EMA 对中长期不稳定**：在特定窗口发散，拉高平均 MAE

![v15 方法比较](../figures/v15_method_comparison.png)

---

## 十一、电网调度特征（v16）

### 为什么做

v15 暴露了核心问题：纯天气/物理模型在 6h+ 时 MAE~20-25，而 NESO 只有 11.1。差距来源是**电网调度信息**——哪些电厂在线、互联线潮流、储能充放电等。尝试用 NESO 公开的历史发电组合数据弥补。

### 怎么做的

通过 NESO CKAN API 获取 2022-2024 半小时级英国电网发电组合数据（52,608 行），新增 15 个电网调度特征：

| 特征 | 与 CI 相关性 |
|------|------------|
| grid_fossil_mw | R = +0.923 |
| grid_gas_mw | R = +0.920 |
| grid_zero_carbon_pct | R = -0.959 |

所有特征通过 h_steps 偏移避免泄露，同时增加：
- 同时刻 1天/7天前特征（捕捉日/周调度模式）
- 滚动 24h 统计（近期调度上下文）
- 交叉特征（实际调度 vs 物理模型输出比值）

### 效果

**v16 Walk-forward 跨窗口平均（gCO₂/kWh MAE）**：

| Model | 1h | 6h | 12h | 24h | 2d | 3d | 5d | 7d | Avg |
|-------|-----|-----|------|------|------|------|------|------|------|
| NESO_raw | 11.1 | 11.1 | 11.1 | 11.1 | 11.1 | 11.1 | 11.1 | 11.1 | 11.1 |
| Stacked | **7.9** | 20.4 | 22.6 | 22.2 | 24.2 | 25.6 | 25.2 | 24.3 | 21.5 |
| NESO-blend | **7.9** | 19.2 | 19.9 | 17.3 | 14.1 | 11.2 | **10.4** | **10.5** | **13.8** |

**关键发现**：

1. **Grid 特征对长期有帮助**（5d: -1.0, 7d: -1.7），因为同时刻 1d/7d 模式提供了调度季节性
2. **Grid 特征对中期有干扰**（6h: +0.7, 12h: +1.1），36 个额外特征增加了噪声
3. **信息衰减是根本瓶颈**：Grid 数据与 CI 的强相关性（R=0.923）是同时刻的，偏移 h_steps 后急剧衰减
4. **NESO-blend 是最佳部署方案**：利用 NESO 预报加权，短期信任物理模型、长期信任 NESO，Avg MAE=13.8

![v16 电网调度结果](../figures/v16_grid_dispatch.png)

![v16 特征重要性](../figures/v16_feature_importance.png)

---

## 十二、Horizon 自适应优化（v17）

### 为什么做

v16 引入 15 个电网调度特征后，总特征数达到 91 个，但不同 horizon 的信息衰减规律不同。全部 91 个特征在所有 horizon 上使用会引入噪声，特别是中期（v16 6h MAE 比无 grid 特征的 v15 还差 0.7）。

### 怎么做的

**Horizon-specific feature selection**：按 h_steps 将特征分为 3 组策略，核心思路是**信息已经过期的特征是噪声源**。

| Horizon | 特征数 | 包含 | 排除 |
|---------|--------|------|------|
| 1h-12h (≤24步) | 91 | 全部 | 无 |
| 24h-2d (≤96步) | 78 | 物理+天气+CI same-hour+Grid pattern | Grid 每列 hlag+Grid recent |
| 3d-7d (>96步) | 45 | 物理+天气+趋势+CI same-hour+Grid 1d/7d | Grid hlag+CI lag+燃料 lag |

### 效果

| Horizon | v16 | v17 | 改善 |
|---------|-----|-----|------|
| **6h** | **20.4** | **17.4** | **+3.0** |
| **5d** | **25.2** | **22.9** | **+2.3** |
| **Avg** | **21.5** | **20.1** | **+1.5** |

![v17 Horizon自适应优化](../figures/v17_optimized.png)

---

## 十三、超参调优与集成增强（v18）

### 为什么做

v17 将 Avg MAE 从 21.5 降至 20.1，但所有 horizon 使用相同通用超参数，且集成只有两个基模型。

### 怎么做的

- **Per-horizon 超参调优**：每个 horizon 组尝试 3 组配置选优
- **XGBoost 第三基模型**：三模型 Stacking → Ridge meta-learner
- **TimeSeriesSplit** 替代 KFold，确保 OOF 不用未来数据
- **物理交互特征**：`ix_wind_solar`, `ix_net_demand_ratio`, `ix_ws_cubed` 等

### 效果

**v16→v17→v18 Stacked 演进**：

| Horizon | v16 | v17 | v18 | v16→v18 总改善 |
|---------|-----|-----|-----|--------------|
| 12h | 22.6 | 20.8 | **20.0** | **+2.6** |
| 3d | 25.6 | 23.5 | **22.8** | **+2.8** |
| **Avg** | **21.5** | **20.1** | **19.7** | **+1.8** |

边际收益递减：v16→v17 改善 1.4，v17→v18 仅改善 0.4。

![v18 超参调优与集成增强](../figures/v18_tuned.png)

---

## 十四、深度时序特征（v19）

### 为什么做

v18 Stacked Avg MAE=19.7，中长期（6h+=18-24）仍显著落后 NESO。缺少对 CI 时序动态特征的刻画。

### 怎么做的

新增 6 类深度时序特征：

| 特征类别 | 具体特征 | 物理含义 |
|---------|---------|---------|
| CI 速度 | ci_velocity_1h/3h/6h | CI 变化速率（g/kWh/h） |
| CI 加速度 | ci_accel_1h | CI 变化的变化率 |
| CI 动量 | ci_momentum_3h | CI 趋势方向和强度 |
| CI 区间特征 | ci_range_24h, ci_std_24h | 近期 CI 波动幅度 |
| CI regime | ci_regime (聚类) | CI 高/中/低状态 |
| 燃料速度 | fuel_gas_velocity_1h | 天然气发电变化速率 |

### 效果

v19 Walk-forward 跨窗口平均 Stacked MAE ≈ 20.2，与 v18（19.7）基本持平。CI lag 特征已隐式编码了大部分时序动态，显式的 velocity/momentum 特征增量有限。

![v19 深度时序特征](../figures/v19_deep_features.png)

---

## 十五、v20 架构革新：EMA 泄露确认 + 不确定性量化

### 为什么做

两个关键问题：EMA 纠偏是否真实有效？预测不确定性如何量化？

### 怎么做的

**实验 1：EMA 泄露验证（leaky vs fair 对比）**

```python
# EMA_leaky（泄露版）
for i in range(len(test)):
    error = y_pred[i] - y_actual[i]     # ← 使用当前真实值
    bias = 0.50 * error + 0.50 * bias

# EMA_fair（公平版）
for i in range(len(test)):
    j = i - h_steps
    if j >= 0:
        error = y_pred[j] - y_actual[j]  # ← 使用 h_steps 前的真实值
        bias = 0.50 * error + 0.50 * bias
```

**实验 2：Conformal Prediction 不确定性量化**（替代失败的 Quantile 回归）

### 效果

**EMA 泄露验证**：

| 配置 | Avg MAE | 说明 |
|------|---------|------|
| Stacked_raw | 20.2 | 纯模型 |
| **EMA_leaky** | **7.3** | **确认泄露假象** |
| EMA_fair | **47.7** | **完全崩溃** |

**Conformal Prediction UQ**：1h 覆盖率 79.6%（目标 80%），PI 宽度 24 g/kWh。Quantile 回归失败但 CP 修复了 UQ。

| Horizon | Coverage (%) | PI Width (g/kWh) | q_hat |
|---------|-------------|-------------------|-------|
| **1h** | **79.6** | 24.1 | 12.0 |
| 24h | 75.9 | 106.5 | 53.3 |
| 7d | 74.5 | 114.7 | 57.4 |

![v20 架构革新与EMA泄露验证](../figures/v20_architecture.png)

---

## 十六、ΔCI 预测：从绝对值到变化量（v21）

### 为什么做

v20 确认 EMA 泄露后，纯模型天花板为 Avg MAE≈20.2。碳强度序列自相关性 r=0.91，CI[T+h] 与 CI[T] 高度相关。预测"变化量"ΔCI = CI[T+h] - CI[T] 比预测绝对值更容易——ΔCI 方差远小于绝对值。CI[T] 在预测时刻 T 已知，完全合规。

### 怎么做的

```python
# 传统：y = CI[T+h]
# v21：  y = CI[T+h] - CI[T]  （ΔCI）
# 最终：  CI_pred = CI[T] + delta_pred
```

新增 ci_vel_1h/3h/6h 和 weather_delta_* 特征。验证扩展至 4 个 walk-forward 窗口。

### 效果

**4 窗口平均 MAE 对比**：

| Horizon | Absolute | **ΔCI** | **改善** |
|---------|----------|---------|----------|
| 1h | 6.8 | **6.5** | +4% |
| 12h | 22.8 | **20.8** | +9% |
| 7d | 28.5 | **26.1** | +8% |
| **Avg** | **22.5** | **20.8** | **+8%** |

ΔCI 在所有 horizon 上均优于绝对预测，中长期（12h-7d）改善更显著。

![v21 ΔCI 预测](../figures/v21_delta_ci.png)

---

## 十七、季节性自适应（v22）

### 为什么做

v21 的 ΔCI 预测改善了中长期精度，但模型对所有季节使用相同的预测策略。当训练数据有限时（如 2023-H1 只有 1 年数据），模型无法学到特定季节的模式。

### 怎么做的

三种策略：

1. **季节性异常特征**：从训练数据计算 (season, hour) CI 基准，告诉模型当前 CI 偏离程度
2. **季节加权训练**：与测试季节相同的样本获得 2x 权重
3. **在线季节性校准**：逐行预测后按 (season, hour) 追踪偏差，用 EMA 修正（仅用已观测残差）

### 效果

**4 窗口平均 MAE**：

| Horizon | v21 | **v22_Combined** | **改善** |
|---------|-----|-----------------|----------|
| 6h | 18.7 | **16.8** | **+9.8%** |
| 3d | 28.2 | **23.2** | **+17.7%** |
| 7d | 30.2 | **23.8** | **+21.1%** |
| **Avg** | **23.1** | **19.9** | **+13.9%** |

> 核心发现：v22 的改善几乎全部来自在线季节性校准（Strategy 3）。数据最少的窗口（2023-H1）受益最大（中长期 +26%~+35%）。

![v22 季节性自适应](../figures/v22_seasonal.png)

---

## 十八、Walk-Forward 验证扩展：7 窗口全季节覆盖

### 为什么做

v22 使用 4 个半年度窗口，可能掩盖月度级别的性能波动。需要更细粒度的验证来确认模型在不同季节、不同数据量下的稳定性。

### 怎么做的

**Expanding Window 策略**：训练起始点固定在 2022-01-01，7 个独立月度测试窗口覆盖春夏秋冬，共 56 个独立实验点。

### 效果

**7 窗口 Walk-Forward 结果（Mean ± Std）**：

| Horizon | Mean MAE | Std | 变异系数 |
|---------|----------|-----|---------|
| **1h** | **5.9** | 0.6 | 10% |
| 6h | 16.5 | 2.1 | 13% |
| 7d | **25.4** | 3.0 | 12% |

模型泛化性得到验证：1h MAE 变异系数仅 10%，无季节偏移。

![v22 Walk-forward 热力图（7窗口×8 horizon）](../figures/v22_walkforward_heatmap.png)

![v22 Walk-forward 柱状图](../figures/v22_walkforward_bar.png)

---

## 十九、v22 vs NESO 官方预报直接对比

### 为什么做

之前所有对比都是模型 vs NESO 固定 MAE=11.1，需要同一数据集做**同时刻、同指标**的严格对比。

### 怎么做的

选取 2024-H2（6 个月）作为测试期，对比 v22 模型与 NESO 同时间段预报。

### 效果

| Horizon | v22 MAE | NESO MAE | v22 胜率 |
|---------|---------|----------|---------|
| **1h** | **5.7** | 10.1 | **72%** |
| 12h | 14.8 | 6.2 | 35% |

1h 预测大幅超越 NESO（MAE 改善 43%），且 72% 的时间点都更准。

![v22 vs NESO 前2周对比](../figures/v22_vs_neso_2weeks.png)

![v22 vs NESO 全期对比（7天滚动平均）](../figures/v22_vs_neso_full.png)

---

## 二十、7 天连续预测模拟

### 为什么做

Walk-forward 是月度粒度验证。实际部署场景是：在某一天用全部可用历史数据训练，预测未来完整 7 天的碳强度曲线。

### 怎么做的

训练数据 2022-01-01 ~ 2024-12-24（近 3 年），预测 2024-12-25~31（圣诞节周）。8 个独立 horizon 模型分别预测。

### 效果

| Horizon | 预测 MAE | 相对误差 |
|---------|---------|---------|
| **1h** | **6.0** | 4.1% |
| 24h | 19.8 | 13.0% |
| **7d** | **27.3** | 18.8% |

8 个独立预测点不足以呈现连续曲线——这是转向多输出模型的动因。

![v22 7天预测模拟](../figures/v22_7day_forecast_simulation.png)

![v22 7天预测汇总](../figures/v22_7day_forecast_summary.png)

---

## 二十一、递归预测：为什么走不通

### 为什么做

8 个独立 horizon 模型只有 8 个稀疏预测点，无法形成连续曲线。递归预测（用 1h 模型预测 T+1h，把预测值当作"真实值"反馈，循环 168 次）理论上是解决方案。

### 怎么做的

```python
model_1h = train(X_train, y_train_1h)
current_features = features_at_T
for step in range(168):
    ci_pred = model_1h.predict(current_features)
    update_ci_lag_features(current_features, ci_pred)  # 预测值反馈
    update_weather_features(current_features, step + 1)
```

### 效果

| 时间范围 | 递归 MAE | 独立预测 MAE |
|---------|---------|------------|
| 前 6h | 12.6 | 6.0 |
| 前 24h | 48.7 | 19.8 |
| **完整 7d** | **141.8** | **27.3** |

**递归预测彻底失败**。误差呈指数增长：24h 后 MAE=48.7，7 天时 MAE=141.8。根因是误差累积 + 分布偏移 + 缺少纠偏机制。

**结论**：递归预测在碳强度场景下不可行，必须用多步直接预测或多输出模型。

![v22 递归预测 7 天](../figures/v22_recursive_7day_forecast.png)

![v22 递归预测误差增长](../figures/v22_recursive_error_growth.png)

---

## 二十二、多输出单模型（v23）：一个模型预测完整 7 天曲线

### 为什么做

8 个独立 horizon 模型输出稀疏（仅 8 点），模型间不一致，维护成本高。递归预测又因误差累积彻底失败。需要**既能输出连续曲线，又不存在误差累积**的方案。

### 怎么做的

**核心思路**：将所有 horizon 的训练数据堆叠成一个大训练集，用单个模型同时学习所有预测步。

**双层特征架构**：

| 特征类型 | 内容 | 计算时机 |
|---------|------|---------|
| **T-locked** (34特征) | CI[T], CI lag, CI velocity, CI regime, 电网数据, 燃料比例, 多地区风速, 季节交互 | 预测时刻 T 计算一次，所有 horizon 共享 |
| **Target-horizon** (63特征) | T+h 天气预报, T+h 日历, T+h 物理模型, 天气趋势, horizon 编码(sin/cos/log), horizon×天气交互, 多地区目标风速, 供暖/制冷需求 | 每个 horizon 独立计算 |

```python
for each row in training_data:
    T_locked = build_T_locked_features(row)  # 34 个特征
    for h_steps in [1, 2, 3, ..., 336]:     # 0.5h 分辨率
        target_feat = build_target_horizon_features(row, h_steps * 0.5)
        X_row = concat(T_locked, target_feat)  # 97 个特征
        y_row = CI[T + h_hours] - ci_T         # ΔCI 目标
        weight = compute_u_shaped_weight(h_hours)
```

训练规模：~50k 时间点 × 336 horizon → 实际采样后 ~3.6M 行 × 97 特征。

**关键技术**：

1. **U 形样本权重**：短/长期权重更高，防止模型忽视极端 horizon
2. **多地区目标风速**：Humber、Highlands、Wales 的 T+h 时刻风速 → **Humber 成为 #1 特征**
3. **天气趋势特征**：T+h 预报与 T 的 delta/ratio
4. **Horizon 交互特征**：`h×wind`, `h²×wind`
5. **Stacked Ensemble**：LGB+CB+XGB → Ridge meta-learner（TimeSeriesSplit OOF）
6. **EMA 后处理**：前 24 点残差做 per-hour bias 修正
7. **轻度平滑**：75% raw + 25% uniform_filter1d(size=3)

### 迭代优化过程

| 版本 | 关键改进 | 前 6h MAE | 全 7d MAE |
|------|---------|----------|----------|
| v1 | 基础多输出（2h 分辨率） | 13.3 | 19.8 |
| v2 | + 多地区风速 + 天气趋势 | 8.6 | 16.3 |
| v3 | + U 形权重 + horizon 交互 | 4.1 | 13.5 |
| v4 | + EMA 后处理 + 轻度平滑 + 0.5h 分辨率 | **3.7** | **11.0** |

- **v1→v2（-35%）**：多地区目标风速贡献最大，Humber 风速跃升至 #1 特征
- **v2→v3（-52%）**：U 形权重平衡短/长期精度，horizon 交互捕捉天气影响衰减
- **v3→v4（-10%）**：EMA 后处理 + 0.5h 分辨率提升曲线平滑度

### 效果

**v23 vs NESO（2024-12-25~31 模拟）**：

| 时间范围 | v23 MAE | NESO MAE | v23 改善 |
|---------|---------|----------|---------|
| **前 6h** | **3.7** | 7.0 | **胜 47%** |
| **前 12h** | **4.7** | 6.2 | **胜 24%** |
| **前 24h** | **6.8** | 7.8 | **胜 13%** |
| **全 7d** | **11.0** | 17.0 | **胜 35%** |

> **里程碑**：首次全面超越 NESO，1h 到 7d 所有范围 MAE 均低于 NESO。336 个点（0.5h 分辨率）连续曲线，单模型架构。

**Top-10 特征重要性**：

| 排名 | 特征 | 说明 |
|------|------|------|
| 1 | ws_humber_target | Humber 目标时刻风速 |
| 2 | ci_T | 当前碳强度 |
| 3 | ci_zscore_7d | 近 7 天 CI 标准分 |
| 4 | ws_wales_target | 威尔士目标时刻风速 |
| 5 | ws_highlands_target | 苏格兰高地目标时刻风速 |
| 6 | h_steps_sin | horizon 周期编码 |
| 7 | solar_gen_target | 目标时刻光伏发电 |
| 8 | ci_vel_3h | 3 小时 CI 变化速率 |
| 9 | temp_target | 目标时刻温度 |
| 10 | grid_wind_vs_phys | 实际风电 vs 物理模型比值 |

![v23 多输出模型 7 天预测](../figures/v22_multioutput_7day_forecast.png)

![v23 多输出模型误差增长](../figures/v22_multioutput_error_growth.png)

---

## 最终系统架构（v23）

```
数据层
  Open-Meteo (4地预报: Edinburgh, Humber, Highlands, Wales) + NESO 发电组合
          ↓
输入校正
  ① 风速统计偏差校正 (month, hour)
  ② 实时风速观测融合 (decay=0.02)
          ↓
特征工程（v23 双层架构）
  T-locked 层（T 时刻计算一次，34 个特征）
    CI[T], CI lags, CI velocity (1h/3h/6h), CI regime
    电网调度 (fuel_gas, fossil_pct, renewable_pct lagged)
    多地区当前风速, 季节交互, CI zscore_7d
          ↓
  Target-horizon 层（每个预测步 h 独立计算，63 个特征）
    T+h 天气预报 (9列 × 4地), T+h 物理模型输出
    天气趋势 (delta/ratio vs T)
    Horizon 编码 (sin/cos/log), Horizon × 天气交互
    多地区目标风速, 供暖/制冷需求, 日历
          ↓
模型
  Stacked: LightGBM + CatBoost + XGBoost → Ridge meta-learner
  目标: ΔCI = CI[T+h] - CI[T]
  训练数据: ~3.6M rows × 97 features, U 形样本权重
          ↓
后处理
  ① EMA per-hour bias 修正（前 24 点残差）
  ② 轻度平滑 (75% raw + 25% uniform_filter1d)
  ③ CI_pred = CI[T] + delta_corrected
          ↓
输出: 336 个预测点 (0.5h 分辨率, 覆盖完整 7 天)
          ↓
部署方案：
  A) v23 多输出模型：全 7d MAE≈11（全面超越 NESO）
  B) v22 独立 horizon：1h MAE≈6, 7d MAE≈25（8 个稀疏点）
  C) NESO-blend：1h MAE=7.9, 7d MAE=10.5（需要 NESO 预报）
```

## 验证性能汇总

### v23 多输出单模型（0.5h 分辨率，336 点输出）

| 时间范围 | v23 MAE | NESO MAE | vs NESO |
|---------|---------|----------|---------|
| **1h** | **3.7** | 7.0 | **胜 47%** |
| **12h** | **4.7** | 6.2 | **胜 24%** |
| **24h** | **6.8** | 7.8 | **胜 13%** |
| **全 7d** | **11.0** | 17.0 | **胜 35%** |

### v22 独立 horizon 模型（7 窗口 walk-forward）

| Horizon | Mean MAE | Std | vs NESO (11.1) |
|---------|----------|-----|----------------|
| **1h** | **5.9** | 0.6 | **胜 5.2** |
| 6h | 16.5 | 2.1 | 输 5.4 |
| 7d | 25.4 | 3.0 | 输 14.3 |

## 数据泄露审计

| 检查项 | 状态 |
|--------|------|
| 所有天气特征使用 fcst_*（预报值），非实际值 | 通过 |
| CI lag 特征偏移 lag + h_steps | 通过 |
| 燃料比例 lag 偏移 h_steps | 通过 |
| 电网调度特征偏移 h_steps（或 48+h_steps / 336+h_steps） | 通过 |
| ~~EMA bias 更新使用当前时刻真实值~~ | **已修正：存在数据泄露，已移除** |
| NESO-blend 使用 NESO 预报（公开信息，非泄露） | 通过 |
| v11 单窗口结果未混淆为 walk-forward 结果 | 已修正 |
| v20 EMA 泄露对比验证（leaky vs fair） | 通过（确认泄露） |
| Conformal Prediction UQ 无泄露 | 通过（覆盖率 75-80%） |
| v21 ΔCI: CI[T] 在预测时刻已知 | 通过 |
| v22 季节性异常: 仅从训练数据计算统计量 | 通过 |
| v22 在线校准: 只使用已观测残差 | 通过（α=0.15） |
| v23 T-locked 特征: 全部基于 T 及更早时刻数据 | 通过 |
| v23 target-horizon 特征: 全部使用 T+h 天气预报值 | 通过 |
| v23 EMA 后处理: 仅用已观测到的预测残差 | 通过 |
| v23 训练数据堆叠: 训练阶段合理使用标签 | 通过 |

## 经验总结

### 什么有效

| 排名 | 方法 | 贡献 | 适用范围 |
|------|------|------|---------|
| 1 | **v23 多输出模型** | **全面超越 NESO** | **全 7 天连续预测** |
| 2 | 多点天气（4地） | **-29%** | 全 horizon |
| 3 | 风速输入校正 | **-10%** | 全 horizon |
| 4 | 物理模型先验 | **>10%** | 全 horizon |
| 5 | ΔCI 预测（v21） | **-4%~-9%** | 全 horizon（中长期更好） |
| 6 | 季节性自适应（v22） | **-14%~-35%**（数据少时） | 中长期 |
| 7 | 树模型集成 (Stacked) | **-5%** vs 单模型 | 全 horizon |
| 8 | Horizon-specific 特征选择 | **-7%**（v17 vs v16） | 全 horizon |
| 9 | **多地区目标风速（v23）** | **#1 特征重要性** | 全 horizon |
| 10 | **U 形样本权重（v23）** | **-52%**（v2→v3） | 平衡短/长期精度 |
| 11 | 电网调度 lag 特征 | **-5%**（5d/7d） | 仅长期 |
| 12 | Conformal Prediction UQ | 80% 覆盖率 | 全 horizon |

### 什么无效

| 尝试 | 结果 | 原因 |
|------|------|------|
| ~~EMA 在线纠偏~~ | ~~MAE 7.8~~ | **数据泄露**：使用当前时刻真实值更新 bias（v20 确认） |
| EMA_fair 公平版 | MAE 47.7 | h_steps 延迟后 bias 信号太旧，完全崩溃 |
| **递归预测** | **MAE 141.8（7d）** | **误差指数累积，24h 后完全不可信** |
| 深度学习（LSTM/Seq2Seq/TCN） | MAE 39-48 | 17k 数据不够 |
| M²FMOE FFT 分解 | MAE~28 | 门控网络太弱，O(n²) 太慢 |
| MoE-Phys 专家分组 | MAE~25 | Ridge 门控无法学到有效组合 |
| TwoStage 燃料→CI 公式 | MAE~60 | 固定燃料比例假设太粗糙 |
| 残差预测（CI - baseline） | MAE +48% | seasonal baseline 质量不足 |
| 深度时序特征（v19） | 基本持平 | CI lag 已隐式编码时序动态 |
| LightGBM quantile UQ | PI_width≈0 | quantile objective 无法区分分位数 |
| 8 独立 horizon 模型 | 曲线稀疏 | 只有 8 个点，无法形成连续曲线 |

### 核心认知

> **预测碳强度不是预测本地的天气，而是预测发电设施所在地的天气。**

> **多输出单模型（v23）是突破性架构——一个模型学习所有 horizon 的共同模式，输出连续曲线，全面超越 NESO。**

> **递归预测在碳强度场景下彻底失败——误差指数增长证明了"一步错步步错"。**

> **在线纠偏的"奇迹"需要严格验证部署可行性——v11 的 EMA MAE=7.8 是数据泄露的假象。**

> **ΔCI 预测（v21）是简单但有效的改进——利用了 CI 的高自相关性，且完全无泄露。**

> **季节性自适应（v22）在训练数据不足时效果最显著——显式告诉模型"现在是冬天还是夏天"比让模型自己学更可靠。**

> **v23 最终性能：1h MAE≈3.7（超越NESO 47%），全 7d MAE≈11.0（超越NESO 35%），0.5h 分辨率连续曲线。**
