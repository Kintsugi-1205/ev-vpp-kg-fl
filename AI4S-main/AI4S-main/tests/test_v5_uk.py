"""Test UK region support in V5 core API.

This script tests that UK regions can be processed through run_lca_accounting_v5()
using the DegradationChainManager with UK Grid Carbon API as the primary data source.

Usage:
    python test_v5_uk.py              # Test with uk-scotland region
    python test_v5_uk.py --demo       # Run demo with sample data
"""

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd
import pytest

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

from infrastructure.api.v5_core import run_lca_accounting_v5

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s'
)
logger = logging.getLogger(__name__)


@pytest.mark.skip(reason="Manual integration test requiring UK grid data access")
def test_uk_cef_curve_generation(region: str = "uk-scotland"):
    """Test CEF curve generation for UK regions."""
    print("=" * 80)
    print(f" Testing UK CEF Curve Generation | Region: {region}")
    print("=" * 80)
    
    from data_sources.degradation_chain import DegradationChainManager
    import asyncio
    
    manager = DegradationChainManager()
    
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
        package = loop.run_until_complete(
            manager.fetch_cef_package(region, "2025-04-30", lookback_hours=24)
        )
        loop.close()
        
        print(f"\n[OK] Degradation chain completed")
        print(f"  Tier used: {manager.last_report.tier_used}")
        print(f"  Source: {manager.last_report.source_name}")
        print(f"  Confidence: {manager.last_report.confidence}")
        print(f"  Reason: {manager.last_report.reason}")
        
        if not package.carbon_intensity_df.empty:
            df = package.carbon_intensity_df
            print(f"\n[OK] CEF data returned: {len(df)} data points")
            print(f"  CEF Gen: {df['CEF_Gen_g_kWh'].min():.1f} - {df['CEF_Gen_g_kWh'].max():.1f} g/kWh")
            print(f"  Mean CI: {df['CEF_Gen_g_kWh'].mean():.1f} g/kWh")
            print(f"  Green Ratio: {df['Green_Ratio'].min():.3f} - {df['Green_Ratio'].max():.3f}")
        else:
            print(f"\n[WARN] CEF DataFrame is empty")
            
    except Exception as e:
        print(f"\n[ERROR] CEF curve generation failed: {e}")
        import traceback
        traceback.print_exc()


@pytest.mark.skip(reason="Manual integration test requiring UK grid data access")
def test_uk_grid_carbon_source():
    """Test UK Grid Carbon source directly."""
    print("\n" + "=" * 80)
    print(" Testing UK Grid Carbon Source Directly")
    print("=" * 80)
    
    from data_sources.uk_grid_carbon import UKGridCarbonSource
    import asyncio
    
    source = UKGridCarbonSource()
    
    print(f"\n[1] Checking availability...")
    available = source.is_available()
    print(f"  Available: {available}")
    
    if not available:
        print("  [SKIP] UK Grid API not accessible")
        pytest.skip("UK Grid API not accessible")
    
    print(f"\n[2] Fetching historical data (24h)...")
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
        df = loop.run_until_complete(
            source.get_historical_window("uk-scotland", lookback_minutes=1440)
        )
        loop.close()
        
        if not df.empty:
            print(f"  [OK] Fetched {len(df)} data points")
            print(f"  CEF Gen: {df['CEF_Gen_g_kWh'].min():.1f} - {df['CEF_Gen_g_kWh'].max():.1f} g/kWh")
            print(f"  Mean CI: {df['CEF_Gen_g_kWh'].mean():.1f} g/kWh")
        else:
            print(f"  [ERROR] Empty DataFrame")
    except Exception as e:
        print(f"  [ERROR] Fetch failed: {e}")


@pytest.mark.skip(reason="Manual integration test requiring UK grid data access")
def test_v5_api_uk_region(region: str = "uk-scotland"):
    """Test full V5 API with UK region."""
    print("\n" + "=" * 80)
    print(f" Testing V5 API with UK Region | {region}")
    print("=" * 80)
    
    # Use sample power data (UK typical)
    power_data = {
        'Total_GWh': 25.0,
        'Coal_GWh': 2.0,  # UK has very little coal
        'Wind_GWh': 10.0,
        'Solar_GWh': 3.0,
    }
    
    print(f"\n[1] Calling run_lca_accounting_v5()...")
    print(f"  Region: {region}")
    print(f"  Power data: {power_data}")
    
    try:
        result = run_lca_accounting_v5(
            accounting_date="2025-04-30",
            power_data=power_data,
            region=region,
            mode="batch",
            use_em_data=True,
            save_trust_artifacts=False,
        )
        
        print(f"\n[OK] V5 API completed successfully")
        print(f"  Summary: {result.get('summary', {})}")
        
        # Check scenarios
        scenarios = result.get('scenarios', {})
        for scenario_name, df in scenarios.items():
            if isinstance(df, pd.DataFrame) and not df.empty:
                print(f"\n  Scenario: {scenario_name}")
                print(f"    Episodes: {len(df)}")
                if 'Intensity_Consumption_g_kWh' in df.columns:
                    print(f"    Avg Intensity: {df['Intensity_Consumption_g_kWh'].mean():.1f} g/kWh")

    except Exception as e:
        print(f"\n[ERROR] V5 API failed: {e}")
        import traceback
        traceback.print_exc()
