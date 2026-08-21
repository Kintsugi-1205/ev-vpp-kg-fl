"""
SustainGym EV Charging Load Data Source
========================================

Load EV charging session data from SustainGym's ACN-Data (Caltech/JPL).

Data source: https://github.com/chrisyeh96/sustaingym
- Sites: Caltech (54 EVSEs), JPL (52 EVSEs)
- Periods: Summer 2019, Fall 2019, Spring 2020, Summer 2021
- Format: CSV.GZ files with charging session data

This module converts charging sessions into V5 EpisodeData format for LCA calculation.
"""

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class ChargingSession:
    """Represents a single EV charging session."""
    session_id: str
    station_id: str
    plug_in_time: datetime
    disconnect_time: datetime
    energy_requested_kwh: float
    charging_duration_min: float


class SustainGymEVLoadSource:
    """Load EV charging session data from SustainGym's ACN-Data.
    
    Usage:
        source = SustainGymEVLoadSource()
        sessions = source.load_sessions(site="caltech", period="Summer 2021")
        episodes = source.to_episode_data(sessions, scenario="Highway")
    
    Data location:
    - If SUSTAINGYM_DATA_DIR env var is set, use that directory
    - Otherwise, use data/sustaingym/evcharging/ relative to project root
    """
    
    _SITES = ["caltech", "jpl"]
    _PERIODS = ["Summer 2019", "Fall 2019", "Spring 2020", "Summer 2021"]
    
    def __init__(self, data_dir: Optional[str] = None):
        self._data_dir = data_dir or os.environ.get(
            "SUSTAINGYM_DATA_DIR",
            str(Path(__file__).parent.parent / "data" / "sustaingym" / "evcharging")
        )
    
    def load_sessions(
        self,
        site: str = "caltech",
        period: str = "Summer 2021",
    ) -> pd.DataFrame:
        """Load charging session data from CSV.GZ file.
        
        Args:
            site: "caltech" or "jpl"
            period: "Summer 2019", "Fall 2019", "Spring 2020", or "Summer 2021"
        
        Returns:
            DataFrame with columns:
            - session_id: Unique session identifier
            - station_id: Charging station ID
            - plug_in_time: When EV was plugged in (UTC)
            - disconnect_time: When EV was disconnected (UTC)
            - energy_requested_kWh: Total energy requested
            - charging_duration_min: Session duration in minutes
        """
        if site not in self._SITES:
            raise ValueError(f"Unknown site: {site}. Must be one of {self._SITES}")
        if period not in self._PERIODS:
            raise ValueError(f"Unknown period: {period}. Must be one of {self._PERIODS}")
        
        # Construct file path
        period_file = period.replace(" ", "_") + ".csv.gz"
        file_path = Path(self._data_dir) / site / period_file
        
        if not file_path.exists():
            raise FileNotFoundError(
                f"Data file not found: {file_path}\n"
                f"Please download from: https://github.com/chrisyeh96/sustaingym/tree/main/sustaingym/data/evcharging/acn_data/{site}/"
            )
        
        logger.info("Loading EV charging data from %s", file_path)
        
        # Read CSV.GZ
        df = pd.read_csv(file_path, compression="gzip")
        
        # Parse timestamps
        if "ConnectedTime" in df.columns:
            df["plug_in_time"] = pd.to_datetime(df["ConnectedTime"], utc=True)
        elif "plug_in_time" in df.columns:
            df["plug_in_time"] = pd.to_datetime(df["plug_in_time"], utc=True)
        
        if "DisconnectedTime" in df.columns:
            df["disconnect_time"] = pd.to_datetime(df["DisconnectedTime"], utc=True)
        elif "disconnect_time" in df.columns:
            df["disconnect_time"] = pd.to_datetime(df["disconnect_time"], utc=True)
        
        # Extract energy
        if "WhRequested" in df.columns:
            df["energy_requested_kWh"] = df["WhRequested"] / 1000.0
        elif "energy_requested_kWh" in df.columns:
            pass  # Already in kWh
        elif "EnergyDelivered" in df.columns:
            df["energy_requested_kWh"] = df["EnergyDelivered"] / 1000.0
        
        # Calculate duration
        if "plug_in_time" in df.columns and "disconnect_time" in df.columns:
            df["charging_duration_min"] = (
                (df["disconnect_time"] - df["plug_in_time"]).dt.total_seconds() / 60.0
            )
        
        # Standardize column names
        df.rename(columns={
            "SessionID": "session_id",
            "StationID": "station_id",
            "ID": "session_id",
        }, inplace=True)
        
        # Select relevant columns
        required_cols = ["session_id", "station_id", "plug_in_time", "disconnect_time", 
                        "energy_requested_kWh", "charging_duration_min"]
        
        available_cols = [c for c in required_cols if c in df.columns]
        df = df[available_cols]
        
        # Drop rows with missing critical data
        df.dropna(subset=["plug_in_time", "disconnect_time", "energy_requested_kWh"], inplace=True)
        
        logger.info("Loaded %d charging sessions from %s/%s", len(df), site, period)
        
        return df
    
    def to_episode_data(
        self,
        sessions: pd.DataFrame,
        scenario: str = "Highway",
        max_episodes: Optional[int] = None,
    ) -> list:
        """Convert charging sessions to V5 EpisodeData format.
        
        Args:
            sessions: DataFrame from load_sessions()
            scenario: Scenario name (Office, Residential, Commercial, Highway)
            max_episodes: Limit number of episodes (for testing)
        
        Returns:
            List of EpisodeData objects
        """
        from engine.realtime_engine import EpisodeData
        
        episodes = []
        
        for idx, row in sessions.iterrows():
            if max_episodes and len(episodes) >= max_episodes:
                break
            
            # Calculate 5-min power profile (uniform distribution for simplicity)
            duration_min = row["charging_duration_min"]
            energy_kwh = row["energy_requested_kWh"]
            
            if duration_min <= 0 or energy_kwh <= 0:
                continue
            
            # Generate 5-min timestamps
            plug_in = row["plug_in_time"]
            num_steps = int(duration_min / 5)
            
            if num_steps < 1:
                continue
            
            timestamps = [
                (plug_in - plug_in.replace(hour=0, minute=0, second=0)).total_seconds()
                + i * 300  # 5-min intervals
                for i in range(num_steps)
            ]
            
            # Uniform power profile
            power_kw = energy_kwh / (duration_min / 60.0)  # Average power
            power_profile = [power_kw] * num_steps
            
            # Assume typical values for missing data
            current_a = [power_kw * 1000 / 400] * num_steps  # Assume 400V
            soc_percent = np.linspace(20, 80, num_steps).tolist()  # 20% → 80%
            temperature_c = [25.0] * num_steps
            
            episode = EpisodeData(
                episode_id=int(idx) if isinstance(idx, (int, float)) else hash(idx) % 10000,
                scenario=scenario,
                timestamps=timestamps,
                power_kw=power_profile,
                current_a=current_a,
                soc_percent=soc_percent,
                temperature_c=temperature_c,
                charger_type_code=2,  # Fast charging
                rated_power_kw=power_kw * 1.2,  # 20% margin
            )
            
            episodes.append(episode)
        
        logger.info("Converted %d sessions to EpisodeData format", len(episodes))
        
        return episodes
    
    def load_and_convert(
        self,
        site: str = "caltech",
        period: str = "Summer 2021",
        scenario: str = "Highway",
        max_episodes: Optional[int] = None,
    ) -> list:
        """Convenience method to load and convert in one step."""
        sessions = self.load_sessions(site=site, period=period)
        return self.to_episode_data(sessions, scenario=scenario, max_episodes=max_episodes)
