"""
VPP-EV LCA 碳核算系统 — pytest 共享 fixture
=============================================
提供 mock 气象数据、测试参数等共享基础设施。
"""
import os

# 签名断言密钥：测试统一注入确定性密钥（>=32 字符），避免依赖硬编码回退。
# 任何 test_*.py 缺省即可信任此 key；显式 monkeypatch 可覆盖。
os.environ.setdefault("LCA_SIGNING_KEY", "test-only-" + "0" * 32)

import numpy as np  # noqa: E402  (env 先于 numpy/pandas 导入以覆盖签名密钥)
import pandas as pd  # noqa: E402
import pytest  # noqa: E402


# ============================================
# Mock 气象数据 fixture
# ============================================

@pytest.fixture
def mock_weather_june():
    """合成6月24h气象数据 (不需要NASA API)。

    物理特征:
    - 温度: 20-35°C 正弦日变化 (峰值14时)
    - 风速: 2-8 m/s 有一定波动
    - 辐照: 0-800 W/m² 白天高夜间为0
    """
    hours = np.arange(24)
    np.random.seed(42)

    # 温度: 正弦日变化, 峰值在14时
    temp = 27.5 + 7.5 * np.sin((hours - 8) * np.pi / 12)

    # 风速: 10m高度, 有日变化和随机波动
    wind_10m = 4.0 + 2.5 * np.sin((hours - 14) * np.pi / 12) + np.random.normal(0, 0.5, 24)
    wind_10m = np.clip(wind_10m, 0.5, 12.0)

    # 辐照: 白天有值夜间为0, 峰值在12时
    irradiance = np.zeros(24)
    daylight_hours = hours[(hours >= 5) & (hours < 19)]
    irradiance[daylight_hours] = 800 * np.sin((daylight_hours - 5) * np.pi / 14)
    irradiance = np.clip(irradiance, 0, 900)

    # 构造完整月数据 (30天), 只用第15天
    rows = []
    for day in range(1, 31):
        for h in range(24):
            rows.append({
                'YEAR': 2025, 'MO': 6, 'DY': day, 'HR': h,
                'T2M': temp[h] + np.random.normal(0, 0.5),
                'WS10M': wind_10m[h] + np.random.normal(0, 0.3),
                'ALLSKY_SFC_SW_DWN': max(0, irradiance[h] + np.random.normal(0, 20)),
            })
    df = pd.DataFrame(rows)
    df['DT_UTC'] = pd.to_datetime(df[['YEAR', 'MO', 'DY', 'HR']].rename(
        columns={'YEAR': 'year', 'MO': 'month', 'DY': 'day', 'HR': 'hour'}))
    df['DT_BJT'] = df['DT_UTC'] + pd.Timedelta(hours=8)
    df['Local_MO'] = df['DT_BJT'].dt.month
    df['Local_DY'] = df['DT_BJT'].dt.day
    df['Local_HR'] = df['DT_BJT'].dt.hour
    return df[df['Local_MO'] == 6].reset_index(drop=True)


@pytest.fixture
def mock_weather_december():
    """合成12月24h气象数据 — 冬季低温场景。"""
    hours = np.arange(24)
    np.random.seed(99)

    # 温度: 0-10°C
    temp = 5.0 + 5.0 * np.sin((hours - 8) * np.pi / 12)

    # 风速: 冬季偏大
    wind_10m = 5.0 + 3.0 * np.sin((hours - 14) * np.pi / 12) + np.random.normal(0, 0.8, 24)
    wind_10m = np.clip(wind_10m, 0.5, 15.0)

    # 辐照: 冬季弱, 日照时间短
    irradiance = np.zeros(24)
    daylight_hours = hours[(hours >= 7) & (hours < 17)]
    irradiance[daylight_hours] = 500 * np.sin((daylight_hours - 7) * np.pi / 10)
    irradiance = np.clip(irradiance, 0, 600)

    rows = []
    for day in range(1, 32):
        for h in range(24):
            rows.append({
                'YEAR': 2025, 'MO': 12, 'DY': day, 'HR': h,
                'T2M': temp[h] + np.random.normal(0, 0.5),
                'WS10M': wind_10m[h] + np.random.normal(0, 0.3),
                'ALLSKY_SFC_SW_DWN': max(0, irradiance[h] + np.random.normal(0, 15)),
            })
    df = pd.DataFrame(rows)
    df['DT_UTC'] = pd.to_datetime(df[['YEAR', 'MO', 'DY', 'HR']].rename(
        columns={'YEAR': 'year', 'MO': 'month', 'DY': 'day', 'HR': 'hour'}))
    df['DT_BJT'] = df['DT_UTC'] + pd.Timedelta(hours=8)
    df['Local_MO'] = df['DT_BJT'].dt.month
    df['Local_DY'] = df['DT_BJT'].dt.day
    df['Local_HR'] = df['DT_BJT'].dt.hour
    return df[df['Local_MO'] == 12].reset_index(drop=True)


