"""5-minute load profile generation for real-time carbon calculations.

Provides functions to generate 288-point (5-min resolution) daily load profiles
for different regions, replacing the v4 24-point hourly profiles.

v5.0 upgrade: Enables 5-minute resolution CEF calculations for real-time
VPP-EV LCA.
"""

import calendar
from typing import Optional

import numpy as np
from scipy.interpolate import PchipInterpolator

# ---------------------------------------------------------------------------
# Regional Load Shapes (24-hour base)
# ---------------------------------------------------------------------------

# East China Grid typical normalized daily load shape (24 hours, Beijing Time).
# Peak: 14-17h, Valley: 3-5h.
# Source: China Electricity Council, East China Grid typical daily load curve.
EAST_CHINA_LOAD_SHAPE = np.array([
    0.55, 0.50, 0.48, 0.47, 0.46, 0.48, 0.58, 0.70,
    0.78, 0.85, 0.92, 0.95, 0.90, 0.88, 0.93, 0.97,
    1.00, 0.95, 0.85, 0.78, 0.72, 0.65, 0.60, 0.55,
])

# CAISO typical daily load shape (24 hours, Pacific Time).
# Duck curve: high solar midday reduces net load.
# Source: California ISO, 2024 Net Load Shape
CAISO_LOAD_SHAPE = np.array([
    0.60, 0.55, 0.52, 0.50, 0.48, 0.50, 0.65, 0.80,
    0.90, 0.95, 0.85, 0.70, 0.55, 0.50, 0.55, 0.65,
    0.85, 1.00, 0.95, 0.85, 0.75, 0.70, 0.65, 0.60,
])

# ERCOT (Texas) typical daily load shape (24 hours, Central Time).
# Summer peak air conditioning load.
ERCOT_LOAD_SHAPE = np.array([
    0.50, 0.48, 0.47, 0.46, 0.47, 0.50, 0.60, 0.75,
    0.85, 0.90, 0.95, 0.98, 1.00, 0.98, 0.95, 0.92,
    0.90, 0.88, 0.85, 0.80, 0.75, 0.70, 0.60, 0.55,
])

# Load shape registry
LOAD_SHAPES = {
    "east_china": EAST_CHINA_LOAD_SHAPE,
    "caiso": CAISO_LOAD_SHAPE,
    "ercot": ERCOT_LOAD_SHAPE,
}


# ---------------------------------------------------------------------------
# 5-Minute Load Profile Generation
# ---------------------------------------------------------------------------

def compute_load_profile_5min(
    monthly_total_gwh: float,
    target_date: str,
    region: str = "cn-east-shanghai",
    load_shape_name: Optional[str] = None,
) -> np.ndarray:
    """Return 288 5-minute total-generation values (kW) for a given day.

    Scales a regional daily load curve (24 points) to 288 points using PCHIP
    interpolation, then scales to match the monthly total energy.

    Args:
        monthly_total_gwh: Total generation for the month in GWh.
        target_date: Target date in "YYYY-MM-DD" format.
        region: Region identifier (e.g., "cn-east-shanghai").
        load_shape_name: Override load shape name. If None, derived from region.

    Returns:
        np.ndarray of shape (288,) with 5-minute generation values in kW.

    Example:
        >>> load_kw = compute_load_profile_5min(80.9, "2025-06-15", "cn-east-shanghai")
        >>> load_kw.shape
        (288,)
        >>> # Sum should approximately equal daily average
        >>> daily_kwh = load_kw.sum() * 5 / 60  # 5-min intervals to hours
        >>> monthly_kwh = 80.9 * 1e6
        >>> daily_expected = monthly_kwh / 30  # ~2.7M kWh/day
        >>> abs(daily_kwh - daily_expected) / daily_expected < 0.05  # Within 5%
        True
    """
    # Parse date
    year, month, day = map(int, target_date.split("-"))

    # Determine load shape
    if load_shape_name is None:
        from infrastructure.data_sources import REGION_REGISTRY
        region_config = REGION_REGISTRY.get(region, {})
        load_shape_name = region_config.get("load_shape", "east_china")

    base_shape = LOAD_SHAPES.get(load_shape_name, EAST_CHINA_LOAD_SHAPE)

    # Interpolate 24 points to 288 points using PCHIP
    # Create time arrays
    t_24 = np.arange(24)  # Hour indices
    t_288 = np.linspace(0, 23, 288)  # 5-minute indices (0-23 hours)

    # PCHIP interpolation (preserves monotonicity)
    interpolator = PchipInterpolator(t_24, base_shape)
    shape_288 = interpolator(t_288)

    # Normalize so mean = 1.0
    shape_288 = shape_288 / shape_288.mean()

    # Calculate daily total energy
    num_days = calendar.monthrange(year, month)[1]
    monthly_total_kwh = monthly_total_gwh * 1e6
    daily_total_kwh = monthly_total_kwh / num_days

    # Scale shape to match daily total
    # 288 intervals × 5 min = 24 hours
    # Total energy = sum(load_kw) × (5/60) hours
    # So: load_kw = shape × daily_total_kwh / (sum(shape) × 5/60)
    # Simplified: load_kw = shape × daily_total_kwh / (288 × 5/60) since mean(shape)=1
    avg_load_kw = daily_total_kwh / 24.0  # Average kW across the day
    load_288 = shape_288 * avg_load_kw

    return load_288


