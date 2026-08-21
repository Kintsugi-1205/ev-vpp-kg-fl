"""5-minute resolution CEF (Carbon Emission Factor) curve generation.

Generates 288-point (5-min resolution) daily carbon intensity curves by
combining:
  - Wind physics models (height extrapolation, air density correction)
  - Solar physics models (PV temperature degradation, IEC 61853)
  - Load profile (288-point regional shapes)
  - Residual load decomposition (coal/gas/nuclear/hydro)
  - Circular Gaussian smoothing (σ=15min for 5-min resolution)

v5.0 upgrade: Replaces v4's 24-point hourly curve with 288-point 5-min
resolution for real-time VPP-EV LCA calculations.
"""

from typing import Optional
import calendar
import logging
import warnings
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from scipy.interpolate import PchipInterpolator

from infrastructure.config.constants import (
    WIND_HUB_HEIGHT_M, WIND_MEASUREMENT_HEIGHT_M, WIND_SHEAR_ALPHA,
    PV_TEMP_COEFF, PV_STC_TEMP, PV_SYSTEM_EFF,
    AIR_DENSITY_REF, AIR_TEMP_REF_K,
    SHANGHAI_DAYLIGHT, CURTAILMENT_WIND, CURTAILMENT_SOLAR,
    RESIDUAL_LOAD_MIX, RESIDUAL_TOTAL_SHARE, GEN_WIND_CEF_LIFECYCLE,
    GEN_SOLAR_CEF_LIFECYCLE, FOSSIL_SHARE_IN_CONSUMPTION,
    FOSSIL_WEIGHTED_CEF, CONSUMPTION_AVG_CEF, BASELOAD_NONFOSSIL_CEF,
    MEF_CONFIG, MEF_BASE,
)
from infrastructure.data_sources.load_profiles import compute_load_profile_5min
from infrastructure.data_sources import REGION_REGISTRY
from carbon_trust.engine.physical_models import circular_smooth

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Time resolution
RESOLUTION_MINUTES = 5
POINTS_PER_DAY = 288  # 24 * 60 / 5

# Wind turbine cut-in/rated/cut-out speeds (m/s)
WIND_CUT_IN = 3.0
WIND_RATED = 12.0
WIND_CUT_OUT = 25.0

# Smoothing parameters (v5.0: σ=15min = 3 points at 5-min resolution)
SMOOTHING_SIGMA_POINTS = 3  # σ = 15 minutes / 5 minutes = 3 points
SMOOTHING_KERNEL_HALF = 9  # ±45 minutes = ±9 points

# East China Grid typical normalised daily load shape (24 hours, Beijing Time).
# Peak: 14-17h, Valley: 3-5h.
# Source: China Electricity Council, East China Grid typical daily load curve.
_EAST_CHINA_LOAD_SHAPE = np.array(
    [
        0.55, 0.50, 0.48, 0.47, 0.46, 0.48, 0.58, 0.70,
        0.78, 0.85, 0.92, 0.95, 0.90, 0.88, 0.93, 0.97,
        1.00, 0.95, 0.85, 0.78, 0.72, 0.65, 0.60, 0.55,
    ]
)


def compute_load_profile_hourly(
    monthly_total_gwh: float,
    day: int,
    month: int,
    year: Optional[int] = None,
) -> np.ndarray:
    """Return 24 hourly total-generation values (kW) for a given day.

    Scales a typical East China Grid daily load curve so that the monthly
    total matches *monthly_total_gwh*.  Uses calendar-aware day count for
    the conversion.

    This fixes the Green_Ratio flatness bug: the existing system divides
    hourly renewable generation by a single monthly average to compute
    Green_Ratio, yielding a nearly-constant denominator.  By providing
    hourly-varying total generation, the denominator now fluctuates
    realistically.

    Args:
        monthly_total_gwh: Total generation for the month in GWh.
        day: Day of month (1-based, unused in current shape model but
            reserved for future day-type differentiation).
        month: Month number (1-12, reserved for seasonal shape selection).
        year: Optional year for calendar validation.

    Returns:
        np.ndarray of shape (24,) with hourly generation in kW.
    """
    if year is not None:
        num_days = calendar.monthrange(year, month)[1]
    else:
        # Fallback: use month alone to infer typical day count
        _DAYS_IN_MONTH = {1: 31, 2: 28, 3: 31, 4: 30, 5: 31, 6: 30,
                          7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}
        num_days = _DAYS_IN_MONTH.get(month, 30)

    # Total monthly energy in kWh
    monthly_total_kwh = monthly_total_gwh * 1e6

    # Average hourly generation across the whole month
    total_hours = num_days * 24
    avg_hourly_kw = monthly_total_kwh / total_hours

    # Normalise shape so its mean equals 1.0, then scale
    shape = _EAST_CHINA_LOAD_SHAPE / _EAST_CHINA_LOAD_SHAPE.mean()

    return shape * avg_hourly_kw