@pytest.fixture
def nbs_stats_june():
    """6月电力统计数据。"""
    return {'Total_GWh': 80.9, 'Coal_GWh': 77.1, 'Wind_GWh': 2.9, 'Solar_GWh': 0.9}


@pytest.fixture
def nbs_stats_december():
    """12月电力统计数据。"""
    return {'Total_GWh': 70.3, 'Coal_GWh': 67.0, 'Wind_GWh': 1.8, 'Solar_GWh': 1.5}


@pytest.fixture
def lca_batch_results(mock_weather_june, nbs_stats_june):
    """Generate LCA batch results in memory (no disk CSV).

    Returns BatchLcaResult with all 4 scenarios.
    """
    from carbon_trust.engine.cef_curve import generate_dynamic_carbon_curve
    from carbon_trust.engine.batch_engine import run_batch_lca
    from infrastructure.api.composition import create_lca_pipeline

    # Generate CEF curve using v4 function (24-point hourly)
    # Avoids tenacity dependency from v5 realtime_source
    cef_hourly = generate_dynamic_carbon_curve(mock_weather_june, nbs_stats_june, 15)

    # Create pipeline with default implementations
    pipeline = create_lca_pipeline()

    # Run batch LCA
    result = run_batch_lca(
        cef_curve=cef_hourly,
        accounting_date="2025-06-15",
        grader=pipeline.grader,
        assessor=pipeline.assessor,
        registry=pipeline.registry,
        chain_builder=pipeline.chain_builder,
        scenarios=['Office', 'Residential', 'Commercial', 'Highway'],
        run_sensitivity=False,
        verbose=False,
    )
    return result


@pytest.fixture
def typical_charging_session():
    """典型充电 session 数据 (单个Episode)。"""
    n_points = 20
    np.random.seed(42)
    times = np.linspace(36000, 45000, n_points)  # 10:00 - 12:30
    power = np.linspace(30, 45, n_points) + np.random.normal(0, 1, n_points)
    current = power / 380.0 * 1000  # 简化I=P/U
    return pd.DataFrame({
        'Episode_ID': np.full(n_points, 1),
        'TimeOfDay_s': times,
        'Power_kW': power,
        'Current_A': current,
        'Charger_Type_Code': np.full(n_points, 2),  # 快充
        'Rated_Power_kW': np.full(n_points, 60.0),
    })


@pytest.fixture
def charging_session_with_soc():
    """含SOC字段的充电session数据。"""
    n_points = 20
    np.random.seed(42)
    times = np.linspace(36000, 45000, n_points)
    power = np.linspace(30, 45, n_points) + np.random.normal(0, 1, n_points)
    current = power / 380.0 * 1000
    soc = np.linspace(30, 80, n_points)  # SOC从30%充到80%
    return pd.DataFrame({
        'Episode_ID': np.full(n_points, 1),
        'TimeOfDay_s': times,
        'Power_kW': power,
        'Current_A': current,
        'Charger_Type_Code': np.full(n_points, 2),
        'Rated_Power_kW': np.full(n_points, 60.0),
        'SOC_percent': soc,
    })


@pytest.fixture
def cross_midnight_session():
    """跨午夜充电session数据。"""
    n_points = 20
    np.random.seed(42)
    # 从23:00到01:00 (跨午夜)
    times_before = np.linspace(82800, 86399, n_points // 2)  # 23:00 - 23:59
    times_after = np.linspace(0, 3600, n_points // 2)        # 00:00 - 01:00
    times = np.concatenate([times_before, times_after])
    power = np.full(n_points, 40.0) + np.random.normal(0, 1, n_points)
    current = power / 380.0 * 1000
    return pd.DataFrame({
        'Episode_ID': np.full(n_points, 1),
        'TimeOfDay_s': times,
        'Power_kW': power,
        'Current_A': current,
        'Charger_Type_Code': np.full(n_points, 2),
        'Rated_Power_kW': np.full(n_points, 60.0),
    })
