"""
GridCharge EV Charging Load Data Source
========================================

Load EV charging session data from GridCharge dataset (Scotland, UK).

Data source: https://huggingface.co/datasets/djordjebatic/GridCharge
- Sites: 6+ Scottish regions (Aberdeenshire, Edinburgh, Glasgow, Highland, etc.)
- Period: 2022-2025 (33 monthly files, 5M+ sessions)
- Format: Session CSV (Start, Duration, Consumed, CP ID, Connector)

This module converts GridCharge sessions into V5 EpisodeData format for LCA calculation.
Key features:
  - Real session data from Scotland (5M+ charging sessions)
  - Real UK carbon intensity from National Grid API (https://carbonintensity.org.uk)
  - Fallback to pre-fetched 30-day Scotland carbon intensity data
  - Location-based EM zone mapping (UK regions)
"""

import logging
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
import requests

logger = logging.getLogger(__name__)

# UK National Grid API endpoints
UK_CARBON_API_BASE = "https://api.carbonintensity.org.uk"
SCOTLAND_REGION_ID = 2


class GridChargeEVLoadSource:
    """Load EV charging session data from GridCharge dataset."""
    
    def __init__(self, data_dir: Optional[str] = None):
        self._data_dir = data_dir or os.environ.get(
            "GRIDCHARGE_DATA_DIR",
            str(Path(__file__).parent.parent / "data" / "gridcharge")
        )
        self._carbon_cache: Optional[pd.DataFrame] = None  # Instance-level cache
    
    def load_raw_sessions(self, csv_path: str) -> pd.DataFrame:
        """Load raw session data from GridCharge CSV."""
        csv_path = Path(csv_path)
        if not csv_path.exists():
            raise FileNotFoundError(f"Session CSV not found: {csv_path}")
        
        logger.info("Loading raw session data from %s", csv_path)
        df = pd.read_csv(csv_path)
        
        df["Start"] = pd.to_datetime(df["Start"], utc=True)
        df["Duration_td"] = pd.to_timedelta(df["Duration"])
        df["Duration_hours"] = df["Duration_td"].dt.total_seconds() / 3600.0
        df["End"] = df["Start"] + df["Duration_td"]
        df["Avg_Power_kW"] = df["Consumed(kWh)"] / df["Duration_hours"]
        
        logger.info("Loaded %d charging sessions", len(df))
        logger.info("Date range: %s - %s", df["Start"].min(), df["Start"].max())
        logger.info("Energy: %.1f - %.1f kWh (mean: %.1f)", 
                    df["Consumed(kWh)"].min(), 
                    df["Consumed(kWh)"].max(),
                    df["Consumed(kWh)"].mean())
        
        return df
    
    def fetch_uk_carbon_intensity(
        self,
        start: datetime,
        end: datetime,
        regional: bool = True,
        region_id: int = SCOTLAND_REGION_ID,
    ) -> pd.DataFrame:
        """Fetch real carbon intensity from UK National Grid API."""
        all_data = []
        current_start = start
        
        while current_start < end:
            current_end = min(current_start + timedelta(days=14), end)
            
            start_iso = current_start.strftime("%Y-%m-%dT%H:%MZ")
            end_iso = current_end.strftime("%Y-%m-%dT%H:%MZ")
            
            if regional:
                url = f"{UK_CARBON_API_BASE}/regional/intensity/{start_iso}/{end_iso}/regionid/{region_id}"
            else:
                url = f"{UK_CARBON_API_BASE}/intensity/{start_iso}/{end_iso}"
            
            try:
                logger.info("Fetching UK carbon data: %s", url)
                resp = requests.get(url, timeout=30)
                resp.raise_for_status()
                data = resp.json()
                
                if regional:
                    records = data.get('data', {}).get('data', [])
                else:
                    records = data.get('data', [])
                
                for record in records:
                    row = {
                        'timestamp': record['from'],
                        'intensity': record['intensity'].get('actual') or record['intensity'].get('forecast'),
                        'index': record['intensity']['index'],
                    }
                    
                    for fuel in record.get('generationmix', []):
                        row[f"fuel_{fuel['fuel']}"] = fuel['perc']
                    
                    all_data.append(row)
                
                logger.info("  Got %d records", len(records))
                
            except Exception as e:
                logger.warning("Failed to fetch carbon data: %s", e)
            
            current_start = current_end
        
        if not all_data:
            raise ValueError("No carbon intensity data available")
        
        df = pd.DataFrame(all_data)
        df['timestamp'] = pd.to_datetime(df['timestamp'])
        df.sort_values('timestamp', inplace=True)
        df.reset_index(drop=True, inplace=True)
        
        logger.info("Fetched %d carbon intensity records", len(df))
        return df
    
    def load_carbon_intensity_cache(self) -> pd.DataFrame:
        """Load pre-fetched UK carbon intensity data.
        
        Priority:
        1. Historical data 2022-2025 (69,440 records)
        2. Recent 30-day data
        3. Scotland regional data
        
        Results are cached at the instance level to avoid repeated disk reads.
        """
        # Return instance-level cache if available
        if self._carbon_cache is not None:
            return self._carbon_cache
        
        # Try historical data first (2022-2025)
        historical_path = Path(self._data_dir) / "historical_carbon" / "uk_carbon_2022_2025.csv"
        
        if historical_path.exists():
            logger.info("Loading historical carbon intensity (2022-2025) from %s", historical_path)
            df = pd.read_csv(historical_path, parse_dates=['timestamp'])
            logger.info("Loaded %d records", len(df))
            self._carbon_cache = df
            return df
        
        # Fallback to recent 30-day data
        cache_path = Path(self._data_dir) / "uk_carbon_intensity_30days.csv"
        
        if not cache_path.exists():
            cache_path = Path(self._data_dir) / "scotland_carbon_intensity_30days.csv"
        
        if not cache_path.exists():
            raise FileNotFoundError(
                f"Carbon intensity cache not found: {cache_path}\n"
                f"Run: source.fetch_and_cache_carbon_intensity()"
            )
        
        logger.info("Loading cached carbon intensity from %s", cache_path)
        df = pd.read_csv(cache_path, parse_dates=['timestamp'])
        logger.info("Loaded %d records", len(df))
        
        self._carbon_cache = df
        return df
    
    def fetch_and_cache_carbon_intensity(self, days: int = 30):
        """Fetch and cache carbon intensity data from UK National Grid API."""
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=days)
        
        # Fetch national data (has actual intensity values)
        df = self.fetch_uk_carbon_intensity(start, end, regional=False)
        
        cache_path = Path(self._data_dir) / "uk_carbon_intensity_30days.csv"
        df.to_csv(cache_path, index=False)
        logger.info("Cached %d records to %s", len(df), cache_path)
        
        return df
    
    def get_carbon_intensity_for_session(
        self,
        start_time: datetime,
        duration_hours: float,
        use_cache: bool = True,
    ) -> dict:
        """Get carbon intensity for a specific charging session."""
        end_time = start_time + timedelta(hours=duration_hours)
        
        try:
            if use_cache:
                df = self.load_carbon_intensity_cache()
            else:
                df = self.fetch_uk_carbon_intensity(start_time, end_time)
            
            mask = (df['timestamp'] >= start_time) & (df['timestamp'] <= end_time)
            session_data = df[mask]
            
            if session_data.empty:
                logger.warning("No carbon data for %s - %s, using fallback", start_time, end_time)
                return self._get_fallback_carbon_intensity()
            
            fuel_cols = [c for c in session_data.columns if c.startswith('fuel_')]
            
            result = {
                'mean_intensity': session_data['intensity'].mean(),
                'min_intensity': session_data['intensity'].min(),
                'max_intensity': session_data['intensity'].max(),
                'fuel_mix': {},
            }
            
            for col in fuel_cols:
                fuel_name = col.replace('fuel_', '')
                result['fuel_mix'][fuel_name] = session_data[col].mean()
            
            return result
            
        except Exception as e:
            logger.warning("Failed to get carbon intensity: %s, using fallback", e)
            return self._get_fallback_carbon_intensity()
    
    def _get_fallback_carbon_intensity(self) -> dict:
        """Fallback carbon intensity when real data unavailable."""
        return {
            'mean_intensity': 107.2,
            'min_intensity': 27,
            'max_intensity': 199,
            'fuel_mix': {
                'biomass': 1.5, 'coal': 0.0, 'gas': 0.1,
                'nuclear': 28.0, 'hydro': 0.0, 'solar': 3.9,
                'wind': 62.7, 'imports': 3.7, 'other': 0.0,
            }
        }
    
    def to_episode_data(
        self,
        sessions: pd.DataFrame,
        scenario: str = "Office",
        max_episodes: Optional[int] = None,
        use_real_carbon: bool = True,
    ) -> list:
        """Convert GridCharge sessions to V5 EpisodeData format."""
        from engine.realtime_engine import EpisodeData
        
        episodes = []
        
        for idx, row in sessions.iterrows():
            if max_episodes and len(episodes) >= max_episodes:
                break
            
            start_time = row["Start"]
            duration_hours = row["Duration_hours"]
            energy_kwh = row["Consumed(kWh)"]
            avg_power = row["Avg_Power_kW"]
            
            if duration_hours <= 0 or energy_kwh <= 0:
                continue
            
            num_steps = max(1, int(duration_hours * 12))
            
            if num_steps < 2:
                continue
            
            timestamps = [(i * 300) for i in range(num_steps)]
            power_profile = [avg_power] * num_steps
            
            current_a = [p * 1000 / 400 for p in power_profile]
            soc_percent = np.linspace(20, 80, num_steps).tolist()
            temperature_c = [10.0] * num_steps
            
            # Get real carbon intensity
            carbon_data = self.get_carbon_intensity_for_session(
                start_time, duration_hours, use_cache=use_real_carbon
            )
            
            episode = EpisodeData(
                episode_id=idx if isinstance(idx, (int, float)) else hash(str(idx)) % 10000,
                scenario=scenario,
                timestamps=timestamps,
                power_kw=power_profile,
                current_a=current_a,
                soc_percent=soc_percent,
                temperature_c=temperature_c,
                charger_type_code=2,
                rated_power_kw=avg_power * 1.2,
            )
            
            episode.start_time = start_time
            episode.duration_hours = duration_hours
            episode.energy_kwh = energy_kwh
            episode.region = "Scotland"
            episode.carbon_intensity = carbon_data
            
            episodes.append(episode)
        
        logger.info("Converted %d sessions to EpisodeData format", len(episodes))
        return episodes
    
    def load_and_convert(
        self,
        csv_path: str,
        scenario: str = "Office",
        max_episodes: Optional[int] = None,
    ) -> list:
        """Convenience method to load and convert in one step."""
        sessions = self.load_raw_sessions(csv_path)
        return self.to_episode_data(sessions, scenario=scenario, max_episodes=max_episodes)
    
    def get_session_statistics(self, sessions: pd.DataFrame) -> dict:
        """Get summary statistics for a session dataset."""
        return {
            "num_sessions": len(sessions),
            "date_range": {
                "start": str(sessions["Start"].min()),
                "end": str(sessions["Start"].max()),
            },
            "energy_kwh": {
                "mean": sessions["Consumed(kWh)"].mean(),
                "min": sessions["Consumed(kWh)"].min(),
                "max": sessions["Consumed(kWh)"].max(),
                "std": sessions["Consumed(kWh)"].std(),
            },
            "duration_hours": {
                "mean": sessions["Duration_hours"].mean(),
                "min": sessions["Duration_hours"].min(),
                "max": sessions["Duration_hours"].max(),
            },
            "avg_power_kw": {
                "mean": sessions["Avg_Power_kW"].mean(),
                "min": sessions["Avg_Power_kW"].min(),
                "max": sessions["Avg_Power_kW"].max(),
            },
            "unique_chargers": sessions["CP ID"].nunique(),
        }
