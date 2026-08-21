"""UK physical models with dual-track CEF (direct + lifecycle).

Dual-track approach:
  - Prediction layer: NESO direct/operational CEFs for accurate CI prediction
  - LCA accounting layer: lifecycle CEFs for complete carbon accounting

The physical model uses NESO direct factors to match the NESO CI target
(consumption-side AEF based on operational emissions). The LCA layer then
applies lifecycle corrections for complete Scope 2+3 accounting.

References:
  - NESO Carbon Intensity methodology: direct/operational factors
  - IPCC AR6 WG3 Chapter 6: lifecycle emission factors
"""

import logging
from typing import Dict, Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# ============================================================================
# Constants
# ============================================================================

WIND_CUT_IN = 3.0      # m/s
WIND_RATED = 12.0       # m/s
WIND_CUT_OUT = 25.0     # m/s
HUB_HEIGHT = 100.0      # m
MEASUREMENT_HEIGHT = 10.0  # m (NASA)
SHEAR_ALPHA = 0.14      # Manwell 2009

UK_WIND_CAPACITY_MW = 28000.0
UK_SOLAR_CAPACITY_MW = 14500.0

# PV parameters
PV_TEMP_COEFF = -0.004   # /°C (IEC 61853)
PV_STC_TEMP = 25.0       # °C
PV_SYSTEM_EFF = 0.89     # inverter 96% × wiring 98% × soiling 94%

# Edinburgh daylight (hour of sunrise, sunset) by month
EDINBURGH_DAYLIGHT = {
    1: (8, 16), 2: (8, 17), 3: (7, 18), 4: (6, 20),
    5: (5, 21), 6: (4, 22), 7: (5, 21), 8: (6, 20),
    9: (7, 19), 10: (7, 17), 11: (8, 16), 12: (8, 15),
}

UK_TYPICAL_DEMAND_GW = 30.0  # GW

# ============================================================================
# Dual-track CEF definitions
# ============================================================================

# Track 1: NESO direct/operational emission factors (gCO2/kWh)
# Source: NESO Carbon Intensity API methodology
# These match the NESO CI target variable for prediction accuracy.
NESO_DIRECT_CEF = {
    "gas": 394.0,      # CCGT direct
    "coal": 937.0,     # Coal direct
    "nuclear": 0.0,    # Operational zero
    "wind": 0.0,       # Operational zero
    "solar": 0.0,      # Operational zero
    "hydro": 0.0,      # Operational zero
    "biomass": 120.0,  # Biomass direct (±120 uncertainty)
    "imports": 160.0,  # Weighted average of interconnectors
                       # (France~53, Dutch~474, Belgium~179, Irish~458)
    "other": 300.0,    # Oil + other
}

# Track 2: Lifecycle emission factors (gCO2/kWh)
# Source: IPCC AR6 WG3 Chapter 6 median values
# Used for LCA accounting layer to capture Scope 2+3 emissions.
UK_FUEL_LIFECYCLE_CEF = {
    "gas": 490.0,      # CCGT lifecycle (incl. extraction + processing)
    "coal": 980.0,     # Coal lifecycle (incl. mining + transport)
    "nuclear": 12.0,   # Uranium mining + plant construction
    "wind": 11.0,      # Turbine manufacturing + installation
    "solar": 40.0,     # Panel manufacturing + BOS
    "hydro": 20.0,     # Dam construction + reservoir
    "biomass": 120.0,  # Biomass (same as direct — biogenic already netted)
    "imports": 200.0,  # Weighted lifecycle for interconnectors
    "other": 400.0,    # Oil + other lifecycle
}

# Lifecycle delta: correction from direct to lifecycle for each fuel source
# Δ = lifecycle_CEF - direct_CEF
# CI_lifecycle = CI_direct + Σ(fuel_share% × Δ_fuel) / 100
_LIFECYCLE_DELTA = {
    fuel: UK_FUEL_LIFECYCLE_CEF[fuel] - NESO_DIRECT_CEF[fuel]
    for fuel in NESO_DIRECT_CEF
}


def direct_to_lifecycle_correction(
    ci_direct: float,
    fuel_mix: Dict[str, float],
) -> float:
    """Convert direct CI to lifecycle CI.

    Args:
        ci_direct: Carbon intensity using NESO direct factors (g/kWh).
        fuel_mix: Dict of {fuel_name: percentage}, values sum to ~100.

    Returns:
        Lifecycle-corrected carbon intensity (g/kWh).
    """
    delta = sum(
        fuel_mix.get(fuel, 0.0) * _LIFECYCLE_DELTA.get(fuel, 0.0) / 100.0
        for fuel in _LIFECYCLE_DELTA
    )
    return ci_direct + delta


def lifecycle_correction_factor(fuel_mix: Dict[str, float]) -> float:
    """Return the lifecycle delta (g/kWh) for a given fuel mix.

    Useful for uncertainty propagation: CI_lifecycle = CI_direct + delta.
    """
    return direct_to_lifecycle_correction(0.0, fuel_mix)


# ============================================================================
# Physical model functions (use NESO DIRECT CEFs for prediction)
# ============================================================================

def extrapolate_wind_speed(ws10m: np.ndarray) -> np.ndarray:
    """Extrapolate wind speed from measurement height to hub height."""
    ws10m = np.asarray(ws10m, dtype=np.float64)
    return ws10m * (HUB_HEIGHT / MEASUREMENT_HEIGHT) ** SHEAR_ALPHA


