"""
Physical models extracted from the VPP-EV LCA carbon accounting system.

Pure functions for battery, grid, charger, BMS, and manufacturing physics.
Each function preserves the exact numerical logic from the original lca_12.py.
"""

from __future__ import annotations

import numpy as np


def temperature_adjusted_r(r_ref: float, t_celsius: float, t_ref: float = 25.0) -> float:
    """Temperature-dependent battery internal resistance via Arrhenius model.

    Ea/k = 1500 K is the typical activation energy parameter for LFP batteries.
    Literature: Zhang et al. 2020 (J. Power Sources), Nyman et al. 2023 (Electrochim. Acta).
    Range 800-2500 K; 1500 K corresponds to 0C->1.58x, -10C->1.95x, 45C->0.74x.

    Args:
        r_ref: Reference internal resistance at t_ref (Ohms).
        t_celsius: Actual temperature in degrees Celsius.
        t_ref: Reference temperature in degrees Celsius (default 25.0).

    Returns:
        Adjusted resistance at the given temperature.
    """
    T = t_celsius + 273.15
    T_ref = t_ref + 273.15
    Ea_over_k = 1500.0
    return r_ref * np.exp(Ea_over_k * (1.0 / T - 1.0 / T_ref))


def soc_adjusted_r(r_temp: float, soc: float) -> float:
    """SOC-dependent nonlinear resistance correction for LFP batteries.

    LFP batteries exhibit ~15% higher resistance at SOC extremes (<0.2, >0.8).
    Formula: correction = 1 + 0.15 * ((soc-0.5)/0.45)^2
    SOC=0.5 -> correction=1.0 (flat region, no correction)
    SOC=0.05 or 0.95 -> correction=1.15 (+15%)
    Literature: Scientific Reports (2026), Chinese EV temperature efficiency study.

    Args:
        r_temp: Temperature-adjusted resistance (Ohms).
        soc: State of charge, clipped to [0.05, 0.95].

    Returns:
        Resistance adjusted for SOC effects.
    """
    soc = np.clip(soc, 0.05, 0.95)
    correction = 1.0 + 0.15 * ((soc - 0.5) / 0.45) ** 2
    return r_temp * correction


def dynamic_grid_loss(base_loss: float, load_factor: float) -> float:
    """Time-varying grid transmission loss as a function of load factor.

    Models how grid losses increase quadratically with load:
        loss = base_loss * (0.4 + 0.6 * load_factor^2)

    The 0.4 constant term represents fixed (no-load) losses; the quadratic
    term captures I^2R (copper) losses that scale with load.

    Args:
        base_loss: Scenario-specific base grid loss rate (e.g. 0.05 for Office).
        load_factor: Hourly load factor, typically in [0.1, 1.0].

    Returns:
        Effective grid loss rate at the given load factor.
    """
    return base_loss * (0.4 + 0.6 * load_factor ** 2)


def circular_smooth(series: np.ndarray, sigma: float = 1.2) -> np.ndarray:
    """Circular Gaussian smoothing for hourly carbon intensity curves.

    Treats hour 0 and hour 23 as adjacent, eliminating hourly step artifacts.
    Physical rationale: grid dispatch has inertia; carbon intensity cannot
    jump instantaneously. NASA hourly data discretization requires this
    physical correction.

    Args:
        series: 1-D array of hourly values (length 24 for a full day).
        sigma: Gaussian kernel standard deviation in hours (default 1.2).

    Returns:
        Smoothed array of the same length as input.
    """
    kernel_half = 3  # +/-3 hour window
    x = np.arange(-kernel_half, kernel_half + 1)
    kernel = np.exp(-0.5 * (x / sigma) ** 2)
    kernel /= kernel.sum()
    # Circular padding: hour 0 preceded by hour 23
    padded = np.concatenate([series[-kernel_half:], series, series[:kernel_half]])
    return np.convolve(padded, kernel, mode="valid")


