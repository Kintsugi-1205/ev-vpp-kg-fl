"""ElectricityMap real-time carbon intensity source (hourly -> 5-min interpolation)."""

import hashlib
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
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
from infrastructure.data_sources.types import (
    CarbonBaselineResult,
    CEFDataPackage,
    ElectricityMixResult,
    RealTimeCarbonResult,
    RealTimeCarbonSource,
    TotalLoadResult,
)

logger = logging.getLogger(__name__)

# ── M6/M9: Retry-decorated HTTP helper + client-side rate limiter ──

_last_request_time: float = 0.0
_MIN_REQUEST_INTERVAL_S = 1.0  # At most 1 request/second (M9 rate limiting)


def _rate_limit() -> None:
    """Enforce minimum interval between API requests (client-side rate limit)."""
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
def _em_get(url: str, headers: dict, timeout: int = 15) -> requests.Response:
    """Retry-decorated GET request for ElectricityMap API (M6 fix).

    Retries up to 3 times with exponential backoff on ConnectionError/Timeout.
    Enforces client-side rate limiting before each request (M9 fix).
    Raises on HTTP errors (4xx/5xx) without retry.
    """
    _rate_limit()
    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    return resp


def _get_em_api_key() -> str:
    """Get EM API key from env var or config file."""
    # Check env var first
    api_key = os.environ.get("ELECTRICITYMAP_API_KEY", "")
    if api_key:
        return api_key

    # Check config file (simple text parsing to avoid yaml dependency)
    try:
        config_path = Path(__file__).parent.parent.parent / "config" / "params.yaml"
        if config_path.exists():
            with open(config_path) as f:
                for line in f:
                    if "api_key:" in line and "api_key_env" not in line:
                        # Extract value: api_key: "xxx" or api_key: xxx
                        parts = line.split(":", 1)
                        if len(parts) == 2:
                            value = parts[1].strip().split("#")[0].strip()  # Remove comment
                            value = value.strip('"').strip("'")  # Remove quotes
                            if value and value != '""':
                                return value
    except Exception as e:
        logger.debug("Failed to load EM API key from config: %s", e)

    return ""