def wind_power_curve(ws_hub: np.ndarray) -> np.ndarray:
    """Normalized wind power curve (0 to 1)."""
    ws_hub = np.asarray(ws_hub, dtype=np.float64)
    return np.clip(
        np.where(
            (ws_hub >= WIND_CUT_IN) & (ws_hub <= WIND_RATED),
            ((ws_hub - WIND_CUT_IN) / (WIND_RATED - WIND_CUT_IN)) ** 3,
            np.where(
                (ws_hub > WIND_RATED) & (ws_hub < WIND_CUT_OUT),
                1.0,
                0.0,
            ),
        ),
        0.0,
        1.0,
    )


def estimate_wind_generation_mw(ws10m: np.ndarray) -> np.ndarray:
    """Estimate wind generation (MW) from 10m wind speed."""
    ws_hub = extrapolate_wind_speed(ws10m)
    p_norm = wind_power_curve(ws_hub)
    return p_norm * UK_WIND_CAPACITY_MW * 0.93  # availability


def estimate_solar_generation_mw(
    irradiance: np.ndarray,
    temperature: np.ndarray,
    month: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Estimate solar generation (MW) from irradiance and temperature."""
    irr = np.asarray(irradiance, dtype=np.float64)
    temp = np.asarray(temperature, dtype=np.float64)

    irr = np.where(np.isfinite(irr), irr, 0.0)
    temp = np.where(np.isfinite(temp), temp, PV_STC_TEMP)

    eff_temp = 1.0 + PV_TEMP_COEFF * (temp - PV_STC_TEMP)
    eff_temp = np.clip(eff_temp, 0.5, 1.1)

    gen = (irr / 1000.0) * UK_SOLAR_CAPACITY_MW * PV_SYSTEM_EFF * eff_temp
    return np.maximum(gen, 0.0)


def derive_carbon_intensity_from_fuel_mix(
    fuel_mix: Dict[str, float],
    use_lifecycle: bool = False,
) -> float:
    """Calculate CI from fuel mix percentages.

    Args:
        fuel_mix: {fuel_name: percentage}, sum ~100.
        use_lifecycle: If True, use lifecycle CEFs; else NESO direct.
    """
    cef = UK_FUEL_LIFECYCLE_CEF if use_lifecycle else NESO_DIRECT_CEF
    return sum(
        pct * cef.get(fuel, 0.0) / 100.0
        for fuel, pct in fuel_mix.items()
    )


def derive_ci_from_dataframe(
    df: pd.DataFrame,
    use_lifecycle: bool = False,
) -> pd.Series:
    """Derive CI from a DataFrame with fuel_pct columns.

    Columns named like 'gas_pct', 'wind_pct', etc.
    """
    cef = UK_FUEL_LIFECYCLE_CEF if use_lifecycle else NESO_DIRECT_CEF
    ci = np.zeros(len(df))
    for col in df.columns:
        if col.endswith("_pct"):
            fuel = col.replace("_pct", "")
            ci += df[col].values * cef.get(fuel, 0.0) / 100.0
    return pd.Series(ci, index=df.index)


def run_physical_model(df: pd.DataFrame) -> pd.DataFrame:
    """Run UK physical model on a DataFrame.

    Adds columns: wind_gen_mw, solar_gen_mw, ci_physical (using NESO direct CEFs).

    If fuel mix columns (fuel_*_pct) already exist, derives CI directly from them.
    Otherwise, estimates wind/solar from weather and uses residual fuel mix.

    Args:
        df: DataFrame with NASA weather columns and/or NESO fuel mix columns.

    Returns:
        Copy of df with physical model outputs added.
    """
    out = df.copy()

    # If fuel mix columns exist, derive CI directly (most accurate path)
    fuel_cols = [c for c in out.columns if c.endswith("_pct") and c.replace("_pct", "") in NESO_DIRECT_CEF]
    if fuel_cols:
        out["ci_physical"] = derive_ci_from_dataframe(out, use_lifecycle=False).values
        # Also compute lifecycle CI for comparison
        out["ci_physical_lifecycle"] = derive_ci_from_dataframe(out, use_lifecycle=True).values
        logger.info("Derived CI from %d fuel mix columns (direct MAE should be lower)", len(fuel_cols))
        return out

    # Otherwise, estimate from weather data
    ws10m = out["WS10M"].values if "WS10M" in out.columns else np.zeros(len(out))
    temp = out["T2M"].values if "T2M" in out.columns else np.full(len(out), 10.0)
    irr = out["ALLSKY_SFC_SW_DWN"].values if "ALLSKY_SFC_SW_DWN" in out.columns else np.zeros(len(out))

    wind_gen = estimate_wind_generation_mw(ws10m)
    solar_gen = estimate_solar_generation_mw(irr, temp)

    out["wind_gen_mw"] = wind_gen
    out["solar_gen_mw"] = solar_gen

    total_demand_mw = UK_TYPICAL_DEMAND_GW * 1000.0
    wind_pct = np.clip(wind_gen / total_demand_mw * 100, 0, 100)
    solar_pct = np.clip(solar_gen / total_demand_mw * 100, 0, 100)
    renewable_pct = np.minimum(wind_pct + solar_pct, 100.0)

    residual_pct = 100.0 - renewable_pct
    residual_mix = {"gas": 0.50, "nuclear": 0.22, "biomass": 0.07,
                    "hydro": 0.03, "imports": 0.06, "coal": 0.03, "other": 0.09}

    ci = wind_pct * 0.0 / 100.0 + solar_pct * 0.0 / 100.0
    for fuel, share in residual_mix.items():
        ci += residual_pct * share * NESO_DIRECT_CEF.get(fuel, 0.0) / 100.0

    out["ci_physical"] = np.clip(ci, 0, 1000)
    logger.info("Physical model: CI range %.0f-%.0f g/kWh (NESO direct basis)", ci.min(), ci.max())

    return out
