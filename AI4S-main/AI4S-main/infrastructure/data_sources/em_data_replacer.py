"""ElectricityMap data replacement for hardcoded values.

This module provides utilities to replace hardcoded data with real-time
ElectricityMap data:
  - NBS monthly power statistics -> EM real-time generation totals
  - Hardcoded curtailment rates -> EM dynamic estimation
  - Hardcoded carbon baseline -> EM historical average
  - Hardcoded power mix -> EM real-time mix (already done in Phase 3)

v5.0 upgrade: Eliminates hardcoded constants that cause 22.8% overestimation
of carbon emissions.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import numpy as np
import pandas as pd

from infrastructure.data_sources import (
    CEFDataPackage,
    ElectricityMixResult,
    ElectricityMapRealTimeSource,
    REGION_REGISTRY,
)
from infrastructure.data_sources.degradation_chain import DegradationChainManager

logger = logging.getLogger(__name__)


@dataclass
class EMDataReplacement:
    """EM data replacement result."""
    # Power statistics (replaces NBS monthly stats)
    total_generation_mwh: float = 0.0
    coal_generation_mwh: float = 0.0
    wind_generation_mwh: float = 0.0
    solar_generation_mwh: float = 0.0
    hydro_generation_mwh: float = 0.0
    nuclear_generation_mwh: float = 0.0
    gas_generation_mwh: float = 0.0

    # Curtailment rates (replaces hardcoded 4%/2%)
    wind_curtailment_rate: float = 0.04
    solar_curtailment_rate: float = 0.02

    # Carbon baseline (replaces hardcoded 852.5 g/kWh)
    carbon_baseline_mean: float = 500.0
    carbon_baseline_min: float = 0.0
    carbon_baseline_max: float = 1000.0
    carbon_baseline_std: float = 100.0

    # Power mix percentages (replaces hardcoded 72%/16%/8%/4%)
    power_mix: dict = None

    # Metadata
    source: str = "FixedConfig"  # "ElectricityMap" | "FixedConfig"
    confidence: float = 0.0
    fetched_at: str = ""
    region: str = ""


class EMDataReplacer:
    """Manages replacement of hardcoded data with ElectricityMap data.
    
    Usage:
        replacer = EMDataReplacer()
        data = await replacer.fetch_replacement_data(region, target_date)
        
        # Use real EM data if available
        if data.source == "ElectricityMap":
            power_data = {
                'Total_GWh': data.total_generation_mwh / 1000,
                'Coal_GWh': data.coal_generation_mwh / 1000,
                'Wind_GWh': data.wind_generation_mwh / 1000,
                'Solar_GWh': data.solar_generation_mwh / 1000,
            }
            curtailment_wind = data.wind_curtailment_rate
            curtailment_solar = data.solar_curtailment_rate
            carbon_baseline = data.carbon_baseline_mean
    """
    
    def __init__(self):
        self._degradation_manager = DegradationChainManager()
        self._last_data: Optional[EMDataReplacement] = None
    
    async def fetch_replacement_data(
        self,
        region: str,
        target_date: str,
        lookback_hours: int = 24,
    ) -> EMDataReplacement:
        """Fetch replacement data for all hardcoded values.
        
        Args:
            region: Region identifier (e.g., "cn-east-shanghai")
            target_date: Target date ("YYYY-MM-DD")
            lookback_hours: Hours of historical data to fetch
            
        Returns:
            EMDataReplacement with best available data
        """
        # Try to get EM data through degradation chain
        try:
            package = await self._degradation_manager.fetch_cef_package(
                region, target_date, lookback_hours
            )
            
            if package.source_name == "ElectricityMap" and package.electricity_mix:
                return self._build_from_em(package, region)
        except Exception as e:
            logger.warning("Failed to fetch EM data: %s", e)
        
        # Fallback to fixed config
        return self._build_from_fixed_config(region)
    
    def _build_from_em(
        self,
        package: CEFDataPackage,
        region: str,
    ) -> EMDataReplacement:
        """Build replacement data from ElectricityMap data."""
        mix_result = package.electricity_mix[0] if package.electricity_mix else None
        
        if not mix_result:
            return self._build_from_fixed_config(region)
        
        breakdown = mix_result.production_breakdown
        total_mw = mix_result.total_production
        
        # Calculate energy from power (assuming 1-hour snapshot)
        # For more accurate monthly totals, would need time-series integration
        result = EMDataReplacement(
            total_generation_mwh=total_mw,
            coal_generation_mwh=breakdown.get('coal', 0) or 0,
            wind_generation_mwh=breakdown.get('wind', 0) or 0,
            solar_generation_mwh=breakdown.get('solar', 0) or 0,
            hydro_generation_mwh=breakdown.get('hydro', 0) or 0,
            nuclear_generation_mwh=breakdown.get('nuclear', 0) or 0,
            gas_generation_mwh=breakdown.get('gas', 0) or 0,
        )
        
        # Use EM-estimated curtailment rates
        if package.curtailment_rates:
            result.wind_curtailment_rate = package.curtailment_rates.get('wind', 0.04)
            result.solar_curtailment_rate = package.curtailment_rates.get('solar', 0.02)
        
        # Use EM historical carbon baseline
        if package.carbon_baseline:
            result.carbon_baseline_mean = package.carbon_baseline.mean_carbon_intensity
            result.carbon_baseline_min = package.carbon_baseline.min_carbon_intensity
            result.carbon_baseline_max = package.carbon_baseline.max_carbon_intensity
            result.carbon_baseline_std = package.carbon_baseline.std_carbon_intensity
        
        # Calculate power mix percentages
        if total_mw > 0:
            result.power_mix = {
                'coal': breakdown.get('coal', 0) / total_mw,
                'gas': breakdown.get('gas', 0) / total_mw,
                'nuclear': breakdown.get('nuclear', 0) / total_mw,
                'hydro': breakdown.get('hydro', 0) / total_mw,
                'wind': breakdown.get('wind', 0) / total_mw,
                'solar': breakdown.get('solar', 0) / total_mw,
            }
        
        result.source = "ElectricityMap"
        result.confidence = package.confidence
        result.fetched_at = package.fetched_at
        result.region = region
        
        logger.info(
            "EMDataReplacer: Using EM data - total=%.0f MW, coal=%.0f MW, "
            "wind=%.0f MW, solar=%.0f MW, curtailment_w=%.4f, curtailment_s=%.4f, "
            "baseline=%.1f g/kWh",
            result.total_generation_mwh,
            result.coal_generation_mwh,
            result.wind_generation_mwh,
            result.solar_generation_mwh,
            result.wind_curtailment_rate,
            result.solar_curtailment_rate,
            result.carbon_baseline_mean,
        )
        
        self._last_data = result
        return result
    
    def _build_from_fixed_config(self, region: str) -> EMDataReplacement:
        """Build replacement data from fixed configuration (fallback)."""
        region_config = REGION_REGISTRY.get(region, {})
        residual_mix = region_config.get("residual_mix", {
            "coal": 0.72, "gas": 0.16, "nuclear": 0.08, "hydro": 0.04
        })
        curtailment = region_config.get("curtailment", {"wind": 0.04, "solar": 0.02})
        coal_ref = region_config.get("coal_reference_cef", 877.8)
        
        result = EMDataReplacement(
            wind_curtailment_rate=curtailment.get('wind', 0.04),
            solar_curtailment_rate=curtailment.get('solar', 0.02),
            carbon_baseline_mean=coal_ref * 0.75,  # Approximation
            carbon_baseline_min=coal_ref * 0.5,
            carbon_baseline_max=coal_ref,
            carbon_baseline_std=coal_ref * 0.1,
            power_mix=residual_mix,
            source="FixedConfig",
            confidence=0.40,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            region=region,
        )
        
        logger.info(
            "EMDataReplacer: Using FixedConfig - curtailment_w=%.4f, "
            "curtailment_s=%.4f, baseline=%.1f g/kWh",
            result.wind_curtailment_rate,
            result.solar_curtailment_rate,
            result.carbon_baseline_mean,
        )
        
        self._last_data = result
        return result
    
    def get_power_data_for_lca(
        self,
        em_data: EMDataReplacement,
        month: int,
        year: int,
    ) -> dict:
        """Convert EM data to power_data dict for LCA calculations.
        
        This replaces the hardcoded NBS monthly statistics.
        
        Args:
            em_data: EM replacement data
            month: Month number
            year: Year number
            
        Returns:
            power_data dict with Total_GWh, Coal_GWh, Wind_GWh, Solar_GWh
        """
        import calendar
        
        num_days = calendar.monthrange(year, month)[1]
        hours_in_month = num_days * 24
        
        if em_data.source == "ElectricityMap" and em_data.total_generation_mwh > 0:
            # Scale snapshot to monthly estimate
            # This is an approximation - real implementation would integrate time series
            scale_factor = hours_in_month / 24  # Assume snapshot represents daily average
            
            total_gwh = em_data.total_generation_mwh * scale_factor / 1000
            coal_gwh = em_data.coal_generation_mwh * scale_factor / 1000
            wind_gwh = em_data.wind_generation_mwh * scale_factor / 1000
            solar_gwh = em_data.solar_generation_mwh * scale_factor / 1000
            
            logger.info(
                "EMDataReplacer: Scaled to monthly - Total=%.1f GWh, Coal=%.1f GWh, "
                "Wind=%.1f GWh, Solar=%.1f GWh",
                total_gwh, coal_gwh, wind_gwh, solar_gwh
            )
            
            return {
                'Total_GWh': round(total_gwh, 1),
                'Coal_GWh': round(coal_gwh, 1),
                'Wind_GWh': round(wind_gwh, 1),
                'Solar_GWh': round(solar_gwh, 1),
            }
        
        # Fallback: return empty, caller will use NBS or other source
        return {
            'Total_GWh': 0,
            'Coal_GWh': 0,
            'Wind_GWh': 0,
            'Solar_GWh': 0,
        }
    
    def get_curtailment_rates(self, em_data: EMDataReplacement) -> tuple[float, float]:
        """Get curtailment rates for wind and solar.
        
        This replaces hardcoded curtailment rates (4%/2%).
        
        Args:
            em_data: EM replacement data
            
        Returns:
            (wind_curtailment_rate, solar_curtailment_rate)
        """
        return (
            em_data.wind_curtailment_rate,
            em_data.solar_curtailment_rate,
        )
    
    def get_carbon_baseline(self, em_data: EMDataReplacement) -> float:
        """Get carbon intensity baseline for credit grading.
        
        This replaces hardcoded 852.5 g/kWh baseline.
        
        Args:
            em_data: EM replacement data
            
        Returns:
            Carbon baseline in gCO2eq/kWh
        """
        return em_data.carbon_baseline_mean
    
    def get_last_data(self) -> Optional[EMDataReplacement]:
        """Get last fetched replacement data."""
        return self._last_data