class ElectricityMapRealTimeSource(RealTimeCarbonSource):
    """Real-time carbon intensity from electricityMap API.

    Provides hourly data which is interpolated to 5-minute resolution using PCHIP.
    Requires ELECTRICITYMAP_API_KEY environment variable.
    """

    _API_BASE = "https://api.electricitymap.org/v3"
    _ZONE_MAP = {
        "cn-east-shanghai": "CN",
        "us-ca-caiso": "US-CAL-CISO",
        "uk-national": "GB",
        "uk-scotland": "GB",
    }

    def __init__(self, timeout: int = 15):
        self._timeout = timeout
        self._cache_key_prefix = "em_realtime"

    def is_available(self) -> bool:
        """Check if EM API key is configured."""
        return bool(_get_em_api_key())

    def supported_regions(self) -> list[str]:
        return list(self._ZONE_MAP.keys())

    def resolution_minutes(self) -> int:
        return 60  # Native hourly, interpolated to 5-min

    async def get_current_intensity(self, region: str) -> float:
        cache_key = f"{self._cache_key_prefix}_current_{region}"
        cached = _global_cache.get(cache_key)
        if cached is not None and not cached.cef_5min.empty:
            # Return latest 5-min value
            return float(cached.cef_5min["CEF_Gen_g_kWh"].iloc[-1])

        zone = self._ZONE_MAP.get(region)
        if not zone:
            raise ValueError(f"Unsupported region for ElectricityMap: {region}")

        api_key = _get_em_api_key()
        # M11 fix: validate API key before making request
        if not api_key:
            raise ValueError(
                "ElectricityMap API key not configured. "
                "Set ELECTRICITYMAP_API_KEY env var or add to config/params.yaml"
            )

        url = f"{self._API_BASE}/carbon-intensity/latest?zone={zone}"
        headers = {"auth-token": api_key}

        try:
            import asyncio
            resp = await asyncio.to_thread(
                _em_get, url, headers=headers, timeout=self._timeout
            )
            resp.raise_for_status()
        except Exception as e:
            logger.warning("ElectricityMapRealTimeSource: request failed: %s", e)
            raise

        payload = resp.json()
        carbon_intensity = float(payload.get("carbonIntensity", 0))

        return carbon_intensity

    async def get_historical_window(
        self,
        region: str,
        lookback_minutes: int = 1440,
    ) -> pd.DataFrame:
        import asyncio

        cache_key = f"{self._cache_key_prefix}_hist_{region}_{lookback_minutes}"
        cached = _global_cache.get(cache_key)
        if cached is not None:
            return cached.cef_5min

        zone = self._ZONE_MAP.get(region)
        if not zone:
            raise ValueError(f"Unsupported region for ElectricityMap: {region}")

        api_key = _get_em_api_key()
        if not api_key:
            raise ValueError(
                "ElectricityMap API key not configured. "
                "Set ELECTRICITYMAP_API_KEY env var or add to config/params.yaml"
            )

        end_time = datetime.now(timezone.utc)
        start_time = end_time - timedelta(minutes=lookback_minutes)

        # Fetch carbon intensity history (async via to_thread — H17 fix)
        url_ci = f"{self._API_BASE}/carbon-intensity/history?zone={zone}"
        headers = {"auth-token": api_key}

        try:
            resp_ci = await asyncio.to_thread(
                _em_get, url_ci, headers=headers, timeout=self._timeout
            )
            resp_ci.raise_for_status()
        except Exception as e:
            logger.warning("ElectricityMapRealTimeSource: CI request failed: %s", e)
            raise

        raw_text = resp_ci.text
        data_hash = hashlib.sha256(raw_text.encode()).hexdigest()
        fetch_time = datetime.now(timezone.utc).isoformat()

        payload_ci = resp_ci.json()
        hourly_data = payload_ci.get("history") or payload_ci.get("data") or []

        # Fetch latest electricity mix data (used as representative for the period)
        # Assumption: National mix proportions are scaled to regional level
        latest_mix = {}
        try:
            url_mix = f"{self._API_BASE}/power-breakdown/latest?zone={zone}"
            resp_mix = await asyncio.to_thread(
                _em_get, url_mix, headers=headers, timeout=self._timeout
            )
            resp_mix.raise_for_status()
            payload_mix = resp_mix.json()

            # Extract mix data from response
            mix_entries = payload_mix.get("data", [])
            if mix_entries:
                latest_mix = mix_entries[0].get("mix", {})
                logger.info(
                    "EM electricity-mix: %d sources, fossil-free=%.1f%%",
                    len([v for v in latest_mix.values() if v and v > 0]),
                    self._calc_fossil_free_pct(latest_mix)
                )
        except Exception as e:
            logger.warning("ElectricityMapRealTimeSource: mix data unavailable: %s", e)

        records = []
        for entry in hourly_data:
            dt_str = entry.get("datetime") or entry.get("startDate") or ""
            carbon_intensity = entry.get("carbonIntensity")
            if carbon_intensity is None:
                continue

            dt_obj = pd.Timestamp(dt_str)

            # Use latest mix data to calculate CEF and Green_Ratio
            # The mix represents national proportions, assumed proportional to region
            if latest_mix:
                cef_values = self._mix_to_cef(latest_mix, region)
                # Scale CEF to match reported carbon intensity
                reported_ci = float(carbon_intensity)
                calculated_ci = cef_values['CEF_Gen_g_kWh']

                if calculated_ci > 0:
                    # Scale factor to match reported CI
                    scale = reported_ci / calculated_ci
                    cef_gen = reported_ci  # Use reported CI as ground truth
                    cef_con = cef_values['CEF_Con_g_kWh'] * scale
                    cef_mef = cef_values['CEF_MEF_g_kWh'] * scale
                    green_ratio = cef_values['Green_Ratio']  # Use mix-based green ratio
                else:
                    cef_gen = reported_ci
                    cef_con = reported_ci * 0.85
                    cef_mef = reported_ci * 1.10
                    green_ratio = 0.1
            else:
                # Fallback: use reported carbon intensity only
                cef_gen = float(carbon_intensity)
                region_config = REGION_REGISTRY.get(region, {})
                coal_ref = region_config.get("coal_reference_cef", 877.8)
                green_ratio = max(0.0, min(1.0, 1.0 - cef_gen / coal_ref))
                cef_con = cef_gen * 0.85
                cef_mef = cef_gen * 1.10

            records.append({
                "Timestamp": dt_obj,
                "CEF_Gen_g_kWh": cef_gen,
                "CEF_Con_g_kWh": cef_con,
                "CEF_MEF_g_kWh": cef_mef,
                "Green_Ratio": green_ratio,
            })

        if not records:
            return pd.DataFrame()

        df_hourly = pd.DataFrame(records).sort_values("Timestamp").reset_index(drop=True)

        # Interpolate to 5-minute resolution
        from infrastructure.data_sources.interpolated import _interpolate_to_5min
        df_5min = _interpolate_to_5min(df_hourly, region)

        result = RealTimeCarbonResult(
            source_name="ElectricityMap",
            fetch_time=fetch_time,
            data_hash=data_hash,
            cef_5min=df_5min,
            raw_response=raw_text[:5000],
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
        # ElectricityMap doesn't provide forecast, return empty
        logger.warning("ElectricityMapRealTimeSource: forecast not available")
        return pd.DataFrame()

    async def get_electricity_mix(
        self,
        region: str,
        lookback_hours: int = 24,
    ) -> list[ElectricityMixResult]:
        """获取电力结构数据 (发电来源分解).

        Args:
            region: 区域标识符
            lookback_hours: 回溯小时数 (默认24小时)

        Returns:
            ElectricityMixResult 列表，按时间排序
        """
        import asyncio

        zone = self._ZONE_MAP.get(region)
        if not zone:
            raise ValueError(f"Unsupported region for ElectricityMap: {region}")

        api_key = _get_em_api_key()
        if not api_key:
            raise ValueError(
                "ElectricityMap API key not configured. "
                "Set ELECTRICITYMAP_API_KEY env var or add to config/params.yaml"
            )

        url = f"{self._API_BASE}/power-breakdown/latest?zone={zone}"
        headers = {"auth-token": api_key}

        try:
            resp = await asyncio.to_thread(
                _em_get, url, headers=headers, timeout=self._timeout
            )
            resp.raise_for_status()
        except Exception as e:
            logger.warning("ElectricityMap electricity-mix request failed: %s", e)
            raise

        raw_text = resp.text
        data_hash = hashlib.sha256(raw_text.encode()).hexdigest()
        payload = resp.json()

        # 解析响应
        mix_results = []
        data_list = payload.get("data", [])

        for entry in data_list:
            dt_str = entry.get("datetime", "")
            mix_data = entry.get("mix", {})

            if not mix_data:
                continue

            # 计算总发电量
            total_mw = sum(v for v in mix_data.values() if v is not None and v > 0)

            # 计算清洁能源比例
            fossil_sources = {'coal', 'gas', 'oil'}
            fossil_total = sum(
                mix_data.get(source, 0) or 0
                for source in fossil_sources
            )
            fossil_free_pct = ((total_mw - fossil_total) / total_mw * 100) if total_mw > 0 else 0

            mix_result = ElectricityMixResult(
                zone=zone,
                datetime=dt_str,
                production_breakdown={k: v for k, v in mix_data.items() if v is not None},
                total_production=total_mw,
                fossil_free_percentage=round(fossil_free_pct, 2),
                data_hash=data_hash,
                raw_response=raw_text[:2000],
            )
            mix_results.append(mix_result)

        logger.info(
            "ElectricityMap electricity-mix: %d data points, fossil-free=%.1f%%",
            len(mix_results),
            mix_results[0].fossil_free_percentage if mix_results else 0
        )

        return mix_results

    def _mix_to_cef(
        self,
        mix: dict[str, float],
        region: str,
    ) -> dict[str, float]:
        """将电力结构转换为碳强度值.

        Args:
            mix: 发电结构 {'coal': MW, 'wind': MW, ...}
            region: 区域标识符

        Returns:
            {CEF_Gen_g_kWh, CEF_Con_g_kWh, CEF_MEF_g_kWh, Green_Ratio}
        """
        # 各能源类型的生命周期碳强度 (gCO2eq/kWh)
        source_cefs = {
            'coal': 852.5,
            'gas': 460.0,
            'oil': 750.0,
            'nuclear': 12.6,
            'hydro': 24.0,
            'wind': 12.1,
            'solar': 44.0,
            'biomass': 230.0,
            'geothermal': 38.0,
            'battery discharge': 500.0,
            'hydro discharge': 24.0,
            'unknown': 500.0,
        }

        # 计算总发电量
        total_mw = sum(v for v in mix.values() if v is not None and v > 0)
        if total_mw == 0:
            return {
                'CEF_Gen_g_kWh': 500.0,
                'CEF_Con_g_kWh': 425.0,
                'CEF_MEF_g_kWh': 550.0,
                'Green_Ratio': 0.1,
            }

        # 计算加权平均碳强度
        cef_gen = 0.0
        renewable_mw = 0.0

        for source, mw in mix.items():
            if mw is None or mw <= 0:
                continue

            share = mw / total_mw
            cef = source_cefs.get(source, source_cefs.get('unknown', 500.0))
            cef_gen += share * cef

            if source in ['wind', 'solar', 'hydro', 'geothermal']:
                renewable_mw += mw

        # Consumption-side CEF
        cef_con = cef_gen * 0.88

        # Marginal Emission Factor
        fossil_mix = {
            'coal': mix.get('coal', 0) or 0,
            'gas': mix.get('gas', 0) or 0,
            'oil': mix.get('oil', 0) or 0,
        }
        fossil_total = sum(fossil_mix.values())

        if fossil_total > 0:
            cef_mef = (
                fossil_mix['coal'] / fossil_total * source_cefs['coal'] +
                fossil_mix['gas'] / fossil_total * source_cefs['gas'] +
                fossil_mix['oil'] / fossil_total * source_cefs['oil']
            )
        else:
            cef_mef = cef_gen

        green_ratio = renewable_mw / total_mw if total_mw > 0 else 0.0

        return {
            'CEF_Gen_g_kWh': round(cef_gen, 1),
            'CEF_Con_g_kWh': round(cef_con, 1),
            'CEF_MEF_g_kWh': round(cef_mef, 1),
            'Green_Ratio': round(green_ratio, 4),
        }

    def _calc_fossil_free_pct(self, mix: dict) -> float:
        """Calculate fossil-free percentage from mix data."""
        total = sum(v for v in mix.values() if v is not None and v > 0)
        if total == 0:
            return 0.0
        fossil_sources = {'coal', 'gas', 'oil'}
        fossil_total = sum(mix.get(s, 0) or 0 for s in fossil_sources)
        return (total - fossil_total) / total * 100

    async def get_total_load(
        self,
        region: str,
        lookback_hours: int = 24,
    ) -> list[TotalLoadResult]:
        """获取电网总负荷数据.

        Args:
            region: 区域标识符
            lookback_hours: 回溯小时数

        Returns:
            TotalLoadResult 列表
        """
        import asyncio

        zone = self._ZONE_MAP.get(region)
        if not zone:
            raise ValueError(f"Unsupported region for ElectricityMap: {region}")

        api_key = _get_em_api_key()
        if not api_key:
            raise ValueError(
                "ElectricityMap API key not configured. "
                "Set ELECTRICITYMAP_API_KEY env var or add to config/params.yaml"
            )

        url = f"{self._API_BASE}/total-load/latest?zone={zone}"
        headers = {"auth-token": api_key}

        try:
            resp = await asyncio.to_thread(
                _em_get, url, headers=headers, timeout=self._timeout
            )
            resp.raise_for_status()
        except Exception as e:
            logger.warning("ElectricityMap total-load request failed: %s", e)
            raise

        raw_text = resp.text
        data_hash = hashlib.sha256(raw_text.encode()).hexdigest()
        payload = resp.json()

        results = []
        data_list = payload.get("data", [])

        for entry in data_list:
            dt_str = entry.get("datetime", "")
            total_load = entry.get("powerConsumptionTotal") or entry.get("totalLoad")

            if total_load is None:
                continue

            result = TotalLoadResult(
                zone=zone,
                datetime=dt_str,
                total_load_mw=float(total_load),
                data_hash=data_hash,
                raw_response=raw_text[:2000],
            )
            results.append(result)

        logger.info(
            "ElectricityMap total-load: %d data points, latest=%.0f MW",
            len(results),
            results[0].total_load_mw if results else 0
        )

        return results

    def calculate_carbon_baseline(
        self,
        ci_history: pd.DataFrame,
        period: str = "30d",
    ) -> CarbonBaselineResult:
        """从历史碳强度数据计算基线.

        Args:
            ci_history: 历史碳强度 DataFrame (需包含 CEF_Gen_g_kWh 列)
            period: 周期标识 ("7d", "30d", etc.)

        Returns:
            CarbonBaselineResult 包含统计信息
        """
        if ci_history.empty or "CEF_Gen_g_kWh" not in ci_history.columns:
            return CarbonBaselineResult(
                zone="",
                period=period,
                mean_carbon_intensity=500.0,
                min_carbon_intensity=0,
                max_carbon_intensity=1000,
                std_carbon_intensity=100,
                data_points=0,
            )

        ci_values = ci_history["CEF_Gen_g_kWh"]

        return CarbonBaselineResult(
            zone="",
            period=period,
            mean_carbon_intensity=round(float(ci_values.mean()), 1),
            min_carbon_intensity=round(float(ci_values.min()), 1),
            max_carbon_intensity=round(float(ci_values.max()), 1),
            std_carbon_intensity=round(float(ci_values.std()), 1),
            data_points=len(ci_values),
        )

    def estimate_curtailment_from_mix(
        self,
        mix_results: list[ElectricityMixResult],
        region: str,
    ) -> dict:
        """从电力结构数据估算弃风弃光率.

        通过分析可再生能源在不同时段的出力变化，
        估算实际弃风弃光率（替代硬编码固定值）。

        Args:
            mix_results: 电力结构数据列表
            region: 区域标识符

        Returns:
            {'wind': curtailment_rate, 'solar': curtailment_rate}
        """
        # 默认使用 REGION_REGISTRY 中的值作为基准
        region_config = REGION_REGISTRY.get(region, {})
        default_curtailment = region_config.get("curtailment", {"wind": 0.04, "solar": 0.02})

        if not mix_results or len(mix_results) < 2:
            return default_curtailment

        # 分析可再生能源出力波动
        wind_values = [m.production_breakdown.get('wind', 0) or 0 for m in mix_results]
        solar_values = [m.production_breakdown.get('solar', 0) or 0 for m in mix_results]

        # 计算变异系数 (CV = std/mean)，高 CV 表示波动大，可能有弃风弃光
        def calc_cv(values):
            if not values or sum(values) == 0:
                return 0
            mean_val = np.mean(values)
            if mean_val == 0:
                return 0
            return float(np.std(values) / mean_val)

        wind_cv = calc_cv(wind_values)
        solar_cv = calc_cv(solar_values)

        # 根据波动率动态调整弃风弃光率
        # CV > 0.5 表示高波动，弃风弃光率上升
        wind_curtailment = min(0.10, default_curtailment['wind'] * (1 + wind_cv))
        solar_curtailment = min(0.10, default_curtailment['solar'] * (1 + solar_cv))

        return {
            'wind': round(wind_curtailment, 4),
            'solar': round(solar_curtailment, 4),
        }
