# 实时碳强度与绿电占比数据方案

本文档说明 EV-VPP 项目中“实时碳强度”和“绿电占比时序数据”的获取、估算、落库和代码接入方案。

## 1. 核心概念

### 1.1 实时碳强度

实时碳强度通常表示某一电网区域在某一时刻生产或消费 1 kWh 电力对应的碳排放量。

常用单位：

```text
gCO2/kWh
gCO2eq/kWh
```

在本项目中，建议统一字段名为：

```text
carbon_intensity_g_per_kwh
```

用途：

- 计算 VPP 充电行为的碳足迹；
- 为 EV 充电负荷时移提供低碳调度信号；
- 评估不同 VPP、不同时间片的减排贡献。

### 1.2 绿电占比

绿电占比表示某一时刻电网中可再生能源出力占总供电或总发电的比例。

建议字段名：

```text
grid_green_ratio
```

取值范围：

```text
0.0 - 1.0
```

常见可再生能源包括：

- 风电；
- 光伏；
- 水电；
- 生物质发电。

是否将核电计入“绿电”需要根据项目口径决定。建议本项目中将核电单独作为 `fossil_free` 口径处理，不直接并入 `grid_green_ratio`。

## 2. 数据获取优先级

### 2.1 方案 A：第三方电碳数据 API

适用场景：

- 需要快速获得实时/历史/预测碳信号；
- 项目演示、论文实验、算法验证；
- 暂时没有电网内部数据接口。

可选数据源：

```text
Electricity Maps API
WattTime API
```

Electricity Maps 通常可提供：

- 实时碳强度；
- 历史碳强度；
- 未来若干小时预测；
- 电力结构；
- 可再生能源占比；
- 无化石能源占比。

WattTime 更强调边际排放信号，适合调度优化。对于 EV 充电调度，如果目标是减少“新增负荷导致的边际排放”，边际排放因子比平均碳强度更合适。

建议使用方式：

```text
碳核算报表：优先使用平均碳强度 average carbon intensity
充电调度优化：优先使用边际碳强度 marginal emissions / MOER
```

### 2.2 方案 B：电网或交易中心授权数据

适用场景：

- 真实工程部署；
- 虚拟电厂接入调度平台；
- 与电网、交易中心、负荷聚合平台有数据合作。

可能的数据来源：

- 省级电力调度中心；
- 电力交易中心；
- 虚拟电厂调度平台；
- 新能源场站 SCADA / EMS；
- 电网侧新能源预测系统；
- 负荷聚合商已接入的调度数据接口。

典型字段：

```text
timestamp
grid_area
load_mw
wind_mw
solar_mw
hydro_mw
thermal_mw
nuclear_mw
biomass_mw
import_mw
export_mw
carbon_intensity_g_per_kwh
```

如果电网直接提供 `carbon_intensity_g_per_kwh`，项目应优先使用该字段。

### 2.3 方案 C：根据电源结构估算

适用场景：

- 没有实时碳强度 API；
- 只有风、光、水、火电等出力时序；
- 需要构造可解释的本地实验数据。

绿电占比计算：

```text
grid_green_ratio_t =
    (wind_mw_t + solar_mw_t + hydro_mw_t + biomass_mw_t)
    / total_generation_mw_t
```

碳强度估算：

```text
carbon_intensity_t =
    Σ(generation_i_t * emission_factor_i)
    / total_generation_t
```

其中：

```text
generation_i_t       表示第 i 类电源在 t 时刻的出力
emission_factor_i    表示第 i 类电源的排放因子
```

可用于演示的排放因子参考值：

```text
coal:     820 gCO2/kWh
gas:      490 gCO2/kWh
oil:      650 gCO2/kWh
wind:      12 gCO2/kWh
solar:     45 gCO2/kWh
hydro:     24 gCO2/kWh
nuclear:   12 gCO2/kWh
biomass:  230 gCO2/kWh
```

注意：

- 上述因子是演示口径，不同研究会采用不同生命周期边界；
- 论文或正式报告必须注明排放因子来源；
- 如果项目只关注运行期直接排放，风、光、水、核可以近似设为 0。

### 2.4 方案 D：本地模拟时序

适用场景：

- 算法流程打通；
- 没有外部数据接口；
- 做系统演示。

建议生成本地 CSV：

```text
data/grid_carbon_timeseries.csv
```

示例：

```csv
timestamp,grid_area,grid_green_ratio,carbon_intensity_g_per_kwh,source
2026-04-28 00:00:00,default_grid,0.42,420,simulated
2026-04-28 01:00:00,default_grid,0.45,395,simulated
2026-04-28 12:00:00,default_grid,0.68,260,simulated
2026-04-28 19:00:00,default_grid,0.25,610,simulated
```

## 3. 推荐数据表结构

### 3.1 碳强度与绿电占比表

建议文件：

```text
data/grid_carbon_timeseries.csv
```

字段：

```text
timestamp
grid_area
grid_green_ratio
carbon_intensity_g_per_kwh
marginal_emission_g_per_kwh
wind_mw
solar_mw
hydro_mw
thermal_mw
nuclear_mw
biomass_mw
load_mw
source
```

字段说明：

