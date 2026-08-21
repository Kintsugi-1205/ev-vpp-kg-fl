"""Grid carbon intensity data sources with automatic fallback.

DEPRECATED in V5.0: Use data_sources/realtime_source.py for new implementations.
This module is retained for backward compatibility with V4 API (api/core.py).

V5.0 provides:
- Real-time data via ElectricityMapRealTimeSource (5-min resolution)
- Three-tier degradation chain (EM → Fixed → NASA)
- Dynamic curtailment rate estimation
- Historical carbon baseline calculation

Original V4 functionality:
  - ElectricityMapSource: real-time measured data from electricityMap API
  - MEEAnnualSource: annual published emission factor (Shanghai, 793.4 g/kWh)
  - NASAKFactorSource: modeled data using NASA weather + K-Factor (existing system)
  - HybridSource: priority-ordered fallback with cross-validation
  - compute_load_profile_hourly() for hourly-varying total generation profiles
"""

import calendar
import hashlib
import json
import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import numpy as np
import pandas as pd
import requests

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Abstract base class
# ---------------------------------------------------------------------------

@dataclass
class CarbonDataResult:
    """Result from a grid carbon data source."""

    source_name: str
    fetch_time: str  # ISO 8601 format
    data_hash: str  # SHA-256 of raw response
    cef_hourly: pd.DataFrame  # columns: Hour, CEF_g_kWh, Green_Ratio
    raw_response: Optional[str] = None
    is_actual: bool = False  # True if measured, False if modeled


class GridCarbonSource(ABC):
    """Abstract interface for grid carbon intensity data sources."""

    @abstractmethod
    def fetch(
        self, year: int, month: int, day: int, **kwargs
    ) -> Optional[CarbonDataResult]:
        """Fetch carbon intensity data for a specific date.

        Returns None when data is unavailable.
        """

    @abstractmethod
    def is_available(self) -> bool:
        """Check whether this source can be used right now."""


# ---------------------------------------------------------------------------
# Concrete source: electricityMap API
# ---------------------------------------------------------------------------

# electricityMap zone identifier for East China (Shanghai)
_ELECTRICITYMAP_ZONE = "cn-east"

# Coal reference CEF used to estimate Green_Ratio from measured intensity
_COAL_REFERENCE_CEF = 877.8  # g/kWh (798 direct + 10% upstream)


class ElectricityMapSource(GridCarbonSource):
    """Real-time carbon intensity from the electricityMap API.

    Requires the environment variable ELECTRICITYMAP_API_KEY to be set.
    Docs: https://api.electricitymap.org/
    """

    _API_BASE = "https://api.electricitymap.org/v3"

    def __init__(self, timeout: int = 15) -> None:
        self._timeout = timeout

    def is_available(self) -> bool:
        return bool(os.environ.get("ELECTRICITYMAP_API_KEY", ""))

    def fetch(
        self, year: int, month: int, day: int, **kwargs
    ) -> Optional[CarbonDataResult]:
        api_key = os.environ.get("ELECTRICITYMAP_API_KEY", "")
        if not api_key:
            logger.debug("ElectricityMapSource: ELECTRICITYMAP_API_KEY not set")
            return None

        url = f"{self._API_BASE}/carbon-intensity/history?zone={_ELECTRICITYMAP_ZONE}"
        headers = {"auth-token": api_key}

        try:
            resp = requests.get(url, headers=headers, timeout=self._timeout)
            resp.raise_for_status()
        except requests.exceptions.Timeout:
            logger.warning("ElectricityMapSource: request timed out (%ds)", self._timeout)
            return None
        except requests.exceptions.HTTPError as exc:
            logger.warning("ElectricityMapSource: HTTP error %s", exc)
            return None
        except requests.exceptions.RequestException as exc:
            logger.warning("ElectricityMapSource: request failed: %s", exc)
            return None

        raw_text = resp.text
        data_hash = hashlib.sha256(raw_text.encode()).hexdigest()
        fetch_time = datetime.now(tz=timezone.utc).isoformat()

        try:
            payload = resp.json()
        except json.JSONDecodeError:
            logger.warning("ElectricityMapSource: invalid JSON response")
            return None

        hourly_data = payload.get("history") or payload.get("data") or []
        if not hourly_data:
            logger.warning("ElectricityMapSource: empty history in response")
            return None

        target_prefix = f"{year:04d}-{month:02d}-{day:02d}"
        records: list[dict] = []

        for entry in hourly_data:
            # electricityMap returns ISO datetime strings (UTC)
            dt_str = entry.get("datetime") or entry.get("startDate") or ""
            if not dt_str.startswith(target_prefix):
                continue

            carbon_intensity = entry.get("carbonIntensity")
            if carbon_intensity is None:
                continue

            # Convert UTC hour to Beijing Time
            dt_obj = pd.Timestamp(dt_str)
            bj_hour = (dt_obj.hour + 8) % 24

            cef_value = float(carbon_intensity)
            green_ratio = max(0.0, min(1.0, 1.0 - cef_value / _COAL_REFERENCE_CEF))

            records.append(
                {"Hour": bj_hour, "CEF_g_kWh": cef_value, "Green_Ratio": green_ratio}
            )

        if not records:
            logger.warning(
                "ElectricityMapSource: no data for %s", target_prefix
            )
            return None

        df = pd.DataFrame(records).drop_duplicates(subset=["Hour"]).sort_values("Hour").reset_index(drop=True)

        return CarbonDataResult(
            source_name="ElectricityMap",
            fetch_time=fetch_time,
            data_hash=data_hash,
            cef_hourly=df,
            raw_response=raw_text[:5000],  # keep a bounded sample
            is_actual=True,
        )