# ---------------------------------------------------------------------------
# Main CEF Curve Generation
# ---------------------------------------------------------------------------

def generate_realtime_carbon_curve(
    weather_df: pd.DataFrame,
    power_data: dict,
    target_date: str,
    region: str = "cn-east-shanghai",
    resolution_minutes: int = RESOLUTION_MINUTES,
    em_data_package=None,  # 新增: ElectricityMap 数据包
    em_curtailment=None,  # 新增: EM 弃风弃光率 {'wind': 0.04, 'solar': 0.02}
) -> pd.DataFrame:
    """Generate 5-minute resolution carbon intensity curve for a day.

    Args:
        weather_df: NASA POWER weather data with columns:
            - Local_HR (0-23)
            - T2M (2m temperature, °C)
            - WS10M (10m wind speed, m/s)
            - ALLSKY_SFC_SW_DWN (solar irradiance, W/m²)
        power_data: Monthly power statistics with keys:
            - Total_GWh, Coal_GWh, Wind_GWh, Solar_GWh
        target_date: Date string "YYYY-MM-DD"
        region: Region identifier (e.g., "cn-east-shanghai")
        resolution_minutes: Time resolution (default 5)
        em_data_package: ElectricityMap data package (optional)
        em_curtailment: EM curtailment rates {'wind': 0.04, 'solar': 0.02} (optional)

    Returns:
        DataFrame with 288 rows (5-min resolution) and columns:
          - Timestamp (5-min intervals)
          - T2M, WS10M, Irradiance (interpolated weather)
          - CEF_Gen_g_kWh, CEF_Consumption_g_kWh, CEF_MEF_g_kWh
          - Green_Ratio, Load_Factor
          - CF_Coal_Frac, CF_Gas_Frac, CF_Nuclear_Frac, CF_Hydro_Frac,
            CF_Wind_Frac, CF_Solar_Frac
    """
    # Parse target date
    year, month, day = map(int, target_date.split("-"))

    # Filter weather data for target day
    day_mask = (
        (weather_df["Local_MO"] == month) &
        (weather_df["Local_DY"] == day)
    )
    df_day = weather_df[day_mask].copy()

    if df_day.empty:
        # Fallback: use available data
        df_day = weather_df.head(24).copy()

    # Step 1: Interpolate weather data to 5-min resolution
    df_5min = _interpolate_weather_to_5min(df_day, target_date, region)

    # Step 2: Calculate wind power (5-min resolution)
    P_wind_kw = _calculate_wind_power_5min(
        df_5min, power_data, month, year,
        curtailment_rate=em_curtailment.get('wind') if em_curtailment else None
    )

    # Step 3: Calculate solar power (5-min resolution)
    P_solar_kw = _calculate_solar_power_5min(
        df_5min, power_data, month, year,
        curtailment_rate=em_curtailment.get('solar') if em_curtailment else None
    )

    # Step 4: Calculate load profile (5-min resolution)
    load_5min = compute_load_profile_5min(
        power_data["Total_GWh"], target_date, region
    )

    # Step 5: Calculate Green_Ratio
    df_5min["P_wind_kw"] = P_wind_kw
    df_5min["P_solar_kw"] = P_solar_kw
    df_5min["Load_kw"] = load_5min

    df_5min["Green_Ratio"] = np.clip(
        (P_wind_kw + P_solar_kw) / load_5min, 0.0, 1.0
    )

    # Step 6: Calculate Load_Factor
    avg_load = load_5min.mean()
    df_5min["Load_Factor"] = load_5min / avg_load if avg_load > 0 else 1.0

    # Step 7: Residual load decomposition
    P_total_kw = load_5min
    P_renewable_kw = P_wind_kw + P_solar_kw
    P_residual_kw = np.maximum(P_total_kw - P_renewable_kw, 0)

    # 优先使用 ElectricityMap 真实电力结构数据
    if em_data_package is not None and em_data_package.electricity_mix:
        logger.info("Using ElectricityMap real-time electricity mix data")
        mix_result = em_data_package.electricity_mix[0]
        mix_breakdown = mix_result.production_breakdown
        total_em_mw = mix_result.total_production
        
        if total_em_mw > 0:
            residual_mix = {
                'coal': mix_breakdown.get('coal', 0) / total_em_mw,
                'gas': mix_breakdown.get('gas', 0) / total_em_mw,
                'nuclear': mix_breakdown.get('nuclear', 0) / total_em_mw,
                'hydro': mix_breakdown.get('hydro', 0) / total_em_mw,
            }
        else:
            region_config = REGION_REGISTRY.get(region, {})
            residual_mix = region_config.get("residual_mix", {
                "coal": 0.72, "gas": 0.16, "nuclear": 0.08, "hydro": 0.04
            })
    else:
        region_config = REGION_REGISTRY.get(region, {})
        residual_mix = region_config.get("residual_mix", {
            "coal": 0.72, "gas": 0.16, "nuclear": 0.08, "hydro": 0.04
        })

    # Carbon flow fractions
    total_gen = P_total_kw.sum()
    if total_gen > 0:
        cf_wind = P_wind_kw.sum() / total_gen
        cf_solar = P_solar_kw.sum() / total_gen
        cf_coal = cf_solar * 0  # Will be recalculated below
        cf_gas = 0
        cf_nuclear = 0
        cf_hydro = 0

        # Residual decomposition
        cf_coal = residual_mix.get("coal", 0.72) * (P_residual_kw.sum() / total_gen)
        cf_gas = residual_mix.get("gas", 0.16) * (P_residual_kw.sum() / total_gen)
        cf_nuclear = residual_mix.get("nuclear", 0.08) * (P_residual_kw.sum() / total_gen)
        cf_hydro = residual_mix.get("hydro", 0.04) * (P_residual_kw.sum() / total_gen)

        # Normalize
        total_cf = cf_wind + cf_solar + cf_coal + cf_gas + cf_nuclear + cf_hydro
        if total_cf > 0:
            cf_wind /= total_cf
            cf_solar /= total_cf
            cf_coal /= total_cf
            cf_gas /= total_cf
            cf_nuclear /= total_cf
            cf_hydro /= total_cf
    else:
        cf_wind = cf_solar = cf_coal = cf_gas = cf_nuclear = cf_hydro = 0

    # Per-timestep fractions (proportional to total)
    n_points = len(df_5min)
    df_5min["CF_Wind_Frac"] = np.full(n_points, cf_wind)
    df_5min["CF_Solar_Frac"] = np.full(n_points, cf_solar)
    df_5min["CF_Coal_Frac"] = np.full(n_points, cf_coal)
    df_5min["CF_Gas_Frac"] = np.full(n_points, cf_gas)
    df_5min["CF_Nuclear_Frac"] = np.full(n_points, cf_nuclear)
    df_5min["CF_Hydro_Frac"] = np.full(n_points, cf_hydro)

    # Step 8: Calculate CEF (three perspectives)
    # Source-specific lifecycle CEFs
    source_cefs = region_config.get("source_cefs", {
        "coal": 852.5, "gas": 460.0, "nuclear": 12.6,
        "hydro": 24.0, "wind": 12.1, "solar": 44.0
    })

    # Generation-side AEF
    cef_gen = (
        cf_coal * source_cefs.get("coal", 852.5) +
        cf_gas * source_cefs.get("gas", 460.0) +
        cf_nuclear * source_cefs.get("nuclear", 12.6) +
        cf_hydro * source_cefs.get("hydro", 24.0) +
        cf_wind * source_cefs.get("wind", 12.1) +
        cf_solar * source_cefs.get("solar", 44.0)
    )

    # Consumption-side AEF (approximation: 85% of gen-side)
    cef_con = cef_gen * 0.85

    # Marginal Emission Factor (MEF)
    # MEF ≈ weighted average of marginal units (coal + gas)
    coal_cef = source_cefs.get("coal", 852.5)
    gas_cef = source_cefs.get("gas", 460.0)
    cef_mef = coal_cef * 0.85 + gas_cef * 0.15

    # Apply to all timesteps
    df_5min["CEF_Gen_g_kWh"] = np.full(n_points, cef_gen)
    df_5min["CEF_Consumption_g_kWh"] = np.full(n_points, cef_con)
    df_5min["CEF_MEF_g_kWh"] = np.full(n_points, cef_mef)

    # Step 9: Circular smoothing (σ=15min = 3 points)
    for col in ["CEF_Gen_g_kWh", "CEF_Consumption_g_kWh", "CEF_MEF_g_kWh",
                "Green_Ratio", "CF_Coal_Frac", "CF_Gas_Frac",
                "CF_Nuclear_Frac", "CF_Hydro_Frac", "CF_Wind_Frac", "CF_Solar_Frac"]:
        if col in df_5min.columns:
            df_5min[col] = _circular_smooth_5min(df_5min[col].values)

    # Clip Green_Ratio to [0, 1]
    df_5min["Green_Ratio"] = df_5min["Green_Ratio"].clip(0.0, 1.0)

    return df_5min


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------