```text
timestamp                       时间戳
grid_area                       电网区域或省份
grid_green_ratio                绿电占比，0-1
carbon_intensity_g_per_kwh      平均碳强度
marginal_emission_g_per_kwh     边际碳强度，可选
wind_mw                         风电出力
solar_mw                        光伏出力
hydro_mw                        水电出力
thermal_mw                      火电出力
nuclear_mw                      核电出力
biomass_mw                      生物质出力
load_mw                         负荷
source                          数据来源，如 api/grid/estimated/simulated
```

最小可用字段：

```text
timestamp
grid_green_ratio
carbon_intensity_g_per_kwh
source
```

### 3.2 电源结构表

如果项目拿到的是电源出力而不是直接碳强度，建议保存：

```text
data/grid_generation_mix.csv
```

字段：

```text
timestamp
grid_area
coal_mw
gas_mw
oil_mw
wind_mw
solar_mw
hydro_mw
nuclear_mw
biomass_mw
import_mw
export_mw
load_mw
```

然后由程序计算：

```text
grid_green_ratio
carbon_intensity_g_per_kwh
```

## 4. 项目接入方案

### 4.1 新增统一数据提供器

建议新增模块：

```text
governance_core/grid_signal_provider.py
```

推荐接口：

```python
class GridSignalProvider:
    def get_latest(self):
        return {
            "timestamp": "...",
            "grid_area": "default_grid",
            "grid_green_ratio": 0.55,
            "carbon_intensity_g_per_kwh": 346.12,
            "source": "csv"
        }

    def get_forecast(self, hours=24):
        ...
```

支持三种模式：

```text
csv        从 data/grid_carbon_timeseries.csv 读取
api        从 Electricity Maps / WattTime 等接口读取
estimated  根据电源结构和排放因子估算
```

### 4.2 与现有 carbon_accounting.py 对接

当前项目中的：

```text
governance_core/carbon_accounting.py
```

已经支持根据 `grid_green_ratio` 推算一个简化碳强度：

```text
carbon_intensity = default_grid_intensity * (1 - 0.85 * grid_green_ratio)
```

该公式适合演示，但不建议作为正式结果。

后续建议改为：

```text
优先使用 carbon_intensity_g_per_kwh
如果没有，再使用 grid_green_ratio 估算
```

推荐优先级：

```text
1. API 或电网提供的 carbon_intensity_g_per_kwh
2. 根据电源结构和排放因子估算
3. 根据 grid_green_ratio 粗略估算
```

### 4.3 与调度模块对接

调度状态建议增加：

```text
current_carbon_intensity
carbon_intensity_forecast_H
grid_green_ratio
green_ratio_forecast_H
```

如果做 EV 充电时移优化，建议使用未来窗口：

```text
[CI_t, CI_t+1, ..., CI_t+H]
```

这样调度器可以判断：

- 当前是否高碳；
- 未来是否存在低碳窗口；
- 是否应该延迟充电；
- 是否应在低碳时段提前吸纳绿电。

## 5. 本项目建议落地步骤

### 第一步：先使用本地 CSV

创建：

```text
data/grid_carbon_timeseries.csv
```

先用模拟数据跑通完整链路。

### 第二步：实现 GridSignalProvider

新增：

```text
governance_core/grid_signal_provider.py
```

让 `run_governance_demo.py` 和 `carbon_accounting.py` 不再手写：

```python
grid_green_ratio = 0.55
```

而是改为：

```python
signal = provider.get_latest()
grid_green_ratio = signal["grid_green_ratio"]
carbon_intensity = signal["carbon_intensity_g_per_kwh"]
```

### 第三步：替换为真实 API 或电网授权数据

接口稳定后，替换 provider 的数据源即可，不需要改调度、合约和结算代码。

### 第四步：加入预测窗口

为低碳调度增加未来 24 小时或 72 小时预测：

```text
carbon_intensity_forecast
green_ratio_forecast
```

## 6. 数据质量校验

读取实时碳强度和绿电占比时，建议校验：

```text
0 <= grid_green_ratio <= 1
carbon_intensity_g_per_kwh >= 0
timestamp 不为空
同一 grid_area 内 timestamp 不重复
时间间隔稳定，例如 15 min / 1 h
```

异常处理建议：

- 缺失小于 2 个时间点：线性插值；
- 长时间缺失：使用最近可用值并标记 `source = fallback`；
- 碳强度异常为负：置为空并触发告警；
- 绿电占比超过 1：裁剪到 1，并记录异常。

## 7. 当前项目中的临时方案

当前 `run_governance_demo.py` 使用：

```python
grid_green_ratio = 0.55
```

并由 `CarbonAccountingService` 估算：

```python
carbon_intensity_g_per_kwh = 346.12
```

这是演示用默认值。后续应替换为：

```text
data/grid_carbon_timeseries.csv
```

或外部实时 API。

## 8. 结论

对于本项目，建议采用分阶段方案：

```text
短期：本地 CSV 模拟时序，快速打通流程
中期：用电源结构和排放因子估算碳强度
长期：接入 Electricity Maps、WattTime 或电网授权接口
工程部署：优先使用电网侧直接提供的碳强度与新能源出力预测
```

这样可以兼顾项目可运行性、算法验证需求和未来真实工程接入能力。