# ---------------------------------------------------------------------------
# Concrete source: MEE annual emission factor
# ---------------------------------------------------------------------------

# Shanghai MEE published annual average CEF (generation side)
# Source: Ministry of Ecology and Environment, 2024 emission factor announcement
_MEE_SHANGHAI_CEF = 793.4  # g/kWh


class MEEAnnualSource(GridCarbonSource):
    """Annual average emission factor published by MEE for Shanghai.

    No hourly variation -- constant CEF across all hours.
    """

    def __init__(self, cef_g_kwh: float = _MEE_SHANGHAI_CEF) -> None:
        self._cef = cef_g_kwh

    def is_available(self) -> bool:
        # Always available -- no external dependency
        return True

    def fetch(
        self, year: int, month: int, day: int, **kwargs
    ) -> Optional[CarbonDataResult]:
        fetch_time = datetime.now(tz=timezone.utc).isoformat()
        payload = json.dumps(
            {"source": "MEE", "cef_g_kwh": self._cef, "year": year, "month": month, "day": day},
            sort_keys=True,
        )
        data_hash = hashlib.sha256(payload.encode()).hexdigest()

        # Estimate Green_Ratio: fraction of fossil emissions displaced by renewables
        green_ratio = max(0.0, min(1.0, 1.0 - self._cef / _COAL_REFERENCE_CEF))

        hours = np.arange(24)
        df = pd.DataFrame(
            {
                "Hour": hours,
                "CEF_g_kWh": np.full(24, self._cef),
                "Green_Ratio": np.full(24, green_ratio),
            }
        )

        return CarbonDataResult(
            source_name="MEEAnnual",
            fetch_time=fetch_time,
            data_hash=data_hash,
            cef_hourly=df,
            raw_response=payload,
            is_actual=True,
        )


# ---------------------------------------------------------------------------
# Concrete source: NASA + K-Factor model (wraps existing lca_12.py)
# ---------------------------------------------------------------------------

