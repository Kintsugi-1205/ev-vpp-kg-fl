"""MOER and SustainGym real-time carbon intensity sources (CAISO)."""

import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import pandas as pd
import requests

# M6/M9: retry/backoff + client-side rate limiting
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log,
)

from infrastructure.data_sources.cache import _global_cache
from infrastructure.data_sources.registry import REGION_REGISTRY
from infrastructure.data_sources.types import RealTimeCarbonResult, RealTimeCarbonSource

logger = logging.getLogger(__name__)

# ── M6/M9: Retry-decorated HTTP helper + client-side rate limiter ──

_last_request_time: float = 0.0
_MIN_REQUEST_INTERVAL_S = 1.0


def _rate_limit() -> None:
    """Enforce minimum interval between API requests."""
    global _last_request_time
    now = time.monotonic()
    elapsed = now - _last_request_time
    if elapsed < _MIN_REQUEST_INTERVAL_S:
        time.sleep(_MIN_REQUEST_INTERVAL_S - elapsed)
    _last_request_time = time.monotonic()


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    retry=retry_if_exception_type((requests.ConnectionError, requests.Timeout)),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)
def _moer_get(url: str, params: Optional[dict] = None, timeout: int = 30) -> requests.Response:
    """Retry-decorated GET with rate limiting for MOER/SustainGym APIs."""
    _rate_limit()
    resp = requests.get(url, params=params, timeout=timeout)
    resp.raise_for_status()
    return resp


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    retry=retry_if_exception_type((requests.ConnectionError, requests.Timeout)),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)
def _moer_session_get(session: requests.Session, url: str, params: Optional[dict] = None, timeout: int = 30) -> requests.Response:
    """Retry-decorated session GET with rate limiting."""
    _rate_limit()
    resp = session.get(url, params=params, timeout=timeout)
    resp.raise_for_status()
    return resp


@retry(
    stop=stop_after_attempt(2),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=retry_if_exception_type((requests.ConnectionError, requests.Timeout)),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)
def _moer_session_post(session: requests.Session, url: str, data: Optional[dict] = None, timeout: int = 30, **kwargs) -> requests.Response:
    """Retry-decorated session POST with rate limiting."""
    _rate_limit()
    resp = session.post(url, data=data, timeout=timeout, **kwargs)
    resp.raise_for_status()
    return resp


# ---------------------------------------------------------------------------
# MOER Real-Time Source (native 5-min, CAISO only)
# ---------------------------------------------------------------------------

