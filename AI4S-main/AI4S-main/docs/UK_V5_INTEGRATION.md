# UK Region Support in V5 Architecture

## Overview

This document describes the integration of UK carbon data sources into the V5 LCA architecture, enabling decoupled, plugin-based carbon accounting for UK regions.

## Architecture Changes

### 1. New Data Source: `data_sources/uk_grid_carbon.py`

Created `UKGridCarbonSource` class implementing the `RealTimeCarbonSource` interface:

- **API**: UK National Grid Carbon Intensity API (https://api.carbonintensity.org.uk)
- **Resolution**: 30-min native, interpolated to 5-min using PCHIP
- **Regions**: `uk-national`, `uk-scotland` (region_id=2)
- **Authentication**: Public API (no API key required)
- **Features**:
  - Historical data (24h lookback)
  - Real-time current intensity
  - 48-hour forecast

### 2. Extended Degradation Chain: `data_sources/degradation_chain.py`

Added UK-specific 3-tier fallback chain:

```
UK Regions:
  Tier 1: UK Grid Carbon API (regional CI) → confidence=0.90
  Tier 2: ElectricityMap (GB national) → confidence=0.80
  Tier 3: Fixed Config (typical UK pattern) → confidence=0.40

Non-UK Regions (unchanged):
  Tier 1: ElectricityMap full data → confidence=0.95
  Tier 2: ElectricityMap CI only → confidence=0.60
  Tier 3: NASA weather model → confidence=0.40
```

### 3. Updated V5 Core API: `api/v5_core.py`

Modified `_generate_cef_curve()` to use `DegradationChainManager` for all regions:

- Primary path: Uses `DegradationChainManager.fetch_cef_package()` for automatic tier selection
- Fallback path: Legacy direct source creation (for compatibility)
- Added UK regions to EM zone map: `uk-national` → "GB", `uk-scotland" → "GB"

### 4. Region Registry: `data_sources/realtime_source.py`

Already configured (from previous work):

```python
REGION_REGISTRY = {
    "uk-national": {
        "timezone": "Europe/London",
        "primary_source": "electricitymap",
        "consumption_mix": {"gas": 0.38, "wind": 0.35, ...},
        "coal_reference_cef": 852.5,
        "uk_grid_carbon_api": "https://api.carbonintensity.org.uk",
        "uk_region_id": 2,
    },
    "uk-scotland": {
        "timezone": "Europe/London",
        "primary_source": "uk_grid_carbon",
        "consumption_mix": {"wind": 0.60, "gas": 0.20, ...},
        "coal_reference_cef": 852.5,
    },
}
```

## Usage

### V5 Core API

```python
from api.v5_core import run_lca_accounting_v5

# UK Scotland region
result = run_lca_accounting_v5(
    accounting_date="2022-12-15",
    power_data={
        'Total_GWh': 25.0,
        'Coal_GWh': 1.0,
        'Wind_GWh': 12.0,
        'Solar_GWh': 2.0,
    },
    region="uk-scotland",
    mode="batch",
    use_em_data=True,
)

# UK National region
result = run_lca_accounting_v5(
    accounting_date="2022-12-15",
    power_data={...},
    region="uk-national",
    mode="batch",
)
```

### CLI Script

```bash
# Demo mode
python lca_uk_v5.py --demo

# Specific date
python lca_uk_v5.py --date 2022-12-15 --region uk-scotland

# Interactive mode
python lca_uk_v5.py
```

### Testing

```bash
# Run UK V5 integration tests
python test_v5_uk.py

# Full demo test
python test_v5_uk.py --demo
```

## Results

### Test Results (2026-04-30)

```
UK Grid Carbon Source:
  - Available: True
  - Fetched 79 data points (24h)
  - CEF Gen: 1.0 - 5.0 g/kWh (Scotland)
  - Mean CI: 1.9 g/kWh

V5 API Results (uk-scotland):
  - Total episodes: 315
  - Total energy: 9502.41 kWh
  - Total carbon: 926.02 kg CO2
  - Avg Intensity: 96.9 - 109.0 g/kWh (by scenario)
```

### Carbon Intensity Comparison

| Region | Mean CI (g/kWh) | Data Source |
|--------|----------------|-------------|
| UK Scotland | 1.9 | UK Grid Carbon API |
| UK National | 68.1 | ElectricityMap (GB) |
| China East | ~700 | ElectricityMap (CN) |
| US CAISO | ~400 | ElectricityMap (US) |

Note: Scotland has very low carbon intensity due to high wind power (~60% of generation).

## Key Design Decisions

### 1. Decoupled Data Sources

UK Grid Carbon API is implemented as a separate `RealTimeCarbonSource` class, following the same interface as `ElectricityMapRealTimeSource` and `SustainGymMOERSource`. This enables:

- Plugin architecture: Add new data sources without modifying existing code
- Automatic fallback: `DegradationChainManager` handles tier selection
- Consistent interface: All sources implement `get_historical_window()`, `get_current_intensity()`, `get_forecast()`

### 2. Region-Specific Fallback Chains

UK regions use a different fallback chain than other regions:

- **UK**: UK Grid → EM → Fixed Config
- **Others**: EM Full → EM CI → NASA

This is implemented by checking `region in _UK_REGIONS` in `DegradationChainManager.fetch_cef_package()`.

### 3. PCHIP Interpolation

UK Grid API provides 30-min resolution data. We use PCHIP (Piecewise Cubic Hermite Interpolating Polynomial) to interpolate to 5-min resolution:

- Preserves monotonicity (no non-physical oscillations)
- Better than linear interpolation for carbon intensity curves
- Same approach as existing `ElectricityMapRealTimeSource`

### 4. Triple-Perspective CEF

UK carbon intensity (from National Grid API) is converted to three perspectives:

- **AEF-Gen**: Direct from API (average carbon intensity)
- **AEF-Consumption**: `CEF_Gen × 0.88` (accounting for transmission losses)
- **MEF**: `CEF_Gen × 1.15` (marginal, typically higher due to fossil peakers)

## Files Changed

| File | Change |
|------|--------|
| `data_sources/uk_grid_carbon.py` | **NEW** UK Grid Carbon data source |
| `data_sources/degradation_chain.py` | **MODIFIED** Added UK fallback chain |
| `api/v5_core.py` | **MODIFIED** Use DegradationChainManager for all regions |
| `data_sources/realtime_source.py` | **MODIFIED** (previous) Added UK regions to registry |
| `lca_uk_v5.py` | **NEW** V5-based UK LCA calculation script |
| `test_v5_uk.py` | **NEW** UK V5 integration tests |

## Verification

Run the test suite:

```bash
python test_v5_uk.py --demo
```

Expected output:
```
[PASS] uk_grid_source
[PASS] cef_curve
[PASS] v5_api

All tests passed!
```
