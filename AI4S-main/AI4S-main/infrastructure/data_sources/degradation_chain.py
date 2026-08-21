"""Degradation chain manager for ElectricityMap data integration.

Manages the three-tier fallback chain:
  Tier 1: ElectricityMap full data (CI + mix + forecast) → confidence=0.95
  Tier 2: ElectricityMap CI + Fixed Config mix → confidence=0.60
  Tier 3: NASA weather model → confidence=0.40

For UK regions, uses UK Grid Carbon API as primary source:
  Tier 1: UK Grid Carbon API (regional CI + fuel mix) → confidence=0.90
  Tier 2: ElectricityMap (GB national) → confidence=0.80
  Tier 3: Fixed Config → confidence=0.40

v5.0 upgrade: Replaces ad-hoc fallback logic with structured degradation chain
that tracks data source provenance and confidence levels.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

import pandas as pd

from infrastructure.data_sources import (
    CEFDataPackage,
    ElectricityMixResult,
    ElectricityMapRealTimeSource,
    InterpolatedSource,
    REGION_REGISTRY,
    create_realtime_source,
    TotalLoadResult,
    CarbonBaselineResult,
)

logger = logging.getLogger(__name__)


# UK regions that should use UK Grid Carbon API as primary source
_UK_REGIONS = {"uk-national", "uk-scotland"}


@dataclass
class DegradationReport:
    """报告降级链执行情况."""
    tier_used: int  # 1, 2, or 3
    source_name: str  # "ElectricityMap", "FixedConfig", "NASA"
    confidence: float  # 0.0-1.0
    reason: str  # Why this tier was selected
    fallback_chain: list[str]  # List of tiers attempted
    data_available: dict  # What data was available
    timestamp: str = ""


class DegradationChainManager:
    """管理 EM → 固定配置 → NASA 降级链.
    
    优先使用 ElectricityMap 的全量数据，失败时逐步降级。
    
    Usage:
        manager = DegradationChainManager()
        package = await manager.fetch_cef_package(region, target_date)
        print(f"Used tier: {manager.last_report.tier_used}")
    """
    
    def __init__(self):
        self.last_report: Optional[DegradationReport] = None
        self._em_source = ElectricityMapRealTimeSource()
    
    async def fetch_cef_package(
        self,
        region: str,
        target_date: str,
        lookback_hours: int = 24,
    ) -> CEFDataPackage:
        """获取 CEF 数据包，自动降级.
        
        Args:
            region: 区域标识符 (e.g., "cn-east-shanghai", "uk-scotland")
            target_date: 目标日期 ("YYYY-MM-DD")
            lookback_hours: 回溯小时数
            
        Returns:
            CEFDataPackage with best available data
        """
        # Check if this is a UK region - use different fallback chain
        if region in _UK_REGIONS:
            return await self._fetch_uk_cef_package(region, target_date, lookback_hours)
        
        # Original non-UK fallback chain
        fallback_chain = []
        
        # Tier 1: ElectricityMap full data
        fallback_chain.append("Tier1_ElectricityMap_Full")
        try:
            package = await self._try_electricitymap_full(region, lookback_hours)
            if package and not package.carbon_intensity_df.empty:
                self.last_report = DegradationReport(
                    tier_used=1,
                    source_name="ElectricityMap",
                    confidence=package.confidence,
                    reason="Full EM data available (CI + mix)",
                    fallback_chain=fallback_chain,
                    data_available={
                        "carbon_intensity": True,
                        "electricity_mix": package.electricity_mix is not None,
                        "forecast": False,
                    },
                    timestamp=datetime.now(timezone.utc).isoformat(),
                )
                logger.info(
                    "Degradation chain: Using Tier 1 (ElectricityMap full), confidence=%.2f",
                    package.confidence
                )
                return package
        except Exception as e:
            logger.warning("Tier 1 (EM full) failed: %s", e)
        
        # Tier 2: EM CI only + Fixed Config mix
        fallback_chain.append("Tier2_EM_CI_Only")
        try:
            package = await self._try_electricitymap_ci_only(region, lookback_hours)
            if package and not package.carbon_intensity_df.empty:
                self.last_report = DegradationReport(
                    tier_used=2,
                    source_name="ElectricityMap_CI",
                    confidence=package.confidence,
                    reason="EM carbon intensity available, using fixed config for mix",
                    fallback_chain=fallback_chain,
                    data_available={
                        "carbon_intensity": True,
                        "electricity_mix": False,
                        "forecast": False,
                    },
                    timestamp=datetime.now(timezone.utc).isoformat(),
                )
                logger.info(
                    "Degradation chain: Using Tier 2 (EM CI only), confidence=%.2f",
                    package.confidence
                )
                return package
        except Exception as e:
            logger.warning("Tier 2 (EM CI only) failed: %s", e)
        
        # Tier 3: NASA weather model (handled by caller)
        fallback_chain.append("Tier3_NASA_Model")
        self.last_report = DegradationReport(
            tier_used=3,
            source_name="NASA",
            confidence=0.40,
            reason="All EM tiers failed, falling back to NASA model",
            fallback_chain=fallback_chain,
            data_available={
                "carbon_intensity": False,
                "electricity_mix": False,
                "forecast": False,
            },
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        logger.info("Degradation chain: Using Tier 3 (NASA model)")
        
        # Return empty package - caller will use NASA model
        return CEFDataPackage(
            source_name="NASA",
            confidence=0.40,
            carbon_intensity_df=pd.DataFrame(),
            electricity_mix=None,
            region=region,
            fetched_at=datetime.now(timezone.utc).isoformat(),
        )
    
    async def _fetch_uk_cef_package(
        self,
        region: str,
        target_date: str,
        lookback_hours: int,
    ) -> CEFDataPackage:
        """UK-specific fallback chain: UK Grid → EM → Fixed Config."""
        fallback_chain = []
        
        # Tier 1: UK Grid Carbon API
        fallback_chain.append("Tier1_UK_Grid_Carbon")
        try:
            package = await self._try_uk_grid_carbon(region, lookback_hours)
            if package and not package.carbon_intensity_df.empty:
                self.last_report = DegradationReport(
                    tier_used=1,
                    source_name="UKGridCarbon",
                    confidence=package.confidence,
                    reason="UK Grid Carbon API available (regional CI)",
                    fallback_chain=fallback_chain,
                    data_available={
                        "carbon_intensity": True,
                        "electricity_mix": False,
                        "forecast": False,
                    },
                    timestamp=datetime.now(timezone.utc).isoformat(),
                )
                logger.info(
                    "Degradation chain (UK): Using Tier 1 (UK Grid Carbon), confidence=%.2f",
                    package.confidence
                )
                return package
        except Exception as e:
            logger.warning("UK Tier 1 (UK Grid Carbon) failed: %s", e)
        
        # Tier 2: ElectricityMap (GB national)
        fallback_chain.append("Tier2_ElectricityMap_GB")
        try:
            package = await self._try_electricitymap_full(region, lookback_hours)
            if package and not package.carbon_intensity_df.empty:
                self.last_report = DegradationReport(
                    tier_used=2,
                    source_name="ElectricityMap",
                    confidence=package.confidence,
                    reason="UK Grid failed, using EM (GB national)",
                    fallback_chain=fallback_chain,
                    data_available={
                        "carbon_intensity": True,
                        "electricity_mix": package.electricity_mix is not None,
                        "forecast": False,
                    },
                    timestamp=datetime.now(timezone.utc).isoformat(),
                )
                logger.info(
                    "Degradation chain (UK): Using Tier 2 (ElectricityMap), confidence=%.2f",
                    package.confidence
                )
                return package
        except Exception as e:
            logger.warning("UK Tier 2 (EM GB) failed: %s", e)
        
        # Tier 3: Fixed Config
        fallback_chain.append("Tier3_Fixed_Config")
        package = self._build_uk_fixed_config(region)
        self.last_report = DegradationReport(
            tier_used=3,
            source_name="FixedConfig",
            confidence=0.40,
            reason="All UK tiers failed, using fixed config",
            fallback_chain=fallback_chain,
            data_available={
                "carbon_intensity": False,
                "electricity_mix": False,
                "forecast": False,
            },
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        logger.info("Degradation chain (UK): Using Tier 3 (Fixed Config)")
        
        return package
    
    async def _try_uk_grid_carbon(
        self,
        region: str,
        lookback_hours: int,
    ) -> Optional[CEFDataPackage]:
        """Tier 1 for UK: Fetch from UK Grid Carbon API."""
        from data_sources.uk_grid_carbon import UKGridCarbonSource
        
        uk_source = UKGridCarbonSource()
        if not uk_source.is_available():
            raise ValueError("UK Grid Carbon API not accessible")
        
        df_ci = await uk_source.get_historical_window(
            region, lookback_minutes=lookback_hours * 60
        )
        
        if df_ci.empty:
            raise ValueError("No carbon intensity data from UK Grid API")
        
        carbon_baseline = self._calc_baseline_from_df(df_ci, f"{lookback_hours}h")
        
        return CEFDataPackage(
            source_name="UKGridCarbon",
            confidence=0.90,
            carbon_intensity_df=df_ci,
            electricity_mix=None,
            total_load=None,
            carbon_baseline=carbon_baseline,
            curtailment_rates=None,
            region=region,
            fetched_at=datetime.now(timezone.utc).isoformat(),
        )
    
    def _build_uk_fixed_config(self, region: str) -> CEFDataPackage:
        """Build fixed config CEF package for UK regions."""
        region_config = REGION_REGISTRY.get(region, {})
        coal_ref = region_config.get("coal_reference_cef", 852.5)
        
        # Typical UK carbon intensity pattern (24h, hourly)
        typical_ci = [
            120, 110, 100, 95, 90, 85, 80, 75, 80, 90, 100, 95,
            105, 110, 115, 125, 140, 150, 160, 155, 145, 135, 130, 125,
        ]
        
        now = datetime.now(timezone.utc)
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        
        records = []
        for hour, ci in enumerate(typical_ci):
            ts = start_of_day + timedelta(hours=hour)
            cef_con = ci * 0.88
            cef_mef = ci * 1.15
            green_ratio = max(0.0, min(1.0, 1.0 - ci / coal_ref))
            
            records.append({
                "Timestamp": ts,
                "CEF_Gen_g_kWh": ci,
                "CEF_Con_g_kWh": cef_con,
                "CEF_MEF_g_kWh": cef_mef,
                "Green_Ratio": green_ratio,
            })
        
        df_fixed = pd.DataFrame(records)
        
        return CEFDataPackage(
            source_name="FixedConfig",
            confidence=0.40,
            carbon_intensity_df=df_fixed,
            electricity_mix=None,
            region=region,
            fetched_at=datetime.now(timezone.utc).isoformat(),
        )
    
    def _calc_baseline_from_df(
        self,
        df: pd.DataFrame,
        period: str,
    ) -> CarbonBaselineResult:
        """Calculate carbon baseline from a DataFrame."""
        if df.empty or "CEF_Gen_g_kWh" not in df.columns:
            return CarbonBaselineResult(
                zone="",
                period=period,
                mean_carbon_intensity=500.0,
                min_carbon_intensity=0,
                max_carbon_intensity=1000,
                std_carbon_intensity=100,
                data_points=0,
            )
        
        ci_values = df["CEF_Gen_g_kWh"]
        
        return CarbonBaselineResult(
            zone="",
            period=period,
            mean_carbon_intensity=round(float(ci_values.mean()), 1),
            min_carbon_intensity=round(float(ci_values.min()), 1),
            max_carbon_intensity=round(float(ci_values.max()), 1),
            std_carbon_intensity=round(float(ci_values.std()), 1),
            data_points=len(ci_values),
        )
    
    async def _try_electricitymap_full(
        self,
        region: str,
        lookback_hours: int,
    ) -> Optional[CEFDataPackage]:
        """Tier 1: 获取 EM 全量数据 (CI + mix + curtailment + baseline)."""
        if not self._em_source.is_available():
            raise ValueError("ElectricityMap API key not configured")
        
        ci_task = asyncio.create_task(
            self._em_source.get_historical_window(region, lookback_minutes=lookback_hours * 60)
        )
        mix_task = asyncio.create_task(
            self._em_source.get_electricity_mix(region, lookback_hours)
        )
        
        df_ci = await ci_task
        mix_results = await mix_task
        
        if df_ci.empty:
            raise ValueError("No carbon intensity data from ElectricityMap")
        
        carbon_baseline = self._em_source.calculate_carbon_baseline(
            df_ci, period=f"{lookback_hours}h"
        )
        
        curtailment_rates = self._em_source.estimate_curtailment_from_mix(
            mix_results, region
        )
        
        has_mix = mix_results is not None and len(mix_results) > 0
        confidence = 0.95 if has_mix else 0.80
        
        return CEFDataPackage(
            source_name="ElectricityMap",
            confidence=confidence,
            carbon_intensity_df=df_ci,
            electricity_mix=mix_results if has_mix else None,
            total_load=None,
            carbon_baseline=carbon_baseline,
            curtailment_rates=curtailment_rates,
            region=region,
            fetched_at=datetime.now(timezone.utc).isoformat(),
        )
    
    async def _try_electricitymap_ci_only(
        self,
        region: str,
        lookback_hours: int,
    ) -> Optional[CEFDataPackage]:
        """Tier 2: 仅获取 EM 碳强度，使用固定配置."""
        if not self._em_source.is_available():
            raise ValueError("ElectricityMap API key not configured")
        
        df_ci = await self._em_source.get_historical_window(
            region, lookback_minutes=lookback_hours * 60
        )
        
        if df_ci.empty:
            raise ValueError("No carbon intensity data from ElectricityMap")
        
        return CEFDataPackage(
            source_name="ElectricityMap_CI",
            confidence=0.60,
            carbon_intensity_df=df_ci,
            electricity_mix=None,
            region=region,
            fetched_at=datetime.now(timezone.utc).isoformat(),
        )
    
    def get_fixed_config_mix(self, region: str) -> dict[str, float]:
        """获取固定配置的电力结构比例."""
        region_config = REGION_REGISTRY.get(region, {})
        return region_config.get("residual_mix", {
            "coal": 0.72,
            "gas": 0.16,
            "nuclear": 0.08,
            "hydro": 0.04,
        })
    
    def get_report(self) -> Optional[DegradationReport]:
        """获取上次执行的降级报告."""
        return self.last_report