def _interpolate_weather_to_5min(
    df_hourly: pd.DataFrame,
    target_date: str,
    region: str,
) -> pd.DataFrame:
    """Interpolate hourly weather data to 5-min resolution using PCHIP."""
    # Create 5-min timestamps
    year, month, day = map(int, target_date.split("-"))

    region_config = REGION_REGISTRY.get(region, {})
    utc_offset_str = region_config.get("utc_offset", "+08:00")

    # Parse UTC offset
    sign = 1 if utc_offset_str[0] == '+' else -1
    offset_hours = int(utc_offset_str[1:3])
    tz_offset = timezone(timedelta(hours=sign * offset_hours))

    base_time = datetime(year, month, day, tzinfo=tz_offset)
    timestamps_5min = [
        base_time + timedelta(minutes=i * RESOLUTION_MINUTES)
        for i in range(POINTS_PER_DAY)
    ]

    df_5min = pd.DataFrame({"Timestamp": timestamps_5min})

    # Interpolate each weather variable
    hours = df_hourly["Local_HR"].values

    for col, method in [("T2M", "pchip"), ("WS10M", "pchip"),
                         ("ALLSKY_SFC_SW_DWN", "pchip")]:
        if col not in df_hourly.columns:
            continue

        values = df_hourly[col].values

        if len(hours) >= 2:
            try:
                interpolator = PchipInterpolator(hours, values)
                hours_5min = np.arange(0, 24, RESOLUTION_MINUTES / 60.0)
                interpolated = interpolator(hours_5min[:POINTS_PER_DAY])
            except Exception:
                # Fallback: repeat hourly values
                interpolated = np.repeat(values, 12)[:POINTS_PER_DAY]
        else:
            interpolated = np.full(POINTS_PER_DAY, values[0] if len(values) > 0 else 0)

        col_name = "Irradiance" if col == "ALLSKY_SFC_SW_DWN" else col
        df_5min[col_name] = interpolated

    # Ensure irradiance is non-negative
    if "Irradiance" in df_5min.columns:
        df_5min["Irradiance"] = df_5min["Irradiance"].clip(lower=0)

    return df_5min


