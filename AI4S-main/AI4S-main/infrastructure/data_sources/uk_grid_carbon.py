"""UK National Grid Carbon Intensity data source.

Provides real-time and historical carbon intensity data from the UK National Grid
Carbon Intensity API (https://api.carbonintensity.org.uk):
  - Regional carbon intensity (30-min resolution)
  - Fuel mix breakdown
  - Historical data archive

Integrates with the V5 architecture as a RealTimeCarbonSource, supporting:
  - get_historical_window(): 24h historical data interpolated to 5-min
  - get_current_intensity(): Current carbon intensity
  - get_forecast(): Short-term forecast (UK API provides 24h forecast)

Supported regions:
  - uk-national: UK national grid
  - uk-scotland: Scotland region (region_id=2)
"""

import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import numpy as np
import pandas as pd
import requests
from scipy.interpolate import PchipInterpolator

from infrastructure.data_sources import (
    RealTimeCarbonSource,
    RealTimeCarbonResult,
    REGION_REGISTRY,
    CarbonDataCache,
    _global_cache,
)

logger = logging.getLogger(__name__)


class UKGridCarbonSource(RealTimeCarbonSource):
    """Real-time carbon intensity from UK National Grid Carbon Intensity API.

    Provides 30-min resolution data which is interpolated to 5-min using PCHIP.
    API is public and does not require authentication.

    API endpoints:
    - Regional intensity: /regional/intensity/{from}/{to}/regionid/{id}
    - National intensity: /intensity/{from}/{to}
    - Forecast: /regional/intensity/{from}/{to}/regionid/{id} (future timestamps)

    Region IDs:
    - 1: England
    - 2: Scotland
    - 3: Wales
    - 4: North East
    - 5: North West
    - 6: Yorkshire
    - 7: East Midlands
    - 8: West Midlands
    - 9: East
    - 10: South East
    - 11: South West
    - 12: London
    - 13: South England
    """

    _API_BASE = "https://api.carbonintensity.org.uk"
    _REGION_MAP = {
        "uk-national": None,  # National (no region_id)
        "uk-scotland": 2,
    }

    def __init__(self, timeout: int = 15):
        self._timeout = timeout
        self._cache_key_prefix = "uk_grid_carbon"

    def is_available(self) -> bool:
        """Check if UK Grid API is accessible."""
        try:
            resp = requests.get(f"{self._API_BASE}/intensity", timeout=self._timeout)
            return resp.status_code == 200
        except Exception:
            return False

    def supported_regions(self) -> list[str]:
        return list(self._REGION_MAP.keys())

    def resolution_minutes(self) -> int:
        return 30  # Native 30-min, interpolated to 5-min

    async def get_current_intensity(self, region: str) -> float:
        """Get current carbon intensity for a UK region."""
        cache_key = f"{self._cache_key_prefix}_current_{region}"
        cached = _global_cache.get(cache_key)
        if cached is not None and not cached.cef_5min.empty:
            return float(cached.cef_5min["CEF_Gen_g_kWh"].iloc[-1])

        region_id = self._REGION_MAP.get(region)
        df = await self._fetch_intensity_data(
            region, lookback_minutes=60, region_id=region_id
        )

        if df.empty:
            raise ValueError(f"No carbon intensity data for region: {region}")

        return float(df["CEF_Gen_g_kWh"].iloc[-1])

    async def get_historical_window(
        self,
        region: str,
        lookback_minutes: int = 1440,
    ) -> pd.DataFrame:
        """Get historical carbon intensity data for a UK region.

        Args:
            region: Region identifier (uk-national or uk-scotland)
            lookback_minutes: How far back to retrieve (default 24h)

        Returns:
            DataFrame with 5-min resolution CEF data:
              - Timestamp
              - CEF_Gen_g_kWh, CEF_Con_g_kWh, CEF_MEF_g_kWh
              - Green_Ratio
        """
        cache_key = f"{self._cache_key_prefix}_hist_{region}_{lookback_minutes}"
        cached = _global_cache.get(cache_key)
        if cached is not None:
            return cached.cef_5min

        region_id = self._REGION_MAP.get(region)
        df_30min = await self._fetch_intensity_data(
            region, lookback_minutes, region_id=region_id
        )

        if df_30min.empty:
            return pd.DataFrame()

        # Interpolate to 5-min resolution
        df_5min = _interpolate_uk_to_5min(df_30min, region)

        result = RealTimeCarbonResult(
            source_name="UKGridCarbon",
            fetch_time=datetime.now(timezone.utc).isoformat(),
            data_hash="",  # Would hash raw response
            cef_5min=df_5min,
            is_actual=True,
            resolution_minutes=5,
            region=region,
        )
        _global_cache.set(cache_key, result)

        return df_5min

    async def get_forecast(
        self,
        region: str,
        horizon_hours: int = 24,
    ) -> pd.DataFrame:
        """Get forecast carbon intensity from UK Grid API.

        The UK API provides up to 48 hours of forecast data at 30-min resolution.

        Args:
            region: Region identifier
            horizon_hours: Forecast horizon (max 48)

        Returns:
            DataFrame with forecast CEF data
        """
        region_id = self._REGION_MAP.get(region)

        try:
            # UK API forecast is embedded in intensity data (future timestamps)
            df_forecast_30min = await self._fetch_forecast_data(region, region_id)

            if df_forecast_30min.empty:
                return pd.DataFrame()

            # Interpolate to 5-min
            df_5min = _interpolate_uk_to_5min(df_forecast_30min, region)

            # Add confidence bounds (wider for longer horizons)
            now = datetime.now(timezone.utc)
            for idx, row in df_5min.iterrows():
                hours_ahead = (row["Timestamp"] - now).total_seconds() / 3600.0
                uncertainty = min(0.3, 0.05 + 0.01 * hours_ahead)  # 5% to 30%
                df_5min.at[idx, "Confidence_Low"] = row["CEF_Gen_g_kWh"] * (1 - uncertainty)
                df_5min.at[idx, "Confidence_High"] = row["CEF_Gen_g_kWh"] * (1 + uncertainty)

            return df_5min[["Timestamp", "CEF_Gen_g_kWh", "Confidence_Low", "Confidence_High"]]

        except Exception as e:
            logger.warning("UKGridCarbonSource: forecast failed: %s", e)
            return pd.DataFrame()

    async def _fetch_intensity_data(
        self,
        region: str,
        lookback_minutes: int,
        region_id: Optional[int] = None,
    ) -> pd.DataFrame:
        """Fetch historical intensity data from UK Grid API."""
        end_time = datetime.now(timezone.utc)
        start_time = end_time - timedelta(minutes=lookback_minutes)

        start_str = start_time.strftime("%Y-%m-%dT%H:%MZ")
        end_str = end_time.strftime("%Y-%m-%dT%H:%MZ")

        if region_id is not None:
            url = f"{self._API_BASE}/regional/intensity/{start_str}/{end_str}/regionid/{region_id}"
        else:
            url = f"{self._API_BASE}/intensity/{start_str}/{end_str}"

        try:
            resp = requests.get(url, timeout=self._timeout)
            resp.raise_for_status()
        except Exception as e:
            logger.warning("UKGridCarbonSource: request failed: %s", e)
            return pd.DataFrame()

        payload = resp.json()

        # Parse response - different structure for regional vs national
        if region_id is not None:
            # Regional: data.data contains the array
            data_list = payload.get("data", {}).get("data", [])
        else:
            # National: data contains the array
            data_list = payload.get("data", [])

        if not data_list:
            return pd.DataFrame()

        records = []
        region_config = REGION_REGISTRY.get(region, {})
        coal_ref = region_config.get("coal_reference_cef", 852.5)

        for entry in data_list:
            dt_str = entry.get("from")
            intensity_data = entry.get("intensity", {})

            # Prefer actual, fallback to forecast
            actual = intensity_data.get("actual")
            forecast = intensity_data.get("forecast")
            
            # UK API may return 0 for actual when data is not yet available
            # In that case, use forecast
            if actual is not None and actual > 0:
                ci_value = actual
            elif forecast is not None and forecast > 0:
                ci_value = forecast
            else:
                # Skip entries with no valid data
                continue

            if dt_str is None:
                continue

            dt_obj = pd.Timestamp(dt_str, tz="UTC")
            ci_gen = float(ci_value)

            # Calculate triple-perspective CEFs
            # UK National Grid provides average carbon intensity (AEF-Gen equivalent)
            cef_con = ci_gen * 0.88  # Accounting for transmission losses
            cef_mef = ci_gen * 1.15  # Marginal is typically higher (fossil peakers)
            green_ratio = max(0.0, min(1.0, 1.0 - ci_gen / coal_ref))

            records.append({
                "Timestamp": dt_obj,
                "CEF_Gen_g_kWh": round(ci_gen, 1),
                "CEF_Con_g_kWh": round(cef_con, 1),
                "CEF_MEF_g_kWh": round(cef_mef, 1),
                "Green_Ratio": round(green_ratio, 4),
            })

        if not records:
            return pd.DataFrame()

        df = pd.DataFrame(records).sort_values("Timestamp").reset_index(drop=True)

        logger.info(
            "UKGridCarbonSource: fetched %d data points, CI=%.1f-%.1f g/kWh",
            len(df), df["CEF_Gen_g_kWh"].min(), df["CEF_Gen_g_kWh"].max()
        )

        return df

    async def _fetch_forecast_data(
        self,
        region: str,
        region_id: Optional[int] = None,
    ) -> pd.DataFrame:
        """Fetch forecast intensity data from UK Grid API."""
        # UK API provides forecast for next 48 hours
        start_time = datetime.now(timezone.utc)
        end_time = start_time + timedelta(hours=48)

        start_str = start_time.strftime("%Y-%m-%dT%H:%MZ")
        end_str = end_time.strftime("%Y-%m-%dT%H:%MZ")

        if region_id is not None:
            url = f"{self._API_BASE}/regional/intensity/{start_str}/{end_str}/regionid/{region_id}"
        else:
            url = f"{self._API_BASE}/intensity/{start_str}/{end_str}"

        try:
            resp = requests.get(url, timeout=self._timeout)
            resp.raise_for_status()
        except Exception as e:
            logger.warning("UKGridCarbonSource: forecast request failed: %s", e)
            return pd.DataFrame()

        payload = resp.json()

        if region_id is not None:
            data_list = payload.get("data", {}).get("data", [])
        else:
            data_list = payload.get("data", [])

        # Filter only future entries (forecast)
        now = datetime.now(timezone.utc)
        forecast_entries = []
        for entry in data_list:
            dt_str = entry.get("from")
            if dt_str:
                dt_obj = pd.Timestamp(dt_str, tz="UTC")
                if dt_obj >= now:
                    forecast_entries.append(entry)

        if not forecast_entries:
            return pd.DataFrame()

        # Reuse intensity parsing logic
        records = []
        region_config = REGION_REGISTRY.get(region, {})
        coal_ref = region_config.get("coal_reference_cef", 852.5)

        for entry in forecast_entries:
            dt_str = entry.get("from")
            intensity_data = entry.get("intensity", {})
            ci_value = intensity_data.get("forecast")  # Forecasts are always 'forecast'

            if dt_str is None or ci_value is None:
                continue

            dt_obj = pd.Timestamp(dt_str, tz="UTC")
            ci_gen = float(ci_value)
            cef_con = ci_gen * 0.88
            cef_mef = ci_gen * 1.15
            green_ratio = max(0.0, min(1.0, 1.0 - ci_gen / coal_ref))

            records.append({
                "Timestamp": dt_obj,
                "CEF_Gen_g_kWh": round(ci_gen, 1),
                "CEF_Con_g_kWh": round(cef_con, 1),
                "CEF_MEF_g_kWh": round(cef_mef, 1),
                "Green_Ratio": round(green_ratio, 4),
            })

        if not records:
            return pd.DataFrame()

        return pd.DataFrame(records).sort_values("Timestamp").reset_index(drop=True)


