"""Time-of-use electricity tariff model for EV charging cost estimation.

Provides pure-function cost calculation based on regional TOU tariff tables
loaded from recsys/config/recsys.yaml.

Usage:
    from ev_charging.recsys.tariff import TariffModel

    model = TariffModel()
    cost = model.estimate_cost(kwh=30.0, hour=14, region="shanghai_public")
    print(f"Cost: ¥{cost:.2f}, Period: {model.get_period(hour=14, region='shanghai_public')}")
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import yaml

logger = logging.getLogger(__name__)

# Module-level config path
_CONFIG_DIR = Path(__file__).resolve().parent / "config"
_DEFAULT_CONFIG = _CONFIG_DIR / "recsys.yaml"


@dataclass(frozen=True)
class TariffPeriod:
    """Single TOU tariff period definition."""

    name: str  # "peak", "flat", "valley"
    hours: tuple[int, ...]  # 0-23 hour list
    price_cny_kwh: float  # 元/kWh


@dataclass(frozen=True)
class RegionTariff:
    """Complete TOU tariff for a region."""

    region: str
    peak: TariffPeriod
    flat: TariffPeriod
    valley: TariffPeriod


@dataclass(frozen=True)
class CostEstimate:
    """Result of a cost estimation."""

    cost_cny: float  # Total cost in CNY
    price_cny_kwh: float  # Unit price applied
    period: str  # "peak" / "flat" / "valley"
    region: str
    kwh: float


def _load_tariff_config(config_path: Optional[Path] = None) -> dict:
    """Load tariff configuration from YAML."""
    path = config_path or _DEFAULT_CONFIG
    if not path.exists():
        logger.warning("Config not found at %s, using defaults", path)
        return {}
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return data.get("tariff", {})


def _parse_region_tariff(region: str, raw: dict) -> RegionTariff:
    """Parse raw YAML dict into RegionTariff."""
    peak = TariffPeriod(
        name="peak",
        hours=tuple(raw.get("peak", {}).get("hours", [])),
        price_cny_kwh=float(raw.get("peak", {}).get("price", 1.05)),
    )
    flat = TariffPeriod(
        name="flat",
        hours=tuple(raw.get("flat", {}).get("hours", [])),
        price_cny_kwh=float(raw.get("flat", {}).get("price", 0.68)),
    )
    valley = TariffPeriod(
        name="valley",
        hours=tuple(raw.get("valley", {}).get("hours", [])),
        price_cny_kwh=float(raw.get("valley", {}).get("price", 0.34)),
    )
    return RegionTariff(region=region, peak=peak, flat=flat, valley=valley)


class TariffModel:
    """Time-of-use tariff model supporting multiple regions.

    Loads tariff tables from YAML config at init time. All methods are
    pure functions with no mutable state — safe for concurrent use.
    """

    def __init__(self, config_path: Optional[Path] = None):
        """Initialize tariff model from config.

        Args:
            config_path: Path to recsys.yaml. Defaults to recsys/config/recsys.yaml.
        """
        raw = _load_tariff_config(config_path)
        self._tariffs: dict[str, RegionTariff] = {}
        for region_name, region_data in raw.items():
            self._tariffs[region_name] = _parse_region_tariff(
                region_name, region_data
            )
        logger.info(
            "TariffModel loaded %d regions: %s",
            len(self._tariffs),
            list(self._tariffs.keys()),
        )

    def get_tariff(self, region: str) -> RegionTariff:
        """Get RegionTariff for a region. Falls back to 'default' if not found."""
        if region in self._tariffs:
            return self._tariffs[region]
        if "default" in self._tariffs:
            logger.warning("Region '%s' not found, using default", region)
            return self._tariffs["default"]
        raise ValueError(
            f"Region '{region}' not found and no 'default' tariff configured"
        )

    def get_period(self, hour: int, region: str) -> TariffPeriod:
        """Get the tariff period for a given hour and region.

        Args:
            hour: Hour of day (0-23)
            region: Region identifier (e.g., "shanghai_public")

        Returns:
            TariffPeriod for the given hour
        """
        tariff = self.get_tariff(region)
        if hour in tariff.peak.hours:
            return tariff.peak
        if hour in tariff.flat.hours:
            return tariff.flat
        if hour in tariff.valley.hours:
            return tariff.valley
        # Fallback: if hour not in any period, use flat
        logger.warning(
            "Hour %d not in any period for region '%s', using flat", hour, region
        )
        return tariff.flat

    def estimate_cost(
        self, kwh: float, hour: int, region: str = "shanghai_public"
    ) -> CostEstimate:
        """Estimate charging cost for a given energy amount, time, and region.

        Args:
            kwh: Energy consumed in kWh
            hour: Hour of day (0-23) when charging starts
            region: Region identifier (default: "shanghai_public")

        Returns:
            CostEstimate with total cost, unit price, period, and metadata
        """
        if kwh < 0:
            raise ValueError(f"kwh must be >= 0, got {kwh}")
        if not 0 <= hour <= 23:
            raise ValueError(f"hour must be 0-23, got {hour}")

        period = self.get_period(hour, region)
        cost = kwh * period.price_cny_kwh

        return CostEstimate(
            cost_cny=round(cost, 4),
            price_cny_kwh=period.price_cny_kwh,
            period=period.name,
            region=region,
            kwh=kwh,
        )

    def estimate_cost_spanning_periods(
        self,
        kwh: float,
        start_hour: int,
        duration_hours: float,
        region: str = "shanghai_public",
        charge_power_kw: float = 7.0,
    ) -> CostEstimate:
        """Estimate cost when charging spans multiple TOU periods.

        Splits the charging duration across hour boundaries and applies
        the correct tariff for each segment.

        Args:
            kwh: Total energy consumed in kWh
            start_hour: Starting hour (0-23, can be float for mid-hour start)
            duration_hours: Charging duration in hours
            region: Region identifier
            charge_power_kw: Charging power for time-split calculation

        Returns:
            CostEstimate with weighted-average price and total cost
        """
        if kwh < 0:
            raise ValueError(f"kwh must be >= 0, got {kwh}")
        if duration_hours <= 0:
            raise ValueError(f"duration_hours must be > 0, got {duration_hours}")

        # Calculate energy per hour based on power
        energy_per_hour = charge_power_kw  # kWh per hour at given power
        total_cost = 0.0
        remaining_kwh = kwh
        weighted_price_sum = 0.0

        current_hour = start_hour
        remaining_duration = duration_hours

        while remaining_kwh > 0.001 and remaining_duration > 0:
            int_hour = int(current_hour) % 24
            period = self.get_period(int_hour, region)

            # How much can we charge in this hour?
            hours_in_segment = min(
                1.0 - (current_hour % 1.0),  # remaining fraction of current hour
                remaining_duration,
                remaining_kwh / energy_per_hour if energy_per_hour > 0 else 0,
            )

            segment_kwh = hours_in_segment * energy_per_hour
            segment_kwh = min(segment_kwh, remaining_kwh)

            segment_cost = segment_kwh * period.price_cny_kwh
            total_cost += segment_cost
            weighted_price_sum += segment_cost

            remaining_kwh -= segment_kwh
            remaining_duration -= hours_in_segment
            current_hour += hours_in_segment

        avg_price = weighted_price_sum / kwh if kwh > 0 else 0.0
        primary_period = self.get_period(int(start_hour) % 24, region).name

        return CostEstimate(
            cost_cny=round(total_cost, 4),
            price_cny_kwh=round(avg_price, 4),
            period=primary_period,
            region=region,
            kwh=kwh,
        )

    @property
    def regions(self) -> list[str]:
        """List all configured regions."""
        return list(self._tariffs.keys())