def _calculate_wind_power_5min(
    df_5min: pd.DataFrame,
    power_data: dict,
    month: int,
    year: int,
    curtailment_rate: Optional[float] = None,
) -> np.ndarray:
    """Calculate wind power at 5-min resolution."""
    ws10m = df_5min["WS10M"].values

    # Height extrapolation (10m → 100m hub height)
    v_hub = ws10m * (WIND_HUB_HEIGHT_M / WIND_MEASUREMENT_HEIGHT_M) ** WIND_SHEAR_ALPHA

    # Air density correction
    t2m = df_5min["T2M"].values
    air_density_ratio = 288.15 / (t2m + 273.15)

    # Wind power (cubic relationship)
    P_wind_raw = np.where(
        (v_hub >= WIND_CUT_IN) & (v_hub < WIND_RATED),
        v_hub ** 3 * air_density_ratio,
        np.where(
            v_hub >= WIND_RATED,
            WIND_RATED ** 3 * air_density_ratio,
            0.0
        )
    )

    # Cut-out at very high wind speeds
    P_wind_raw = np.where(v_hub >= WIND_CUT_OUT, 0.0, P_wind_raw)

    # K-Factor calibration
    num_days = calendar.monthrange(year, month)[1]

    # Monthly wind energy from power data
    wind_month_kwh = power_data.get("Wind_GWh", 0) * 1e6
    if wind_month_kwh > 0:
        # P_wind_raw is for ONE day (24 hours interpolated to 5-min)
        # Daily theoretical output = mean power * 24 hours
        daily_wind_kwh = P_wind_raw.mean() * 24
        
        # Monthly theoretical = daily * num_days
        P_wind_monthly_theoretical = daily_wind_kwh * num_days
        
        k_wind = wind_month_kwh / P_wind_monthly_theoretical if P_wind_monthly_theoretical > 0 else 1.0
        
        # Sanity check: K should be in reasonable range (0.01 to 100)
        if k_wind < 0.01 or k_wind > 100:
            logger.warning(
                f"Wind K-Factor out of range: {k_wind:.2f}. "
                f"Wind_GWh={wind_month_kwh/1e6:.1f}, daily_theoretical={daily_wind_kwh:.1f} kWh, "
                f"monthly_theoretical={P_wind_monthly_theoretical:.1f} kWh"
            )
    else:
        k_wind = 1.0

    # Apply K-Factor and curtailment (use EM rate if provided, else default 4%)
    curtailment_wind = curtailment_rate if curtailment_rate is not None else 0.04
    P_wind_kw = P_wind_raw * k_wind * (1 - curtailment_wind)

    return P_wind_kw


