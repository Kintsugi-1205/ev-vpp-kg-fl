"""Real-time carbon intensity data sources with multi-region support.

Provides an abstract base class and concrete implementations for 5-minute
resolution carbon intensity data:
  - RealTimeCarbonSource: Abstract interface for real-time data
  - ElectricityMapRealTimeSource: Hourly data interpolated to 5-min
  - MOERRealTimeSource: Native 5-min MOER data (CAISO only)
  - InterpolatedSource: Generic PCHIP interpolator for hourly→5-min
  - REGION_REGISTRY: Multi-region configuration

v5.0 upgrade: Replaces v4's hourly-only architecture with 5-minute resolution
for real-time VPP-EV LCA calculations.
"""

# Re-export all public symbols for backward compatibility
from infrastructure.data_sources.cache import CarbonDataCache, _global_cache
from infrastructure.data_sources.em_source import ElectricityMapRealTimeSource, _get_em_api_key
from infrastructure.data_sources.interpolated import InterpolatedSource, _interpolate_to_5min
from infrastructure.data_sources.moer_source import MOERRealTimeSource, SustainGymMOERSource
from infrastructure.data_sources.registry import REGION_REGISTRY, create_realtime_source
from infrastructure.data_sources.types import (
    CarbonBaselineResult,
    CEFDataPackage,
    ElectricityMixResult,
    RealTimeCarbonResult,
    RealTimeCarbonSource,
    TotalLoadResult,
)

__all__ = [
    # Data classes
    "RealTimeCarbonResult",
    "ElectricityMixResult",
    "TotalLoadResult",
    "CarbonBaselineResult",
    "CEFDataPackage",
    # Abstract base class
    "RealTimeCarbonSource",
    # Cache
    "CarbonDataCache",
    "_global_cache",
    # Concrete sources
    "ElectricityMapRealTimeSource",
    "MOERRealTimeSource",
    "InterpolatedSource",
    "SustainGymMOERSource",
    # Registry and factory
    "REGION_REGISTRY",
    "create_realtime_source",
    # Utilities
    "_get_em_api_key",
    "_interpolate_to_5min",
]
