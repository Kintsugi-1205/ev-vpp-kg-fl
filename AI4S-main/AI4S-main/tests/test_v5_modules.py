"""Test suite for VPP-EV LCA v5.0 modules.

Covers:
  - StreamingRanker (real-time grading)
  - Load profiles (5-min resolution)
  - Monte Carlo (vectorized)
  - CEF curve generation (5-min)
  - Real-time engine
  - Forecaster (24h prediction)
  - v5 API entry point
  - v4 backward compatibility
"""

import pytest
import numpy as np
import pandas as pd
from datetime import datetime, timezone, timedelta

# ---------------------------------------------------------------------------
# StreamingRanker Tests
# ---------------------------------------------------------------------------

class TestStreamingRanker:
    """Tests for credit/streaming_ranker.py"""
    
    def test_import(self):
        from carbon_trust.credit.streaming_ranker import StreamingRanker, EpisodeGrade
        assert StreamingRanker is not None
    
    def test_add_episode_basic(self):
        from carbon_trust.credit.streaming_ranker import StreamingRanker
        
        ranker = StreamingRanker()
        result = ranker.add_episode("ep_001", 450.0)
        
        assert result.episode_id == "ep_001"
        assert result.intensity == 450.0
        assert result.grade in ["A", "B", "C"]
        assert result.factor in [1.0, 0.7, 0.3]
        assert 0.0 <= result.percentile <= 1.0
    
    def test_grade_distribution(self):
        from carbon_trust.credit.streaming_ranker import StreamingRanker
        
        ranker = StreamingRanker()
        
        # Add 10 episodes with varying intensities
        intensities = [400, 420, 440, 450, 460, 480, 500, 520, 540, 560]
        for i, intensity in enumerate(intensities):
            ranker.add_episode(f"ep_{i:03d}", intensity)
        
        distribution = ranker.get_distribution()
        assert distribution["total"] == 10
        assert distribution["A"] + distribution["B"] + distribution["C"] == 10
    
    def test_percentile_ordering(self):
        from carbon_trust.credit.streaming_ranker import StreamingRanker
        
        ranker = StreamingRanker()
        
        # Lower intensity should have lower percentile (better)
        ranker.add_episode("ep_high", 600.0)
        ranker.add_episode("ep_low", 400.0)
        
        pct_low = ranker.get_percentile("ep_low")
        pct_high = ranker.get_percentile("ep_high")
        
        assert pct_low < pct_high
    
    def test_update_episode(self):
        from carbon_trust.credit.streaming_ranker import StreamingRanker
        
        ranker = StreamingRanker()
        ranker.add_episode("ep_001", 500.0)
        
        # Update intensity
        affected = ranker.update_episode("ep_001", 450.0)
        
        assert len(affected) >= 1
        assert affected[0].intensity == 450.0
    
    def test_daily_reset(self):
        from carbon_trust.credit.streaming_ranker import StreamingRanker
        
        ranker = StreamingRanker()
        ranker.add_episode("ep_001", 500.0)
        assert len(ranker) == 1
        
        ranker.reset()
        assert len(ranker) == 0
    
    def test_large_scale_performance(self):
        from carbon_trust.credit.streaming_ranker import StreamingRanker
        import time
        
        ranker = StreamingRanker()
        
        start = time.time()
        for i in range(1000):
            ranker.add_episode(f"ep_{i:04d}", 400 + i * 0.2)
        elapsed = time.time() - start
        
        # Should complete in < 1 second
        assert elapsed < 1.0
        assert len(ranker) == 1000


# ---------------------------------------------------------------------------
# Load Profile Tests
# ---------------------------------------------------------------------------

class TestLoadProfiles:
    """Tests for data_sources/load_profiles.py"""
    
    def test_import(self):
        from infrastructure.data_sources.load_profiles import compute_load_profile_5min
        assert compute_load_profile_5min is not None
    
    def test_288_points_output(self):
        from infrastructure.data_sources.load_profiles import compute_load_profile_5min
        
        load_5min = compute_load_profile_5min(80.9, "2025-06-15", "cn-east-shanghai")
        
        assert load_5min.shape == (288,)
        assert np.all(load_5min > 0)
    
    def test_monthly_total_consistency(self):
        from infrastructure.data_sources.load_profiles import compute_load_profile_5min
        import calendar
        
        monthly_gwh = 80.9
        load_5min = compute_load_profile_5min(monthly_gwh, "2025-06-15", "cn-east-shanghai")
        
        # Calculate daily total from 5-min profile
        daily_kwh = load_5min.sum() * (5 / 60.0)  # 5-min intervals to hours
        
        # Expected daily average
        num_days = calendar.monthrange(2025, 6)[1]
        expected_daily_kwh = monthly_gwh * 1e6 / num_days
        
        # Should be within 5% (due to shape normalization)
        assert abs(daily_kwh - expected_daily_kwh) / expected_daily_kwh < 0.05
    
    def test_hourly_backward_compat(self):
        from infrastructure.data_sources.load_profiles import compute_load_profile_hourly
        
        load_hourly = compute_load_profile_hourly(80.9, 15, 6, 2025)
        
        assert load_hourly.shape == (24,)
        assert np.all(load_hourly > 0)