class MOERRealTimeSource(RealTimeCarbonSource):
    """Native 5-minute MOER data from SustainGym API.

    Only supports US-CA-CAISO region.
    MOER = Marginal Operation Emission Rate (kg CO2/kWh)
    """

    _API_BASE = "https://api.sustains.org/moer/v1"
    _SUPPORTED_REGIONS = ["us-ca-caiso"]

    def __init__(self, timeout: int = 15):
        self._timeout = timeout
        self._cache_key_prefix = "moer_realtime"

    def is_available(self) -> bool:
        # Always available for CAISO (public API)
        return True

    def supported_regions(self) -> list[str]:
        return self._SUPPORTED_REGIONS

    def resolution_minutes(self) -> int:
        return 5  # Native 5-min resolution

    async def get_current_intensity(self, region: str) -> float:
        if region not in self._SUPPORTED_REGIONS:
            raise ValueError(f"MOER source only supports: {self._SUPPORTED_REGIONS}")

        # MOER provides MEF directly; convert to AEF approximation
        moer_value = await self._fetch_latest_moer(region)
        # MOER is in kg CO2/kWh, convert to g/kWh
        return moer_value * 1000

    async def get_historical_window(
        self,
        region: str,
        lookback_minutes: int = 1440,
    ) -> pd.DataFrame:
        if region not in self._SUPPORTED_REGIONS:
            raise ValueError(f"MOER source only supports: {self._SUPPORTED_REGIONS}")

        cache_key = f"{self._cache_key_prefix}_hist_{region}_{lookback_minutes}"
        cached = _global_cache.get(cache_key)
        if cached is not None:
            return cached.cef_5min

        # Fetch MOER historical data
        df_moer = await self._fetch_moer_historical(region, lookback_minutes)

        if df_moer.empty:
            return df_moer

        # Convert MOER (MEF) to AEF-gen and AEF-consumption
        # MEF ≈ 1.1 × AEF-gen (approximation)
        # AEF-con ≈ 0.85 × AEF-gen (approximation)
        df_moer["CEF_MEF_g_kWh"] = df_moer["moer"] * 1000
        df_moer["CEF_Gen_g_kWh"] = df_moer["CEF_MEF_g_kWh"] / 1.10
        df_moer["CEF_Con_g_kWh"] = df_moer["CEF_Gen_g_kWh"] * 0.85

        # Calculate Green_Ratio
        coal_ref = REGION_REGISTRY.get(region, {}).get("coal_reference_cef", 850.0)
        df_moer["Green_Ratio"] = df_moer["CEF_Gen_g_kWh"].apply(
            lambda cef: max(0.0, min(1.0, 1.0 - cef / coal_ref))
        )

        df_5min = df_moer[["Timestamp", "CEF_Gen_g_kWh", "CEF_Con_g_kWh", "CEF_MEF_g_kWh", "Green_Ratio"]]

        result = RealTimeCarbonResult(
            source_name="MOER",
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
        if region not in self._SUPPORTED_REGIONS:
            raise ValueError(f"MOER source only supports: {self._SUPPORTED_REGIONS}")

        # MOER provides up to 3-hour forecast (36 steps × 5-min)
        df_forecast = await self._fetch_moer_forecast(region, horizon_hours)
        return df_forecast

    async def _fetch_latest_moer(self, region: str) -> float:
        ba = "SGIP_CAISO_PGE"  # Default balancing authority
        url = f"{self._API_BASE}/moer/latest?ba={ba}"

        try:
            resp = _moer_get(url, timeout=self._timeout)
        except Exception as e:
            logger.warning("MOERRealTimeSource: request failed: %s", e)
            raise

        payload = resp.json()
        moer = float(payload.get("moer", 0.5))  # kg CO2/kWh
        return moer

    async def _fetch_moer_historical(self, region: str, lookback_minutes: int) -> pd.DataFrame:
        ba = "SGIP_CAISO_PGE"
        end_time = datetime.now(timezone.utc)
        start_time = end_time - timedelta(minutes=lookback_minutes)

        url = f"{self._API_BASE}/moer/history"
        params = {
            "ba": ba,
            "starttime": start_time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "endtime": end_time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }

        try:
            resp = _moer_get(url, params=params, timeout=self._timeout)
        except Exception as e:
            logger.warning("MOERRealTimeSource: historical request failed: %s", e)
            return pd.DataFrame()

        payload = resp.json()
        records = []
        for entry in payload.get("data", []):
            dt_str = entry.get("datetime")
            moer = entry.get("moer")
            if dt_str and moer is not None:
                records.append({
                    "Timestamp": pd.Timestamp(dt_str),
                    "moer": float(moer),
                })

        if not records:
            return pd.DataFrame()

        return pd.DataFrame(records).sort_values("Timestamp").reset_index(drop=True)

    async def _fetch_moer_forecast(self, region: str, horizon_hours: int) -> pd.DataFrame:
        ba = "SGIP_CAISO_PGE"
        url = f"{self._API_BASE}/moer/forecast?ba={ba}&steps={min(horizon_hours * 12, 36)}"

        try:
            resp = _moer_get(url, timeout=self._timeout)
        except Exception as e:
            logger.warning("MOERRealTimeSource: forecast request failed: %s", e)
            return pd.DataFrame()

        payload = resp.json()
        records = []
        for entry in payload.get("data", []):
            dt_str = entry.get("datetime")
            moer = entry.get("moer")
            if dt_str and moer is not None:
                records.append({
                    "Timestamp": pd.Timestamp(dt_str),
                    "CEF_MEF_g_kWh": float(moer) * 1000,
                    "Confidence_Low": float(entry.get("low", moer * 0.9)) * 1000,
                    "Confidence_High": float(entry.get("high", moer * 1.1)) * 1000,
                })

        if not records:
            return pd.DataFrame()

        return pd.DataFrame(records).sort_values("Timestamp").reset_index(drop=True)


# ---------------------------------------------------------------------------
# SustainGym MOER Source (CAISO only, 5-min native resolution)
# ---------------------------------------------------------------------------

class SustainGymMOERSource(RealTimeCarbonSource):
    """SustainGym MOER data source for CAISO regions.

    Uses SGIPSIGNAL API (https://sgipsignal.com) to fetch real-time MOER
    (Marginal Operation Emission Rate) data at 5-minute resolution.

    Supported zones:
    - SGIP_CAISO_PGE (Pacific Gas & Electric)
    - SGIP_CAISO_SCE (Southern California Edison)

    Authentication:
    - Default: caltech / caltechsgip.2022
    - Override with env vars: SGIPSIGNAL_USER, SGIPSIGNAL_PASS

    Data conversion:
    - MOER is MEF (kg CO2/kWh) → convert to g/kWh
    - CEF_Gen = CEF_MEF / 1.10 (approximation)
    - CEF_Con = CEF_Gen × 0.85 (approximation)
    - Green_Ratio = 1 - CEF_Gen / coal_reference_cef
    """

    _API_BASE = "https://sgipsignal.com"
    _MOER_PATH = "/sgipmoer/"
    _FORECAST_PATH = "/sgipforecast/"
    _LOGIN_PATH = "/login/"
    _ZONES = ["SGIP_CAISO_PGE", "SGIP_CAISO_SCE"]

    def __init__(self, username: Optional[str] = None, password: Optional[str] = None, timeout: int = 30):
        self._timeout = timeout
        # H16 fix: NO hardcoded default credentials — require env vars or explicit params
        self._username = username or os.environ.get("SGIPSIGNAL_USER", "")
        self._password = password or os.environ.get("SGIPSIGNAL_PASS", "")
        self._session = requests.Session()
        self._logged_in = False

    def _login(self) -> bool:
        """Login to SGIPSIGNAL API."""
        try:
            login_url = f"{self._API_BASE}{self._LOGIN_PATH}"
            response = _moer_session_post(
                self._session,
                login_url,
                data={"username": self._username, "password": self._password},
                timeout=self._timeout,
                allow_redirects=True,
            )
            self._logged_in = True
            logger.info("SustainGymMOERSource: logged in successfully")
            return True
        except Exception as e:
            logger.warning("SustainGymMOERSource: login failed: %s", e)
            self._logged_in = False
            return False

    def _ensure_session(self) -> bool:
        """Ensure we have a valid session."""
        if not self._logged_in:
            return self._login()
        return True

    def is_available(self) -> bool:
        """Check if SGIPSIGNAL API is accessible.

        Returns False when credentials are not configured (H16 fix).
        """
        if not self._username or not self._password:
            logger.debug("SustainGymMOERSource: credentials not configured (set SGIPSIGNAL_USER/SGIPSIGNAL_PASS)")
            return False
        try:
            return self._ensure_session()
        except Exception:
            return False

    def supported_regions(self) -> list[str]:
        """Return supported CAISO sub-regions."""
        return ["us-ca-caiso-pge", "us-ca-caiso-sce"]

    def resolution_minutes(self) -> int:
        """Native 5-minute resolution."""
        return 5

    async def get_current_intensity(self, region: str) -> float:
        """Get current MOER value (converted to CEF_Gen g/kWh)."""
        zone = self._get_zone(region)
        if not zone:
            raise ValueError(f"Unsupported region for SustainGym: {region}")

        # Fetch latest MOER
        df = await self._fetch_moer(zone, lookback_minutes=5)
        if df.empty:
            raise ValueError("No MOER data available")

        latest_moer = df.iloc[-1]
        cef_mef = latest_moer["CEF_MEF_g_kWh"]
        cef_gen = latest_moer["CEF_Gen_g_kWh"]
        return cef_gen

    async def get_historical_window(
        self,
        region: str,
        lookback_minutes: int = 1440,
    ) -> pd.DataFrame:
        """Get historical MOER data.

        Args:
            region: Region identifier (us-ca-caiso-pge or us-ca-caiso-sce)
            lookback_minutes: How far back to retrieve (max 31 days)

        Returns:
            DataFrame with 5-min CEF data
        """
        zone = self._get_zone(region)
        if not zone:
            raise ValueError(f"Unsupported region for SustainGym: {region}")

        # Fetch MOER data
        df = await self._fetch_moer(zone, lookback_minutes)
        return df

    async def get_forecast(
        self,
        region: str,
        horizon_hours: int = 3,
    ) -> pd.DataFrame:
        """Get MOER forecast (max 3 hours)."""
        zone = self._get_zone(region)
        if not zone:
            raise ValueError(f"Unsupported region for SustainGym: {region}")

        # SustainGym provides 36 forecast steps (3 hours at 5-min)
        df = await self._fetch_forecast(zone)
        return df

    def _get_zone(self, region: str) -> Optional[str]:
        """Map region to SGIP zone."""
        region_config = REGION_REGISTRY.get(region, {})
        return region_config.get("sustaingym_zone")

    async def _fetch_moer(self, zone: str, lookback_minutes: int) -> pd.DataFrame:
        """Fetch historical MOER data from SGIPSIGNAL API."""
        if not self._ensure_session():
            raise RuntimeError("Not logged in to SGIPSIGNAL API")

        try:
            # Calculate time range
            end_time = datetime.now(timezone.utc)
            start_time = end_time - timedelta(minutes=lookback_minutes)

            # SGIP API expects ISO 8601 format
            start_str = start_time.strftime("%Y-%m-%dT%H:%M:%S+0000")
            end_str = end_time.strftime("%Y-%m-%dT%H:%M:%S+0000")

            # Fetch MOER data
            url = f"{self._API_BASE}{self._MOER_PATH}"
            params = {
                "ba": zone,
                "starttimestr": start_str,
                "endtimestr": end_str,
                "req_type": "historical",
            }

            response = _moer_session_get(self._session, url, params=params, timeout=self._timeout)

            # Parse response (CSV or JSON)
            df = self._parse_moer_response(response)

            # Convert MOER to CEF
            df = self._moer_to_cef(df, zone)

            return df

        except Exception as e:
            logger.error("SustainGymMOERSource: failed to fetch MOER data: %s", e)
            raise

    async def _fetch_forecast(self, zone: str) -> pd.DataFrame:
        """Fetch MOER forecast from SGIPSIGNAL API."""
        if not self._ensure_session():
            raise RuntimeError("Not logged in to SGIPSIGNAL API")

        try:
            url = f"{self._API_BASE}{self._FORECAST_PATH}"
            params = {"ba": zone}

            response = _moer_session_get(self._session, url, params=params, timeout=self._timeout)

            # Parse forecast response (columns f1-f36)
            df = self._parse_forecast_response(response)

            # Convert MOER to CEF
            df = self._moer_to_cef(df, zone)

            return df

        except Exception as e:
            logger.error("SustainGymMOERSource: failed to fetch forecast: %s", e)
            raise

    def _parse_moer_response(self, response) -> pd.DataFrame:
        """Parse MOER API response."""
        content_type = response.headers.get("Content-Type", "")

        if "text/csv" in content_type or response.text.startswith("time,moer"):
            # CSV format
            from io import StringIO
            df = pd.read_csv(StringIO(response.text), parse_dates=["time"])
            df.set_index("time", inplace=True)
        else:
            # JSON format
            data = response.json()
            df = pd.DataFrame(data)
            if "time" in df.columns:
                df["time"] = pd.to_datetime(df["time"], utc=True)
                df.set_index("time", inplace=True)

        df.sort_index(inplace=True)
        df.ffill(inplace=True)  # Forward fill NaN
        return df

    def _parse_forecast_response(self, response) -> pd.DataFrame:
        """Parse forecast API response (f1-f36 columns)."""
        data = response.json()
        df = pd.DataFrame(data)

        # Convert forecast columns to timestamped rows
        if "time" in df.columns:
            df["time"] = pd.to_datetime(df["time"], utc=True)
            df.set_index("time", inplace=True)

        return df

    def _moer_to_cef(self, df: pd.DataFrame, zone: str) -> pd.DataFrame:
        """Convert MOER (kg CO2/kWh) to CEF triple perspective (g/kWh)."""
        if "moer" not in df.columns:
            raise ValueError("MOER column not found in data")

        # M8 fix: work on a copy to avoid mutating the input DataFrame
        df = df.copy()

        # Get coal reference CEF for region
        region_config = next(
            (r for r in REGION_REGISTRY.values() if r.get("sustaingym_zone") == zone),
            {}
        )
        coal_ref = region_config.get("coal_reference_cef", 850.0)

        # Convert MOER to MEF (kg → g)
        df["CEF_MEF_g_kWh"] = df["moer"] * 1000.0

        # Derive AEF-Gen (approximation: MEF ≈ 1.1 × AEF-Gen)
        df["CEF_Gen_g_kWh"] = df["CEF_MEF_g_kWh"] / 1.10

        # Derive AEF-Con (approximation)
        df["CEF_Con_g_kWh"] = df["CEF_Gen_g_kWh"] * 0.85

        # Calculate Green_Ratio
        df["Green_Ratio"] = (1.0 - df["CEF_Gen_g_kWh"] / coal_ref).clip(0.0, 1.0)

        # Rename index to Timestamp
        df.index.name = "Timestamp"
        df.reset_index(inplace=True)

        return df[["Timestamp", "CEF_Gen_g_kWh", "CEF_Con_g_kWh", "CEF_MEF_g_kWh", "Green_Ratio"]]