def _calculate_solar_power_5min(
    df_5min: pd.DataFrame,
    power_data: dict,
    month: int,
    year: int,
    curtailment_rate: Optional[float] = None,
) -> np.ndarray:
    """Calculate solar power at 5-min resolution."""
    irradiance = df_5min["Irradiance"].values

    # Nighttime filtering (based on month)
    # Use daylight hours from params
    daylight_hours = {
        1: (7, 17), 2: (7, 18), 3: (6, 18), 4: (6, 18),
        5: (5, 19), 6: (5, 19), 7: (5, 19), 8: (6, 18),
        9: (6, 18), 10: (6, 17), 11: (7, 17), 12: (7, 17),
    }
    sunrise, sunset = daylight_hours.get(month, (6, 18))

    # Get hour from timestamp
    hours = np.array([ts.hour + ts.minute / 60.0 for ts in df_5min["Timestamp"]])
    night_mask = (hours < sunrise) | (hours >= sunset)
    irradiance = np.where(night_mask, 0.0, irradiance)

    # Temperature degradation (IEC 61853)
    t2m = df_5min["T2M"].values
    pv_temp_factor = 1.0 + PV_TEMP_COEFF * (t2m - PV_STC_TEMP)
    pv_temp_factor = np.clip(pv_temp_factor, 0.5, 1.2)

    # Solar power
    P_solar_raw = irradiance * PV_SYSTEM_EFF * pv_temp_factor

    # K-Factor calibration
    num_days = calendar.monthrange(year, month)[1]

    solar_month_kwh = power_data.get("Solar_GWh", 0) * 1e6
    if solar_month_kwh > 0:
        hours_in_month = num_days * 24
        P_solar_monthly_theoretical = P_solar_raw.mean() * hours_in_month
        k_solar = solar_month_kwh / P_solar_monthly_theoretical if P_solar_monthly_theoretical > 0 else 1.0
    else:
        k_solar = 1.0

    # Apply K-Factor and curtailment (use EM rate if provided, else default 2%)
    curtailment_solar = curtailment_rate if curtailment_rate is not None else 0.02
    P_solar_kw = P_solar_raw * k_solar * (1 - curtailment_solar)

    return P_solar_kw


def _circular_smooth_5min(values: np.ndarray) -> np.ndarray:
    """Apply circular Gaussian smoothing to 5-min resolution data.

    σ = 15 minutes = 3 points at 5-min resolution.
    Kernel half-width = 9 points (±45 minutes).
    """
    kernel_half = SMOOTHING_KERNEL_HALF
    sigma = SMOOTHING_SIGMA_POINTS

    # Create Gaussian kernel
    x = np.arange(-kernel_half, kernel_half + 1)
    kernel = np.exp(-0.5 * (x / sigma) ** 2)
    kernel = kernel / kernel.sum()

    # Circular padding
    padded = np.concatenate([values[-kernel_half:], values, values[:kernel_half]])

    # Convolve
    smoothed = np.convolve(padded, kernel, mode="valid")

    # Return original length
    return smoothed[:len(values)]


# ---------------------------------------------------------------------------
# Backward Compatibility: Downsample to Hourly
# ---------------------------------------------------------------------------