def _interpolate_uk_to_5min(df_30min: pd.DataFrame, region: str) -> pd.DataFrame:
    """Interpolate UK 30-min data to 5-min resolution using PCHIP.

    Args:
        df_30min: DataFrame with 30-min resolution CEF data
        region: Region identifier

    Returns:
        DataFrame with 5-min resolution
    """
    if df_30min.empty or len(df_30min) < 2:
        return df_30min

    region_config = REGION_REGISTRY.get(region, {})
    coal_ref = region_config.get("coal_reference_cef", 852.5)

    timestamps = pd.to_datetime(df_30min["Timestamp"])
    t_minutes = (timestamps - timestamps.min()).dt.total_seconds() / 60.0

    t_max = t_minutes.max()
    t_5min = np.arange(0, t_max + 5, 5)

    result_records = []

    for col in ["CEF_Gen_g_kWh", "CEF_Con_g_kWh", "CEF_MEF_g_kWh"]:
        if col not in df_30min.columns:
            continue

        values = df_30min[col].values

        try:
            interpolator = PchipInterpolator(t_minutes.values, values)
            interpolated = interpolator(t_5min)

            min_val = values.min() * 0.8
            max_val = values.max() * 1.2
            interpolated = np.clip(interpolated, min_val, max_val)

        except Exception as e:
            logger.warning("PCHIP interpolation failed for %s: %s", col, e)
            from scipy.interpolate import interp1d
            interpolator = interp1d(
                t_minutes.values, values, kind="linear", fill_value="extrapolate"
            )
            interpolated = interpolator(t_5min)
            interpolated = np.clip(interpolated, values.min() * 0.8, values.max() * 1.2)

        ts_5min = [timestamps.min() + timedelta(minutes=int(m)) for m in t_5min]

        for i, (ts, cef) in enumerate(zip(ts_5min, interpolated)):
            if i >= len(result_records):
                result_records.append({"Timestamp": ts})
            result_records[i][col] = cef

    if not result_records:
        return pd.DataFrame()

    df_5min = pd.DataFrame(result_records)

    # Interpolate Green_Ratio
    if "Green_Ratio" in df_30min.columns:
        values = df_30min["Green_Ratio"].values
        try:
            interpolator = PchipInterpolator(t_minutes.values, values)
            green_ratio = interpolator(t_5min)
            green_ratio = np.clip(green_ratio, 0.0, 1.0)
        except Exception:
            green_ratio = 1.0 - df_5min["CEF_Gen_g_kWh"] / coal_ref
            green_ratio = green_ratio.clip(0.0, 1.0)
    else:
        green_ratio = 1.0 - df_5min["CEF_Gen_g_kWh"] / coal_ref
        green_ratio = green_ratio.clip(0.0, 1.0)

    df_5min["Green_Ratio"] = green_ratio

    return df_5min