class NASAKFactorSource(GridCarbonSource):
    """Modeled carbon intensity using NASA POWER weather data and K-Factor scaling.

    This wraps the existing fetch_nasa_weather + generate_dynamic_carbon_curve
    pipeline from lca_12.py.
    """

    def __init__(self, power_data: dict) -> None:
        """Initialise with monthly power generation statistics.

        Args:
            power_data: dict with keys Total_GWh, Coal_GWh, Wind_GWh, Solar_GWh.
        """
        self._power_data = power_data

    def is_available(self) -> bool:
        # Available as long as NASA API is reachable; optimistic default
        return True

    def fetch(
        self, year: int, month: int, day: int, **kwargs
    ) -> Optional[CarbonDataResult]:
        from data_sources.nasa_weather import fetch_nasa_weather
        from engine.cef_curve import generate_dynamic_carbon_curve

        fetch_time = datetime.now(tz=timezone.utc).isoformat()

        weather_df = fetch_nasa_weather(year, month)
        if weather_df is None:
            logger.warning("NASAKFactorSource: NASA weather fetch failed")
            return None

        curve = generate_dynamic_carbon_curve(weather_df, self._power_data, day)
        if curve is None or curve.empty:
            logger.warning("NASAKFactorSource: carbon curve generation failed")
            return None

        # Build a deterministic hash from the curve content
        payload_str = curve.to_csv(index=False)
        data_hash = hashlib.sha256(payload_str.encode()).hexdigest()

        # Map existing columns to the standardised output
        df = pd.DataFrame(
            {
                "Hour": curve["Hour"].values,
                "CEF_g_kWh": curve["CEF_Gen_g_kWh"].values,
                "Green_Ratio": curve["Green_Ratio"].values,
            }
        )

        return CarbonDataResult(
            source_name="NASAKFactor",
            fetch_time=fetch_time,
            data_hash=data_hash,
            cef_hourly=df,
            raw_response=payload_str[:5000],
            is_actual=False,  # modeled, not measured
        )


# ---------------------------------------------------------------------------
# Hybrid source: priority-ordered fallback with cross-validation
# ---------------------------------------------------------------------------

class HybridSource(GridCarbonSource):
    """Tries multiple sources in priority order and returns the first success.

    Priority: ElectricityMap -> MEEAnnual -> NASAKFactor.

    If multiple sources succeed, logs a cross-validation comparison and
    warns when deviation exceeds 20%.
    """

    def __init__(
        self,
        power_data: dict,
        deviation_threshold: float = 0.20,
    ) -> None:
        self._sources: list[GridCarbonSource] = [
            ElectricityMapSource(),
            MEEAnnualSource(),
            NASAKFactorSource(power_data),
        ]
        self._deviation_threshold = deviation_threshold

    def is_available(self) -> bool:
        return any(s.is_available() for s in self._sources)

    def fetch(
        self, year: int, month: int, day: int, **kwargs
    ) -> Optional[CarbonDataResult]:
        results: list[CarbonDataResult] = []

        for source in self._sources:
            if not source.is_available():
                logger.debug("HybridSource: %s not available, skipping", source.__class__.__name__)
                continue
            try:
                result = source.fetch(year, month, day, **kwargs)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "HybridSource: %s raised %s: %s",
                    source.__class__.__name__,
                    type(exc).__name__,
                    exc,
                )
                continue
            if result is not None:
                results.append(result)

        if not results:
            logger.error("HybridSource: all sources failed for %04d-%02d-%02d", year, month, day)
            return None

        primary = results[0]
        logger.info(
            "HybridSource: using %s for %04d-%02d-%02d",
            primary.source_name,
            year,
            month,
            day,
        )

        # Cross-validation when multiple sources returned data
        if len(results) > 1:
            primary_mean = primary.cef_hourly["CEF_g_kWh"].mean()
            for other in results[1:]:
                other_mean = other.cef_hourly["CEF_g_kWh"].mean()
                if primary_mean == 0:
                    continue
                deviation = abs(primary_mean - other_mean) / primary_mean
                if deviation > self._deviation_threshold:
                    logger.warning(
                        "HybridSource: cross-validation deviation %.1f%% "
                        "between %s (%.1f g/kWh) and %s (%.1f g/kWh)",
                        deviation * 100,
                        primary.source_name,
                        primary_mean,
                        other.source_name,
                        other_mean,
                    )
                else:
                    logger.info(
                        "HybridSource: cross-validation OK (%s=%.1f, %s=%.1f, "
                        "deviation=%.1f%%)",
                        primary.source_name,
                        primary_mean,
                        other.source_name,
                        other_mean,
                        deviation * 100,
                    )

        return primary


# ---------------------------------------------------------------------------
# Hourly load profile
# ---------------------------------------------------------------------------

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