def downsample_5min_to_hourly(df_5min: pd.DataFrame) -> pd.DataFrame:
    """Downsample 5-min resolution CEF curve to hourly (v4 compatibility).

    Args:
        df_5min: DataFrame with 288 rows (5-min resolution)

    Returns:
        DataFrame with 24 rows (hourly resolution), v4-compatible format
    """
    df_hourly = df_5min.copy()
    df_hourly["Hour"] = df_hourly["Timestamp"].apply(lambda ts: ts.hour)

    # Aggregate by hour (mean)
    agg_cols = {
        "T2M": "mean",
        "WS10M": "mean",
        "Irradiance": "mean",
        "CEF_Gen_g_kWh": "mean",
        "CEF_Consumption_g_kWh": "mean",
        "CEF_MEF_g_kWh": "mean",
        "Green_Ratio": "mean",
        "Load_Factor": "mean",
        "CF_Coal_Frac": "mean",
        "CF_Gas_Frac": "mean",
        "CF_Nuclear_Frac": "mean",
        "CF_Hydro_Frac": "mean",
        "CF_Wind_Frac": "mean",
        "CF_Solar_Frac": "mean",
    }

    # Only aggregate columns that exist
    existing_cols = {k: v for k, v in agg_cols.items() if k in df_hourly.columns}

    df_result = df_hourly.groupby("Hour").agg(existing_cols).reset_index()

    # Rename to v4-compatible column names
    rename_map = {
        "CEF_Gen_g_kWh": "CEF_Gen_g_kWh",
        "CEF_Consumption_g_kWh": "CEF_Consumption_g_kWh",
        "CEF_MEF_g_kWh": "CEF_MEF_g_kWh",
    }

    return df_result


# ---------------------------------------------------------------------------
# V4: 24-point hourly CEF curve (for batch LCA engine)
# ---------------------------------------------------------------------------