def get_charger_efficiency(
    charger_type_code: int, power_kw: float, rated_power_kW: float
) -> float:
    """Charger efficiency modulated by charger type and load rate.

    Base efficiency by charger type:
        Code 3 (Ultra-fast): 0.96
        Code 2 (Fast):        0.94
        Code 1 (Slow):        0.90
    Modulated by load rate: eff = base * (1 - 0.05 * (1 - load_rate)^2)

    Args:
        charger_type_code: 1=Slow, 2=Fast, 3=Ultra-fast.
        power_kw: Actual charging power.
        rated_power_kW: Charger rated capacity.

    Returns:
        Charger efficiency in [0, 1].
    """
    if charger_type_code == 3:
        base = 0.96
    elif charger_type_code == 2:
        base = 0.94
    else:
        base = 0.90
    load_rate = np.clip(power_kw / rated_power_kW, 0.1, 1.0)
    return base * (1 - 0.05 * (1 - load_rate) ** 2)


def compute_battery_loss(
    current_a: float, r_adjusted: float, dt_seconds: float
) -> float:
    """Joule (I^2R) battery energy loss over a time step.

    Loss = I^2 * R_adjusted * dt / 3600 / 1000  (converted to kWh)

    Args:
        current_a: Charging current in Amperes.
        r_adjusted: Temperature+SOC-adjusted internal resistance (Ohms).
        dt_seconds: Time step duration in seconds.

    Returns:
        Battery energy loss in kWh.
    """
    return (current_a ** 2 * r_adjusted * (dt_seconds / 3600.0)) / 1000.0


def compute_bms_cooling_loss(
    temp_c: float,
    dt_seconds: float,
    base_kw: float = 0.5,
    threshold: float = 30.0,
    scale: float = 0.15,
) -> float:
    """Battery thermal management system (BMS) cooling energy consumption.

    Models liquid cooling pump + fan power:
        P_cooling = base_kw + scale * max(0, T - threshold)

    Args:
        temp_c: Ambient/battery temperature in degrees Celsius.
        dt_seconds: Time step duration in seconds.
        base_kw: Base cooling power in kW (default 0.5 kW for pump + fan).
        threshold: Temperature threshold for enhanced cooling (default 30.0 C).
        scale: Additional kW per degree above threshold (default 0.15 kW/C).

    Returns:
        BMS cooling energy consumed in kWh.
    """
    temp_excess = max(temp_c - threshold, 0.0)
    bms_cooling_kw = base_kw + scale * temp_excess
    return bms_cooling_kw * (dt_seconds / 3600.0)


def compute_grid_demand(
    net_energy: float,
    batt_loss: float,
    bms_loss: float,
    charger_eff: float,
    grid_loss: float,
) -> float:
    """Grid-side energy demand accounting for all losses.

    Grid demand = (net_energy + battery_loss + BMS_loss) / (charger_eff * (1 - grid_loss))

    All energy that must be drawn from the grid to deliver net_energy to the battery,
    including I^2R battery losses, BMS thermal management, charger conversion losses,
    and grid transmission losses.

    Args:
        net_energy: Energy delivered to the EV (Power_kW * dt / 3600) in kWh.
        batt_loss: Battery I^2R loss in kWh.
        bms_loss: BMS cooling energy in kWh.
        charger_eff: Charger efficiency (0, 1].
        grid_loss: Grid transmission loss rate (0, 1).

    Returns:
        Total energy drawn from the grid in kWh.
    """
    return (net_energy + batt_loss + bms_loss) / (charger_eff * (1 - grid_loss))


def compute_amortized_mfg(
    mfg_factor: float, recycling_credit: float, cycle_life: int, dod: float
) -> float:
    """Amortized battery manufacturing carbon factor with recycling credit.

    Net manufacturing emissions = (mfg_factor - recycling_credit) * 1000
    Amortized per kWh of battery capacity = net / (cycle_life * depth_of_discharge)

    Literature: Peiseler 2024 Nature Comm., ICCT 2025.
    Default: (62 - 15) * 1000 / (2000 * 0.9) = 26.11 g CO2/kWh per cycle.

    Args:
        mfg_factor: Gross manufacturing emissions (kg CO2/kWh battery).
        recycling_credit: Emissions avoided via recycling (kg CO2/kWh battery).
        cycle_life: Battery cycle life (number of full cycles).
        dod: Depth of discharge per cycle (fraction, e.g. 0.9).

    Returns:
        Amortized manufacturing carbon factor in g CO2/kWh per cycle.
    """
    net_mfg = mfg_factor - recycling_credit
    return (net_mfg * 1000) / (cycle_life * dod)