# ---------------------------------------------------------------------------
# Monte Carlo Tests
# ---------------------------------------------------------------------------

class TestMonteCarlo:
    """Tests for engine/monte_carlo.py"""
    
    def test_import(self):
        from carbon_trust.engine.monte_carlo import run_monte_carlo_vectorized
        assert run_monte_carlo_vectorized is not None
    
    def test_vectorized_basic(self):
        from carbon_trust.engine.monte_carlo import run_monte_carlo_vectorized
        
        episodes = [{
            "episode_id": 1,
            "energy_kwh": 30.0,
            "grid_demand_kwh": 35.0,
            "cef_gen": 500.0,
            "cef_con": 425.0,
            "mfg_amortized": 26.11,
            "charger_eff": 0.93,
            "grid_loss_base": 0.05,
        }]
        
        results = run_monte_carlo_vectorized(episodes, n_simulations=1000)
        
        assert len(results) == 1
        assert "con_ci95_low" in results[0]
        assert "con_ci95_high" in results[0]
        assert results[0]["con_ci95_low"] < results[0]["con_ci95_high"]
    
    def test_multiple_episodes(self):
        from carbon_trust.engine.monte_carlo import run_monte_carlo_vectorized
        
        episodes = [
            {
                "episode_id": i,
                "energy_kwh": 30.0 + i,
                "grid_demand_kwh": 35.0 + i,
                "cef_gen": 500.0,
                "cef_con": 425.0,
                "mfg_amortized": 26.11,
                "charger_eff": 0.93,
                "grid_loss_base": 0.05,
            }
            for i in range(10)
        ]
        
        results = run_monte_carlo_vectorized(episodes, n_simulations=1000)
        
        assert len(results) == 10
    
    def test_reproducibility(self):
        from carbon_trust.engine.monte_carlo import run_monte_carlo_vectorized
        
        episode = [{
            "episode_id": 1,
            "energy_kwh": 30.0,
            "grid_demand_kwh": 35.0,
            "cef_gen": 500.0,
            "cef_con": 425.0,
            "mfg_amortized": 26.11,
            "charger_eff": 0.93,
            "grid_loss_base": 0.05,
        }]
        
        # Run twice
        results1 = run_monte_carlo_vectorized(episode, n_simulations=1000, seed_base=42)
        results2 = run_monte_carlo_vectorized(episode, n_simulations=1000, seed_base=42)
        
        # Should be identical
        assert results1[0]["con_ci95_low"] == results2[0]["con_ci95_low"]
        assert results1[0]["con_ci95_high"] == results2[0]["con_ci95_high"]


# ---------------------------------------------------------------------------
# CEF Curve Tests
# ---------------------------------------------------------------------------

class TestCEFCurve:
    """Tests for engine/cef_curve.py"""
    
    def test_import(self):
        from carbon_trust.engine.cef_curve import generate_realtime_carbon_curve
        assert generate_realtime_carbon_curve is not None
    
    def test_downsample_function(self):
        from carbon_trust.engine.cef_curve import downsample_5min_to_hourly
        
        # Create mock 5-min data
        timestamps = [datetime(2025, 6, 15) + timedelta(minutes=i*5) for i in range(288)]
        df_5min = pd.DataFrame({
            "Timestamp": timestamps,
            "CEF_Gen_g_kWh": np.random.uniform(400, 600, 288),
            "CEF_Consumption_g_kWh": np.random.uniform(350, 500, 288),
            "CEF_MEF_g_kWh": np.random.uniform(600, 800, 288),
            "Green_Ratio": np.random.uniform(0.1, 0.3, 288),
        })
        
        df_hourly = downsample_5min_to_hourly(df_5min)
        
        assert len(df_hourly) == 24
        assert "Hour" in df_hourly.columns


# ---------------------------------------------------------------------------
# Forecaster Tests
# ---------------------------------------------------------------------------