def generate_dynamic_carbon_curve(
    df_weather: pd.DataFrame,
    power_data: dict,
    target_day: int,
) -> pd.DataFrame:
    """Generate a 24-point hourly carbon emission factor curve (v4 engine).

    Combines wind/solar physics models with residual load decomposition to
    produce per-hour CEF values for all three perspectives (Gen/Consumption/MEF)
    plus carbon-flow fractions.

    Args:
        df_weather: NASA POWER hourly DataFrame with T2M, WS10M, ALLSKY_SFC_SW_DWN,
                    Local_MO, Local_DY, Local_HR, YEAR columns.
        power_data: Dict with Total_GWh, Wind_GWh, Solar_GWh keys.
        target_day: Day of month (1–31) to extract.

    Returns:
        24-row DataFrame with Hour, T2M, CEF_Gen_g_kWh, CEF_Consumption_g_kWh,
        CEF_MEF_g_kWh, Green_Ratio, Load_Factor, CF_*_Frac columns.

    .. deprecated:: 5.0
        Use :func:`generate_realtime_carbon_curve` instead, which provides
        288-point 5-minute resolution curves for real-time VPP-EV LCA calculations.
        This function will be removed in v6.0.
    """
    warnings.warn(
        "generate_dynamic_carbon_curve is deprecated since v5.0 and will be "
        "removed in v6.0. Use generate_realtime_carbon_curve instead for "
        "288-point 5-minute resolution curves.",
        DeprecationWarning,
        stacklevel=2,
    )

    print(f"[2/7] 执行多电源物理降维分解 (含弃风弃光修正 + 风电物理修正 + 光伏温度衰减)...")
    df = df_weather.copy()
    if target_day < 1 or target_day > 31:
        print(f"  [错误] 日期天数 {target_day} 不合法，应为 1-31")
        return pd.DataFrame()

    V_10m = df['WS10M'].clip(lower=0)
    V_hub = V_10m * (WIND_HUB_HEIGHT_M / WIND_MEASUREMENT_HEIGHT_M) ** WIND_SHEAR_ALPHA
    T_K = df['T2M'] + 273.15
    air_density_ratio = AIR_TEMP_REF_K / T_K

    df['P_wind_raw'] = np.where(
        (V_hub < 3.0) | (V_hub >= 25.0), 0,
        np.where(V_hub >= 12.0, 12.0**3, V_hub**3)) * air_density_ratio

    irradiance = df['ALLSKY_SFC_SW_DWN'].clip(lower=0)
    month = int(df['Local_MO'].iloc[0])
    sunrise_h, sunset_h = SHANGHAI_DAYLIGHT.get(month, (6, 18))
    night_mask = (df['Local_HR'] < sunrise_h) | (df['Local_HR'] >= sunset_h)
    irradiance = irradiance.where(~night_mask, 0.0)
    temp_c = df['T2M']
    pv_temp_factor = (1.0 + PV_TEMP_COEFF * (temp_c - PV_STC_TEMP)).clip(lower=0.5)
    df['P_solar_raw'] = irradiance * PV_SYSTEM_EFF * pv_temp_factor

    K_wind = (power_data['Wind_GWh'] * 1e6) / (df['P_wind_raw'].sum() or 1)
    K_solar = (power_data['Solar_GWh'] * 1e6) / (df['P_solar_raw'].sum() or 1)

    if K_wind < 0.01 or K_wind > 1000:
        print(f"  [警告] K_wind={K_wind:.2f} 异常 (合理范围 0.01-1000)，数据可能有问题")
    if K_solar < 0.01 or K_solar > 1000:
        print(f"  [警告] K_solar={K_solar:.2f} 异常 (合理范围 0.01-1000)，数据可能有问题")

    year = int(df['YEAR'].iloc[0]) if 'YEAR' in df.columns else 2025
    hourly_total_kw = compute_load_profile_hourly(
        power_data['Total_GWh'], target_day, month, year)

    day_df = df[df['Local_DY'] == target_day].copy()
    day_df['P_wind_kw'] = day_df['P_wind_raw'] * K_wind * (1 - CURTAILMENT_WIND)
    day_df['P_solar_kw'] = day_df['P_solar_raw'] * K_solar * (1 - CURTAILMENT_SOLAR)
    day_df['Hourly_Total_kw'] = day_df['Local_HR'].map(lambda h: hourly_total_kw[int(h)])
    hourly_total = day_df['Hourly_Total_kw']

    P_residual = (hourly_total - day_df['P_wind_kw'] - day_df['P_solar_kw']).clip(
        lower=hourly_total * 0.2)

    P_residual_cef = sum(
        (mix['share'] / RESIDUAL_TOTAL_SHARE) * mix['cef_direct'] * mix['upstream_factor']
        for mix in RESIDUAL_LOAD_MIX.values())
    day_df['CEF_Gen_g_kWh'] = (
        day_df['P_wind_kw'] * GEN_WIND_CEF_LIFECYCLE
        + day_df['P_solar_kw'] * GEN_SOLAR_CEF_LIFECYCLE
        + P_residual * P_residual_cef
    ) / hourly_total

    gen_green_ratio = np.clip(
        (day_df['P_wind_kw'] + day_df['P_solar_kw']) / hourly_total, 0.0, 1.0)
    fossil_displaced = gen_green_ratio * FOSSIL_SHARE_IN_CONSUMPTION
    avoided_emissions = fossil_displaced * FOSSIL_WEIGHTED_CEF
    day_df['CEF_Consumption_g_kWh'] = np.maximum(
        CONSUMPTION_AVG_CEF - avoided_emissions,
        BASELOAD_NONFOSSIL_CEF,
    )

    gas_share_in_gen = 0.16
    gas_displaced = np.minimum(gen_green_ratio, gas_share_in_gen)
    coal_displaced = np.maximum(gen_green_ratio - gas_share_in_gen, 0) * 0.5
    mef_reduction = (gas_displaced * MEF_CONFIG['mef_gas_cef']
                     + coal_displaced * MEF_CONFIG['mef_coal_cef'])
    day_df['CEF_MEF_g_kWh'] = np.maximum(MEF_BASE - mef_reduction, MEF_BASE * 0.5)

    day_df['Green_Ratio'] = gen_green_ratio
    day_df['Load_Factor'] = np.clip(
        (P_residual + day_df['P_wind_kw'] + day_df['P_solar_kw'])
        / (hourly_total * 1.2), 0.1, 1.0)

    day_df['CF_Coal_Frac'] = (P_residual * 0.72 / RESIDUAL_TOTAL_SHARE) / hourly_total
    day_df['CF_Gas_Frac'] = (P_residual * 0.16 / RESIDUAL_TOTAL_SHARE) / hourly_total
    day_df['CF_Nuclear_Frac'] = (P_residual * 0.08 / RESIDUAL_TOTAL_SHARE) / hourly_total
    day_df['CF_Hydro_Frac'] = (P_residual * 0.04 / RESIDUAL_TOTAL_SHARE) / hourly_total
    day_df['CF_Wind_Frac'] = day_df['P_wind_kw'] / hourly_total
    day_df['CF_Solar_Frac'] = day_df['P_solar_kw'] / hourly_total

    frac_cols = ['CF_Coal_Frac', 'CF_Gas_Frac', 'CF_Nuclear_Frac',
                 'CF_Hydro_Frac', 'CF_Wind_Frac', 'CF_Solar_Frac']
    frac_sum = day_df[frac_cols].sum(axis=1).clip(lower=0.01)
    for col in frac_cols:
        day_df[col] = day_df[col] / frac_sum

    smooth_cols = ['CEF_Gen_g_kWh', 'CEF_Consumption_g_kWh', 'CEF_MEF_g_kWh',
                   'Green_Ratio'] + frac_cols
    for col in smooth_cols:
        day_df[col] = circular_smooth(day_df[col].values, sigma=1.2)
    day_df['Green_Ratio'] = day_df['Green_Ratio'].clip(0.0, 1.0)
    frac_sum2 = day_df[frac_cols].sum(axis=1).clip(lower=0.01)
    for col in frac_cols:
        day_df[col] = day_df[col] / frac_sum2

    return day_df[[
        'Local_HR', 'T2M',
        'CEF_Gen_g_kWh', 'CEF_Consumption_g_kWh', 'CEF_MEF_g_kWh',
        'Green_Ratio', 'Load_Factor',
        'CF_Coal_Frac', 'CF_Gas_Frac', 'CF_Nuclear_Frac',
        'CF_Hydro_Frac', 'CF_Wind_Frac', 'CF_Solar_Frac',
    ]].rename(columns={'Local_HR': 'Hour'})