def compute_load_profile_hourly(
    monthly_total_gwh: float,
    day: int,
    month: int,
    year: Optional[int] = None,
    region: str = "cn-east-shanghai",
) -> np.ndarray:
    """Return 24 hourly total-generation values (kW) for backward compatibility.

    This is the v4-compatible version that calls the 5-min version and
    aggregates to hourly.

    Args:
        monthly_total_gwh: Total generation for the month in GWh.
        day: Day of month (1-based).
        month: Month number (1-12).
        year: Optional year for calendar validation.
        region: Region identifier.

    Returns:
        np.ndarray of shape (24,) with hourly generation in kW.
    """
    if year is None:
        year = 2025  # Default year

    target_date = f"{year:04d}-{month:02d}-{day:02d}"

    # Get 5-min profile
    load_288 = compute_load_profile_5min(monthly_total_gwh, target_date, region)

    # Aggregate to hourly (12 × 5-min intervals per hour)
    load_hourly = load_288.reshape(24, 12).mean(axis=1)

    return load_hourly


# ---------------------------------------------------------------------------
# Day-Type Differentiation (Weekday vs Weekend)
# ---------------------------------------------------------------------------

def get_day_type(target_date: str) -> str:
    """Determine day type (weekday/weekend) for load shape adjustment.

    Args:
        target_date: Date in "YYYY-MM-DD" format.

    Returns:
        "weekday" or "weekend"
    """
    year, month, day = map(int, target_date.split("-"))
    import datetime
    dt = datetime.date(year, month, day)

    # Monday = 0, Sunday = 6
    if dt.weekday() >= 5:  # Saturday or Sunday
        return "weekend"
    else:
        return "weekday"


def adjust_load_shape_for_day_type(
    base_shape: np.ndarray,
    day_type: str,
) -> np.ndarray:
    """Adjust load shape based on day type.

    Weekend loads are typically lower and have different patterns.

    Args:
        base_shape: 24-point base load shape.
        day_type: "weekday" or "weekend".

    Returns:
        Adjusted 24-point load shape.
    """
    if day_type == "weekday":
        return base_shape

    # Weekend adjustment: lower morning peak, flatter afternoon
    weekend_adjustment = np.array([
        0.95, 0.90, 0.88, 0.87, 0.86, 0.88, 0.92, 0.95,
        0.97, 0.98, 0.99, 1.00, 0.98, 0.96, 0.95, 0.94,
        0.96, 0.98, 0.99, 0.98, 0.96, 0.94, 0.92, 0.90,
    ])

    adjusted = base_shape * weekend_adjustment
    return adjusted / adjusted.mean()  # Renormalize