class TestForecaster:
    """Tests for forecast/forecaster.py"""
    
    def test_import(self):
        from carbon_trust.forecast.forecaster import CarbonIntensityForecaster
        assert CarbonIntensityForecaster is not None
    
    def test_forecast_24h_structure(self):
        from carbon_trust.forecast.forecaster import CarbonIntensityForecaster
        
        forecaster = CarbonIntensityForecaster()
        forecast = forecaster.forecast_24h("cn-east-shanghai")
        
        assert len(forecast) == 288
        assert "Timestamp" in forecast.columns
        assert "CEF_Gen_g_kWh" in forecast.columns
        assert "CEF_Low" in forecast.columns
        assert "CEF_High" in forecast.columns
        assert "Forecast_Horizon" in forecast.columns
    
    def test_confidence_interval_ordering(self):
        from carbon_trust.forecast.forecaster import CarbonIntensityForecaster
        
        forecaster = CarbonIntensityForecaster()
        forecast = forecaster.forecast_24h("cn-east-shanghai")
        
        # Low < Point < High
        assert all(forecast["CEF_Low"] < forecast["CEF_Gen_g_kWh"])
        assert all(forecast["CEF_Gen_g_kWh"] < forecast["CEF_High"])
    
    def test_forecast_accuracy_metrics(self):
        from carbon_trust.forecast.forecaster import CarbonIntensityForecaster
        
        forecaster = CarbonIntensityForecaster()
        accuracy = forecaster.get_forecast_accuracy("cn-east-shanghai")
        
        assert "short_term" in accuracy
        assert "medium_term" in accuracy
        assert "long_term" in accuracy
        
        # Short-term should be more accurate than long-term
        assert accuracy["short_term"]["MAE"] < accuracy["long_term"]["MAE"]


# ---------------------------------------------------------------------------
# v5 API Tests
# ---------------------------------------------------------------------------

class TestV5API:
    """Tests for api/v5_core.py"""
    
    def test_import(self):
        from infrastructure.api.v5_core import run_lca_accounting_v5
        assert run_lca_accounting_v5 is not None
    
    def test_invalid_mode(self):
        from infrastructure.api.v5_core import run_lca_accounting_v5
        
        with pytest.raises(ValueError, match="Invalid mode"):
            run_lca_accounting_v5(
                accounting_date="2025-06-15",
                power_data={'Total_GWh': 80.9},
                mode="invalid",
            )
    
    def test_missing_episode_stream(self):
        from infrastructure.api.v5_core import run_lca_accounting_v5
        
        with pytest.raises(ValueError, match="episode_stream required"):
            run_lca_accounting_v5(
                accounting_date="2025-06-15",
                power_data={'Total_GWh': 80.9},
                mode="realtime",
                episode_stream=None,
            )


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

class TestIntegration:
    """Integration tests for v5.0 system"""
    
    def test_realtime_source_factory(self):
        from infrastructure.data_sources import create_realtime_source

        # Should return InterpolatedSource as fallback
        source = create_realtime_source("auto", "cn-east-shanghai")
        assert source is not None
        assert source.is_available()

    def test_region_registry(self):
        from infrastructure.data_sources import REGION_REGISTRY

        assert "cn-east-shanghai" in REGION_REGISTRY
        assert "us-ca-caiso" in REGION_REGISTRY

        # Check required fields
        for region, config in REGION_REGISTRY.items():
            assert "timezone" in config
            assert "primary_source" in config
            assert "load_shape" in config
    
    def test_engine_initialization(self):
        from carbon_trust.engine.realtime_engine import RealtimeLCAEngine
        
        engine = RealtimeLCAEngine(region="cn-east-shanghai")
        assert engine.region == "cn-east-shanghai"
        assert len(engine.rankers) == 4  # 4 scenarios
    
    def test_full_pipeline_mock(self):
        """Test complete pipeline with mock data"""
        from carbon_trust.engine.realtime_engine import RealtimeLCAEngine, EpisodeData
        import pandas as pd
        
        # Create engine
        engine = RealtimeLCAEngine(region="cn-east-shanghai")
        
        # Create mock CEF curve
        timestamps = [datetime(2025, 6, 15) + timedelta(minutes=i*5) for i in range(288)]
        cef_curve = pd.DataFrame({
            "Timestamp": timestamps,
            "CEF_Gen_g_kWh": np.full(288, 500.0),
            "CEF_Consumption_g_kWh": np.full(288, 425.0),
            "CEF_MEF_g_kWh": np.full(288, 700.0),
            "Green_Ratio": np.full(288, 0.15),
            "Load_Factor": np.full(288, 1.0),
        })
        
        # Create mock episode
        episode = EpisodeData(
            episode_id=1,
            scenario="Office",
            timestamps=[0, 300, 600],  # 3 time steps
            power_kw=[10.0, 10.0, 10.0],
            current_a=[20.0, 20.0, 20.0],
            soc_percent=[50.0, 50.0, 50.0],
            temperature_c=[25.0, 25.0, 25.0],
            charger_type_code=2,
            rated_power_kw=50.0,
        )
        
        # Process episode
        result = engine.process_episode(episode, cef_curve)
        
        assert result.episode_id == 1
        assert result.scenario == "Office"
        assert result.credit_grade in ["A", "B", "C"]
        assert result.total_energy_kwh > 0
        assert result.intensity_con_g_kwh > 0