# ---------------------------------------------------------------------------
# V5→V4 Adapter: Convert 288-point 5-min curve to 24-point hourly curve
# ---------------------------------------------------------------------------

def adapt_realtime_to_hourly(df_5min: pd.DataFrame) -> pd.DataFrame:
    """Convert 288-point 5-minute resolution CEF curve to 24-point hourly.

    Aggregates 5-minute data to hourly by taking the mean of each hour's
    12 data points. This adapter enables backward compatibility with
    batch_engine while allowing future migration to full 5-min resolution.

    Args:
        df_5min: 288-row DataFrame from generate_realtime_carbon_curve()
                 with columns: timestamp, CEF_Gen_g_kWh, CEF_Consumption_g_kWh,
                 CEF_MEF_g_kWh, Green_Ratio, Load_Factor, CF_*_Frac, T2M

    Returns:
        24-row DataFrame compatible with batch_engine's expected format:
        Hour (0-23), T2M, CEF_Gen_g_kWh, CEF_Consumption_g_kWh, CEF_MEF_g_kWh,
        Green_Ratio, Load_Factor, CF_*_Frac columns.
    """
    # Extract hour from timestamp (assuming 'timestamp' column exists)
    if 'timestamp' in df_5min.columns:
        df = df_5min.copy()
        df['Hour'] = pd.to_datetime(df['timestamp']).dt.hour
    elif 'Hour' in df_5min.columns:
        # Already has Hour column (e.g., from test data)
        df = df_5min.copy()
    else:
        # Assume rows are ordered by time, 12 rows per hour
        df = df_5min.copy()
        df['Hour'] = (pd.Series(df.index, index=df.index) // 12).clip(0, 23)

    # Columns to aggregate by mean
    agg_cols = [
        'CEF_Gen_g_kWh', 'CEF_Consumption_g_kWh', 'CEF_MEF_g_kWh',
        'Green_Ratio', 'Load_Factor', 'T2M',
        'CF_Coal_Frac', 'CF_Gas_Frac', 'CF_Nuclear_Frac',
        'CF_Hydro_Frac', 'CF_Wind_Frac', 'CF_Solar_Frac',
    ]

    # Filter to columns that exist
    agg_cols = [col for col in agg_cols if col in df.columns]

    # Group by hour and take mean
    df_hourly = df.groupby('Hour')[agg_cols].mean().reset_index()

    # Ensure all expected columns are present
    expected_cols = [
        'Hour', 'T2M',
        'CEF_Gen_g_kWh', 'CEF_Consumption_g_kWh', 'CEF_MEF_g_kWh',
        'Green_Ratio', 'Load_Factor',
        'CF_Coal_Frac', 'CF_Gas_Frac', 'CF_Nuclear_Frac',
        'CF_Hydro_Frac', 'CF_Wind_Frac', 'CF_Solar_Frac',
    ]

    for col in expected_cols:
        if col not in df_hourly.columns:
            df_hourly[col] = 0.0 if col != 'Hour' else df_hourly.index

    return df_hourly[expected_cols]
