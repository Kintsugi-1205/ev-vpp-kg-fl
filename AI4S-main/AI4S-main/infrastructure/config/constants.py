"""Centralized physical constants for VPP-EV LCA carbon accounting.

Single source of truth for emission factors, scenario configs, and physical
parameters. All modules must import from here rather than hardcoding literals.
"""

# ---------------------------------------------------------------------------
# Emission factors
# ---------------------------------------------------------------------------

# Coal lifecycle CEF: direct combustion (ICCT 2025) × 1.10 upstream (UNECE 2021)
COAL_LCA_CEF: float = 852.5

# Coal direct combustion CEF, no upstream (ICCT 2025)
COAL_DIRECT_CEF: float = 775.0

# Shanghai grid average intensity — MEE 2025 annual provincial emission factor
BASELINE_GRID_SHANGHAI: float = 793.4

# ---------------------------------------------------------------------------
# Scenario configurations (per-scenario physical parameters)
# ---------------------------------------------------------------------------

SCENARIO_CONFIGS: dict = {
    'Office':      {'grid_loss_base': 0.05, 'r_batt_ref': 0.045, 'r_batt_temp_ref': 25.0},
    'Residential': {'grid_loss_base': 0.06, 'r_batt_ref': 0.050, 'r_batt_temp_ref': 25.0},
    'Commercial':  {'grid_loss_base': 0.05, 'r_batt_ref': 0.040, 'r_batt_temp_ref': 25.0},
    'Highway':     {'grid_loss_base': 0.03, 'r_batt_ref': 0.035, 'r_batt_temp_ref': 25.0},
}

# Typical EV battery capacity (kWh) for SOC estimation when dataset lacks field
EV_BATTERY_CAPACITY_KWH: float = 60.0

# ---------------------------------------------------------------------------
# Wind physics parameters
# ---------------------------------------------------------------------------

# Typical onshore turbine hub height (m)
WIND_HUB_HEIGHT_M: float = 100.0
# NASA WS10M measurement height (m)
WIND_MEASUREMENT_HEIGHT_M: float = 10.0
# Power-law wind shear exponent (open terrain typical value)
WIND_SHEAR_ALPHA: float = 0.14
# Reference air density kg/m³ (15°C, sea level)
AIR_DENSITY_REF: float = 1.225
# Reference temperature 15°C in Kelvin
AIR_TEMP_REF_K: float = 288.15

# ---------------------------------------------------------------------------
# PV physics parameters
# ---------------------------------------------------------------------------

# Crystalline silicon temperature coefficient -0.4%/°C (IEC 61853)
PV_TEMP_COEFF: float = -0.004
# Standard test conditions temperature (°C)
PV_STC_TEMP: float = 25.0
# System efficiency: inverter 96% × wiring 98% × soiling/aging 94%
PV_SYSTEM_EFF: float = 0.89

# ---------------------------------------------------------------------------
# BMS (Battery Management System) thermal parameters
# ---------------------------------------------------------------------------

# Base cooling power (kW, liquid pump + fan)
BMS_COOLING_BASE_KW: float = 0.5
# Temperature threshold for enhanced cooling (°C)
BMS_COOLING_TEMP_THRESHOLD: float = 30.0
# Additional power per °C above threshold (kW/°C)
BMS_COOLING_TEMP_SCALE: float = 0.15

# ---------------------------------------------------------------------------
# Shanghai monthly sunrise/sunset (Beijing time, conservative integer hours)
# Source: Chinese Astronomical Almanac, Shanghai (121.47°E, 31.23°N)
# ---------------------------------------------------------------------------

SHANGHAI_DAYLIGHT: dict = {
    1:  (7, 17), 2:  (7, 18), 3:  (6, 18), 4:  (6, 18),
    5:  (5, 19), 6:  (5, 19), 7:  (5, 19), 8:  (6, 18),
    9:  (6, 18), 10: (6, 17), 11: (7, 17), 12: (7, 17),
}

# ---------------------------------------------------------------------------
# Multi-perspective carbon accounting — generation-side residual load mix
# (East China Grid 2024 residual load decomposition)
# ---------------------------------------------------------------------------

RESIDUAL_LOAD_MIX: dict = {
    'coal':    {'share': 0.72, 'cef_direct': 775,  'upstream_factor': 1.10},
    'gas':     {'share': 0.16, 'cef_direct': 400,  'upstream_factor': 1.15},
    'nuclear': {'share': 0.08, 'cef_direct': 12,   'upstream_factor': 1.05},
    'hydro':   {'share': 0.04, 'cef_direct': 20,   'upstream_factor': 1.20},
}

