"""Data types and abstract base class for real-time carbon intensity sources."""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------

@dataclass
class RealTimeCarbonResult:
    """Result from a real-time carbon intensity data source."""
    source_name: str
    fetch_time: str  # ISO 8601
    data_hash: str  # SHA-256
    cef_5min: pd.DataFrame  # columns: Timestamp, CEF_Gen_g_kWh, CEF_Con_g_kWh, CEF_MEF_g_kWh, Green_Ratio
    raw_response: Optional[str] = None
    is_actual: bool = False  # True if measured, False if modeled
    resolution_minutes: int = 5
    region: str = ""


@dataclass
class ElectricityMixResult:
    """电力结构数据 from ElectricityMap."""
    zone: str
    datetime: str  # ISO 8601
    production_breakdown: dict  # {'coal': 387999, 'wind': 71334, ...} in MW
    total_production: float  # Total MW
    fossil_free_percentage: float  # Percentage of non-fossil sources
    data_hash: str = ""
    raw_response: Optional[str] = None


@dataclass
class TotalLoadResult:
    """总负荷数据 from ElectricityMap."""
    zone: str
    datetime: str
    total_load_mw: float  # Total grid load in MW
    data_hash: str = ""
    raw_response: Optional[str] = None


@dataclass
class CarbonBaselineResult:
    """历史碳强度基线数据 from ElectricityMap."""
    zone: str
    period: str  # "7d", "30d", etc.
    mean_carbon_intensity: float  # gCO2eq/kWh
    min_carbon_intensity: float
    max_carbon_intensity: float
    std_carbon_intensity: float
    data_points: int
    data_hash: str = ""


@dataclass
class CEFDataPackage:
    """统一数据包装器 - 包含 EM 全量数据."""
    source_name: str  # "ElectricityMap" | "FixedConfig" | "NASA"
    confidence: float  # 0.0-1.0
    carbon_intensity_df: pd.DataFrame  # 288点 CEF 曲线
    electricity_mix: Optional[list[ElectricityMixResult]] = None  # 历史电力结构
    total_load: Optional[list[TotalLoadResult]] = None  # 历史总负荷
    carbon_baseline: Optional[CarbonBaselineResult] = None  # 历史碳强度基线
    curtailment_rates: Optional[dict] = None  # 弃风弃光率 {'wind': 0.04, 'solar': 0.02}
    region: str = ""
    fetched_at: str = ""  # ISO 8601


# ---------------------------------------------------------------------------
# Abstract Base Class
# ---------------------------------------------------------------------------

class RealTimeCarbonSource(ABC):
    """Abstract interface for real-time (5-min) carbon intensity data sources."""

    @abstractmethod
    async def get_current_intensity(self, region: str) -> float:
        """Get current carbon intensity (g/kWh) for a region.

        Args:
            region: Region identifier (e.g., "cn-east-shanghai")

        Returns:
            Current CEF in g/kWh (generation side)
        """

    @abstractmethod
    async def get_historical_window(
        self,
        region: str,
        lookback_minutes: int = 1440,
    ) -> pd.DataFrame:
        """Get historical carbon intensity data.

        Args:
            region: Region identifier
            lookback_minutes: How far back to retrieve (default 24h)

        Returns:
            DataFrame with columns:
              - Timestamp (5-min resolution)
              - CEF_Gen_g_kWh, CEF_Con_g_kWh, CEF_MEF_g_kWh
              - Green_Ratio
        """

    @abstractmethod
    async def get_forecast(
        self,
        region: str,
        horizon_hours: int = 24,
    ) -> pd.DataFrame:
        """Get forecast carbon intensity.

        Args:
            region: Region identifier
            horizon_hours: Forecast horizon (default 24h)

        Returns:
            DataFrame with columns:
              - Timestamp
              - CEF_Gen_g_kWh (predicted)
              - Confidence_Low, Confidence_High
        """

    @abstractmethod
    def supported_regions(self) -> list[str]:
        """List of supported region identifiers."""

    @abstractmethod
    def resolution_minutes(self) -> int:
        """Native data resolution in minutes."""

    @abstractmethod
    def is_available(self) -> bool:
        """Check if this source is currently available."""
