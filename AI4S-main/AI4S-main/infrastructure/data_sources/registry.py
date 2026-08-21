"""Region registry and factory function for real-time carbon data sources."""

import logging

from infrastructure.data_sources.types import RealTimeCarbonSource

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Region Registry
# ---------------------------------------------------------------------------

REGION_REGISTRY = {
    "cn-east-shanghai": {
        "timezone": "Asia/Shanghai",
        "utc_offset": "+08:00",
        "primary_source": "electricitymap",
        "fallback_source": "mee_annual",
        "consumption_mix": {
            "coal": 0.72,
            "gas": 0.16,
            "nuclear": 0.08,
            "hydro": 0.04,
        },
        "residual_mix": {
            "coal": 0.72,
            "gas": 0.16,
            "nuclear": 0.08,
            "hydro": 0.04,
        },
        "curtailment": {"wind": 0.04, "solar": 0.02},
        "load_shape": "east_china",
        "coal_reference_cef": 877.8,  # g/kWh (798 direct + 10% upstream)
    },
    "uk-national": {
        "timezone": "Europe/London",
        "utc_offset": "+00:00",
        "primary_source": "electricitymap",
        "fallback_source": "uk_grid_carbon",
        "consumption_mix": {
            "gas": 0.38,
            "wind": 0.35,
            "nuclear": 0.15,
            "biomass": 0.05,
            "imports": 0.04,
            "hydro": 0.02,
            "solar": 0.01,
        },
        "residual_mix": {
            "gas": 0.50,
            "nuclear": 0.20,
            "biomass": 0.10,
            "imports": 0.10,
            "hydro": 0.05,
            "other": 0.05,
        },
        "curtailment": {"wind": 0.02, "solar": 0.01},
        "load_shape": "uk",
        "coal_reference_cef": 852.5,  # g/kWh (UK coal phase-out, use fossil reference)
        "uk_grid_carbon_api": "https://api.carbonintensity.org.uk",
        "uk_region_id": 2,  # Scotland
    },
    "uk-scotland": {
        "timezone": "Europe/London",
        "utc_offset": "+00:00",
        "primary_source": "uk_grid_carbon",
        "fallback_source": "electricitymap",
        "consumption_mix": {
            "wind": 0.60,
            "gas": 0.20,
            "nuclear": 0.10,
            "biomass": 0.05,
            "hydro": 0.03,
            "imports": 0.02,
        },
        "residual_mix": {
            "wind": 0.70,
            "gas": 0.15,
            "nuclear": 0.08,
            "hydro": 0.04,
            "biomass": 0.03,
        },
        "curtailment": {"wind": 0.03, "solar": 0.01},
        "load_shape": "uk",
        "coal_reference_cef": 852.5,
        "uk_grid_carbon_api": "https://api.carbonintensity.org.uk",
        "uk_region_id": 2,  # Scotland
    },
    "us-ca-caiso": {
        "timezone": "America/Los_Angeles",
        "utc_offset": "-07:00",
        "primary_source": "electricitymap",
        "fallback_source": "electricitymap",
        "consumption_mix": {
            "gas": 0.45,
            "solar": 0.20,
            "wind": 0.15,
            "nuclear": 0.09,
            "hydro": 0.08,
            "other": 0.03,
        },
        "residual_mix": {
            "gas": 0.50,
            "nuclear": 0.10,
            "hydro": 0.10,
            "other": 0.30,
        },
        "curtailment": {"wind": 0.03, "solar": 0.05},
        "load_shape": "caiso",
        "coal_reference_cef": 850.0,  # g/kWh (US average)
    },
    "us-ca-caiso-pge": {
        "timezone": "America/Los_Angeles",
        "utc_offset": "-07:00",
        "primary_source": "sustaingym",
        "fallback_source": "electricitymap",
        "sustaingym_zone": "SGIP_CAISO_PGE",
        "load_shape": "caiso",
        "coal_reference_cef": 850.0,
    },
    "us-ca-caiso-sce": {
        "timezone": "America/Los_Angeles",
        "utc_offset": "-07:00",
        "primary_source": "sustaingym",
        "fallback_source": "electricitymap",
        "sustaingym_zone": "SGIP_CAISO_SCE",
        "load_shape": "caiso",
        "coal_reference_cef": 850.0,
    },
}


# ---------------------------------------------------------------------------
# Factory Function
# ---------------------------------------------------------------------------

def create_realtime_source(
    source_type: str = "auto",
    region: str = "cn-east-shanghai",
    **kwargs,
) -> RealTimeCarbonSource:
    """Factory function to create appropriate real-time data source.

    Args:
        source_type: "auto", "electricitymap", "moer", "sustaingym", "interpolated"
        region: Region identifier
        **kwargs: Additional arguments passed to source constructor

    Returns:
        RealTimeCarbonSource instance
    """
    # Lazy imports to avoid circular dependencies
    from infrastructure.data_sources.em_source import ElectricityMapRealTimeSource
    from infrastructure.data_sources.interpolated import InterpolatedSource
    from infrastructure.data_sources.moer_source import MOERRealTimeSource, SustainGymMOERSource

    if source_type == "auto":
        # Choose best available source for region
        region_config = REGION_REGISTRY.get(region, {})
        primary = region_config.get("primary_source", "electricitymap")

        if primary == "sustaingym":
            source = SustainGymMOERSource(**kwargs)
            if source.is_available():
                return source

        if primary == "moer" and region == "us-ca-caiso":
            source = MOERRealTimeSource(**kwargs)
            if source.is_available():
                return source

        source = ElectricityMapRealTimeSource(**kwargs)
        if source.is_available():
            return source

        # Fallback to interpolated
        return InterpolatedSource()

    elif source_type == "electricitymap":
        return ElectricityMapRealTimeSource(**kwargs)

    elif source_type == "moer":
        return MOERRealTimeSource(**kwargs)

    elif source_type == "sustaingym":
        return SustainGymMOERSource(**kwargs)

    elif source_type == "interpolated":
        return InterpolatedSource()

    else:
        raise ValueError(f"Unknown source type: {source_type}")