RESIDUAL_TOTAL_SHARE: float = sum(v['share'] for v in RESIDUAL_LOAD_MIX.values())

GEN_WIND_CEF_LIFECYCLE: float = 11 * 1.10    # g CO2/kWh
GEN_SOLAR_CEF_LIFECYCLE: float = 40 * 1.10   # g CO2/kWh

RESIDUAL_WEIGHTED_CEF: float = sum(
    v['share'] * v['cef_direct'] * v['upstream_factor']
    for v in RESIDUAL_LOAD_MIX.values()
) / RESIDUAL_TOTAL_SHARE

# ---------------------------------------------------------------------------
# Consumption-side power mix (including purchased power from grid)
# ---------------------------------------------------------------------------

CONSUMPTION_SIDE_MIX: dict = {
    'coal':     {'share': 0.55, 'cef_direct': 775,  'upstream_factor': 1.10},
    'gas':      {'share': 0.18, 'cef_direct': 400,  'upstream_factor': 1.15},
    'nuclear':  {'share': 0.15, 'cef_direct': 12,   'upstream_factor': 1.05},
    'hydro':    {'share': 0.08, 'cef_direct': 20,   'upstream_factor': 1.20},
    'wind':     {'share': 0.03, 'cef_direct': 11,   'upstream_factor': 1.10},
    'solar':    {'share': 0.01, 'cef_direct': 40,   'upstream_factor': 1.10},
}

CONSUMPTION_AVG_CEF: float = sum(
    v['share'] * v['cef_direct'] * v['upstream_factor']
    for v in CONSUMPTION_SIDE_MIX.values()
)

# Fossil share: local renewables preferentially displace fossil units
FOSSIL_SHARE_IN_CONSUMPTION: float = sum(
    v['share'] for k, v in CONSUMPTION_SIDE_MIX.items() if k in ('coal', 'gas')
)

FOSSIL_WEIGHTED_CEF: float = sum(
    v['share'] * v['cef_direct'] * v['upstream_factor']
    for k, v in CONSUMPTION_SIDE_MIX.items() if k in ('coal', 'gas')
) / FOSSIL_SHARE_IN_CONSUMPTION

# Baseload non-fossil minimum CEF (nuclear + hydro always online, not displaceable)
BASELOAD_NONFOSSIL_CEF: float = sum(
    v['share'] * v['cef_direct'] * v['upstream_factor']
    for k, v in CONSUMPTION_SIDE_MIX.items() if k in ('nuclear', 'hydro')
)

# ---------------------------------------------------------------------------
# Marginal Emission Factor (MEF) — merit-order based
# ---------------------------------------------------------------------------

MEF_CONFIG: dict = {
    'mef_coal_weight': 0.85,
    'mef_gas_weight':  0.15,
    'mef_coal_cef':    775 * 1.10,
    'mef_gas_cef':     400 * 1.15,
}

MEF_BASE: float = (
    MEF_CONFIG['mef_coal_weight'] * MEF_CONFIG['mef_coal_cef']
    + MEF_CONFIG['mef_gas_weight'] * MEF_CONFIG['mef_gas_cef']
)

# ---------------------------------------------------------------------------
# Curtailment rates (East China Grid 2024, NEA data)
# ---------------------------------------------------------------------------

CURTAILMENT_WIND: float = 0.04    # 4%
CURTAILMENT_SOLAR: float = 0.02   # 2%

# ---------------------------------------------------------------------------
# LCA manufacturing carbon parameters (LFP, net of recycling credit)
# ---------------------------------------------------------------------------

# Battery manufacturing CEF (kgCO2/kWh, LFP cathode)
LCA_MFG_FACTOR: float = 62.0

# Battery cycle life (full equivalent cycles)
LCA_CYCLE_LIFE: int = 2000

# Depth of discharge (usable fraction of capacity)
LCA_DOD: float = 0.9

# Recycling credit (kgCO2/kWh recovered at end-of-life)
LCA_RECYCLING_CREDIT: float = 15.0

# Shanghai grid average intensity (gCO2/kWh, fallback when CEF curve unavailable)
LCA_GRID_AVG_SH: float = 420.0

# Coal baseline intensity for credit grading (gCO2/kWh)
# = COAL_DIRECT_CEF × 1.10 upstream factor
LCA_COAL_BASELINE: float = COAL_DIRECT_CEF * 1.10

# Amortized manufacturing factor (gCO2/kWh)
# = (mfg_factor - recycling_credit) × 1000 / (cycle_life × dod)
LCA_AMORTIZED_MFG_FACTOR: float = (
    (LCA_MFG_FACTOR - LCA_RECYCLING_CREDIT) * 1000
    / (LCA_CYCLE_LIFE * LCA_DOD)
)
