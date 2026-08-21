"""UK Unified Dataset Builder for Hybrid Carbon Intensity Modeling.

Builds a unified dataset aligning:
  1. NASA POWER hourly weather (wind, solar, temperature, pressure, humidity)
  2. NESO carbon intensity (30-min, actual + forecast)
  3. NESO generation mix (30-min fuel percentages)
  4. Derived features (green ratio, renewable fraction)

Output: Parquet files with 48 rows/day at 30-min resolution.

UK locations:
  - Edinburgh (55.95N, -3.18W): Scotland, primary for GridCharge validation
  - London (51.50N, -0.12W): England, secondary for national comparison
"""

import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
import requests

logger = logging.getLogger(__name__)

# UK locations for NASA POWER queries
UK_LOCATIONS = {
    "edinburgh": {"lat": 55.95, "lon": -3.18, "name": "Edinburgh (Scotland)"},
    "london": {"lat": 51.50, "lon": -0.12, "name": "London (England)"},
    "gb_centre": {"lat": 53.50, "lon": -2.00, "name": "GB Centre Point"},
}

# NASA POWER API parameters for renewable energy modeling
NASA_PARAMS = [
    "WS10M",        # Wind Speed at 10m (m/s)
    "WS50M",        # Wind Speed at 50m (m/s)
    "WD10M",        # Wind Direction at 10m (degrees)
    "ALLSKY_SFC_SW_DWN",  # All-sky surface shortwave downward irradiance (W/m²)
    "CLRSKY_SFC_SW_DWN",  # Clear-sky surface shortwave downward irradiance (W/m²)
    "T2M",          # Temperature at 2m (°C)
    "RH2M",         # Relative Humidity at 2m (%)
    "PS",           # Surface Pressure (kPa)
    "CLOUD_AMT",    # Cloud Amount (%)
]

NESO_API_BASE = "https://api.carbonintensity.org.uk"


def fetch_nasa_power_hourly(
    start_date: str,
    end_date: str,
    location: str = "edinburgh",
    timeout: int = 30,
) -> pd.DataFrame:
    """Fetch NASA POWER hourly meteorological data.

    Args:
        start_date: Start date (YYYY-MM-DD)
        end_date: End date (YYYY-MM-DD)
        location: Key from UK_LOCATIONS
        timeout: Request timeout in seconds

    Returns:
        DataFrame with hourly weather data
    """
    loc = UK_LOCATIONS.get(location)
    if loc is None:
        raise ValueError(f"Unknown location: {location}. Choose from {list(UK_LOCATIONS.keys())}")

    params_str = ",".join(NASA_PARAMS)
    start_fmt = start_date.replace("-", "")
    end_fmt = end_date.replace("-", "")

    url = (
        f"https://power.larc.nasa.gov/api/temporal/hourly/point"
        f"?start={start_fmt}&end={end_fmt}"
        f"&latitude={loc['lat']}&longitude={loc['lon']}"
        f"&community=re"
        f"&parameters={params_str}"
        f"&format=json"
    )

    logger.info("Fetching NASA POWER data: %s (%s) from %s to %s",
                loc["name"], location, start_date, end_date)

    try:
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
    except Exception as e:
        logger.error("NASA POWER API request failed: %s", e)
        return pd.DataFrame()

    payload = resp.json()
    properties = payload.get("properties", {})
    parameter = properties.get("parameter", {})

    if not parameter:
        logger.error("No parameter data in NASA POWER response")
        return pd.DataFrame()

    # Build DataFrame from parameter dict
    records = {}
    for param_name, time_series in parameter.items():
        records[param_name] = time_series

    df = pd.DataFrame(records)

    # NASA returns timestamps as YYYYMMDDHH strings in the keys
    # The index is the timestamp string
    df.index = pd.to_datetime(df.index, format="%Y%m%d%H", utc=True)
    df.index.name = "timestamp"

    # Replace NASA sentinel values (-999) with NaN
    df = df.replace(-999, np.nan)

    # Drop rows where ALL values are NaN
    df = df.dropna(how="all")

    logger.info("NASA POWER: %d hourly records for %s (%s to %s)",
                len(df), loc["name"], df.index.min(), df.index.max())

    return df


def fetch_neso_generation_mix(
    start_date: str,
    end_date: str,
    timeout: int = 15,
) -> pd.DataFrame:
    """Fetch NESO generation mix data (30-min resolution).

    The API returns at most ~14 days per request, so we batch.

    Args:
        start_date: Start datetime ISO string (YYYY-MM-DDTHH:MMZ)
        end_date: End datetime ISO string
        timeout: Request timeout

    Returns:
        DataFrame with fuel mix percentages per 30-min period
    """
    all_records = []

    start_dt = pd.Timestamp(start_date, tz="UTC")
    end_dt = pd.Timestamp(end_date, tz="UTC")

    current_start = start_dt
    while current_start < end_dt:
        current_end = min(current_start + timedelta(days=14), end_dt)

        start_iso = current_start.strftime("%Y-%m-%dT%H:%MZ")
        end_iso = current_end.strftime("%Y-%m-%dT%H:%MZ")

        url = f"{NESO_API_BASE}/generation/{start_iso}/{end_iso}"

        try:
            logger.info("Fetching NESO generation mix: %s to %s", start_iso, end_iso)
            resp = requests.get(url, timeout=timeout)
            resp.raise_for_status()
            data = resp.json()

            entries = data.get("data", [])
            if not isinstance(entries, list):
                entries = [entries]

            for entry in entries:
                dt_str = entry.get("from")
                if dt_str is None:
                    continue

                row = {"timestamp": pd.Timestamp(dt_str, tz="UTC")}

                for fuel_entry in entry.get("generationmix", []):
                    fuel_name = fuel_entry.get("fuel", "unknown")
                    row[f"fuel_{fuel_name}"] = fuel_entry.get("perc", 0.0)

                all_records.append(row)

            logger.info("  Got %d records", len(entries))

        except Exception as e:
            logger.warning("NESO generation mix fetch failed: %s", e)

        current_start = current_end
        time.sleep(0.5)  # Rate limiting

    if not all_records:
        return pd.DataFrame()

    df = pd.DataFrame(all_records)
    df = df.sort_values("timestamp").reset_index(drop=True)
    df = df.drop_duplicates(subset=["timestamp"])

    logger.info("NESO generation mix: %d records (%s to %s)",
                len(df), df["timestamp"].min(), df["timestamp"].max())

    return df


def load_existing_carbon_history(data_dir: Optional[str] = None) -> pd.DataFrame:
    """Load pre-fetched UK carbon intensity history (2022-2025).

    Returns:
        DataFrame with columns: timestamp, intensity_actual, intensity_forecast, index, intensity
    """
    data_dir = Path(data_dir or Path(__file__).parent.parent / "data" / "gridcharge")
    csv_path = data_dir / "historical_carbon" / "uk_carbon_2022_2025.csv"

    if not csv_path.exists():
        raise FileNotFoundError(f"Carbon history not found: {csv_path}")

    df = pd.read_csv(csv_path, parse_dates=["timestamp"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values("timestamp").reset_index(drop=True)

    logger.info("Loaded carbon history: %d records (%s to %s)",
                len(df), df["timestamp"].min(), df["timestamp"].max())

    return df


def align_weather_to_30min(df_hourly: pd.DataFrame) -> pd.DataFrame:
    """Interpolate hourly NASA weather data to 30-min resolution.

    Strategy:
    - Wind speed: linear interpolation (smooth within hour)
    - Wind direction: NOT interpolated (circular quantity, use forward fill)
    - Solar irradiance: linear interpolation
    - Temperature: linear interpolation
    - Other scalars: linear interpolation

    Args:
        df_hourly: DataFrame with hourly timestamp index

    Returns:
        DataFrame with 30-min resolution
    """
    if df_hourly.empty:
        return df_hourly

    # Create 30-min target timestamps
    start = df_hourly.index.min().floor("30min")
    end = df_hourly.index.max().ceil("30min")
    target_idx = pd.date_range(start, end, freq="30min", tz="UTC")

    # Columns that should NOT be interpolated (circular)
    no_interp_cols = {"WD10M"}
    interp_cols = [c for c in df_hourly.columns if c not in no_interp_cols]

    result_dfs = []

    # Interpolate continuous columns
    if interp_cols:
        df_interp = df_hourly[interp_cols].copy()
        df_interp = df_interp.reindex(df_interp.index.union(target_idx))
        df_interp = df_interp.interpolate(method="time")
        df_interp = df_interp.reindex(target_idx)
        result_dfs.append(df_interp)

    # Forward-fill circular columns
    if no_interp_cols.intersection(df_hourly.columns):
        circ_cols = list(no_interp_cols.intersection(df_hourly.columns))
        df_circ = df_hourly[circ_cols].copy()
        df_circ = df_circ.reindex(df_circ.index.union(target_idx))
        df_circ = df_circ.ffill()
        df_circ = df_circ.reindex(target_idx)
        result_dfs.append(df_circ)

    if result_dfs:
        df_30min = pd.concat(result_dfs, axis=1)
    else:
        df_30min = pd.DataFrame(index=target_idx)

    df_30min.index.name = "timestamp"

    return df_30min


def build_unified_dataset(
    start_date: str = "2022-01-01",
    end_date: str = "2024-12-31",
    location: str = "edinburgh",
    use_existing_carbon: bool = True,
    output_dir: Optional[str] = None,
) -> pd.DataFrame:
    """Build unified UK dataset: weather + carbon + generation mix.

    This is the main entry point for Phase 1.1.

    Args:
        start_date: Dataset start date (YYYY-MM-DD)
        end_date: Dataset end date (YYYY-MM-DD)
        location: UK location key from UK_LOCATIONS
        use_existing_carbon: Use pre-fetched carbon history (2022-2025)
        output_dir: Directory to save output Parquet files

    Returns:
        Unified DataFrame at 30-min resolution
    """
    output_dir = Path(output_dir or Path(__file__).parent.parent / "data" / "uk_aligned")
    output_dir.mkdir(parents=True, exist_ok=True)

    logger.info("=== Building UK Unified Dataset ===")
    logger.info("Period: %s to %s, Location: %s", start_date, end_date, location)

    # Step 1: Load or fetch carbon intensity (30-min, already available)
    if use_existing_carbon:
        logger.info("Step 1: Loading existing carbon intensity history...")
        df_carbon = load_existing_carbon_history()
        # Filter to requested date range
        start_ts = pd.Timestamp(start_date, tz="UTC")
        end_ts = pd.Timestamp(end_date, tz="UTC") + timedelta(days=1)
        df_carbon = df_carbon[
            (df_carbon["timestamp"] >= start_ts) &
            (df_carbon["timestamp"] <= end_ts)
        ].copy()
    else:
        logger.info("Step 1: Fetching carbon intensity from NESO API...")
        raise NotImplementedError("Use existing carbon history or implement NESO fetch")

    logger.info("Carbon intensity: %d records", len(df_carbon))

    # Step 2: Fetch generation mix (30-min)
    logger.info("Step 2: Fetching NESO generation mix...")
    start_iso = f"{start_date}T00:00Z"
    end_iso = f"{end_date}T23:30Z"
    df_genmix = fetch_neso_generation_mix(start_iso, end_iso)

    if df_genmix.empty:
        logger.warning("No generation mix data available, proceeding without fuel mix")
        df_genmix = pd.DataFrame(columns=["timestamp"])
    else:
        # Save generation mix separately
        genmix_path = output_dir / f"neso_genmix_{start_date}_{end_date}.csv"
        df_genmix.to_csv(genmix_path, index=False)
        logger.info("Generation mix saved: %s (%d records)", genmix_path, len(df_genmix))

    # Step 3: Fetch NASA POWER weather data (hourly → 30-min)
    logger.info("Step 3: Fetching NASA POWER weather data...")
    df_weather_hourly = fetch_nasa_power_hourly(start_date, end_date, location=location)

    if df_weather_hourly.empty:
        logger.warning("No weather data available!")
        df_weather_30min = pd.DataFrame()
    else:
        # Save raw hourly weather
        weather_path = output_dir / f"nasa_weather_hourly_{location}_{start_date}_{end_date}.csv"
        df_weather_hourly.to_csv(weather_path)

        logger.info("Step 3b: Interpolating weather to 30-min...")
        df_weather_30min = align_weather_to_30min(df_weather_hourly)
        df_weather_30min = df_weather_30min.reset_index()

        logger.info("Weather (30-min): %d records", len(df_weather_30min))

    # Step 4: Merge all data sources on timestamp
    logger.info("Step 4: Merging data sources...")

    # Base: carbon intensity
    df_unified = df_carbon[["timestamp", "intensity_actual", "intensity_forecast", "index"]].copy()
    df_unified = df_unified.rename(columns={"intensity_actual": "ci_actual", "index": "ci_index"})

    # Merge generation mix (left join: keep all carbon timestamps)
    if not df_genmix.empty:
        df_unified = df_unified.merge(df_genmix, on="timestamp", how="left")

        # Compute green ratio from fuel mix
        renewable_fuels = ["fuel_wind", "fuel_solar", "fuel_hydro"]
        fossil_fuels = ["fuel_gas", "fuel_coal"]
        renewable_cols = [c for c in renewable_fuels if c in df_unified.columns]
        fossil_cols = [c for c in fossil_fuels if c in df_unified.columns]

        if renewable_cols:
            df_unified["renewable_pct"] = df_unified[renewable_cols].sum(axis=1)
        if fossil_cols:
            df_unified["fossil_pct"] = df_unified[fossil_cols].sum(axis=1)

    # Merge weather data (left join on nearest 30-min)
    if not df_weather_30min.empty:
        df_weather_30min["timestamp"] = pd.to_datetime(df_weather_30min["timestamp"], utc=True)
        # Round to 30-min for exact merge
        df_unified["timestamp_merge"] = df_unified["timestamp"].dt.floor("30min")
        df_weather_30min["timestamp_merge"] = df_weather_30min["timestamp"].dt.floor("30min")

        # Drop duplicate timestamps in weather (keep first)
        df_weather_30min = df_weather_30min.drop_duplicates(subset=["timestamp_merge"], keep="first")

        df_unified = df_unified.merge(
            df_weather_30min.drop(columns=["timestamp"]),
            on="timestamp_merge",
            how="left",
        )
        df_unified = df_unified.drop(columns=["timestamp_merge"])

    # Add derived features
    df_unified["hour"] = df_unified["timestamp"].dt.hour
    df_unified["month"] = df_unified["timestamp"].dt.month
    df_unified["day_of_week"] = df_unified["timestamp"].dt.dayofweek
    df_unified["season"] = df_unified["month"].map(
        {12: "winter", 1: "winter", 2: "winter",
         3: "spring", 4: "spring", 5: "spring",
         6: "summer", 7: "summer", 8: "summer",
         9: "autumn", 10: "autumn", 11: "autumn"}
    )

    # Sort and clean
    df_unified = df_unified.sort_values("timestamp").reset_index(drop=True)

    # Save unified dataset
    output_path = output_dir / f"uk_unified_{location}_{start_date}_{end_date}.csv"
    df_unified.to_csv(output_path, index=False)
    logger.info("Unified dataset saved: %s (%d records, %d columns)",
                output_path, len(df_unified), len(df_unified.columns))

    # Print summary statistics
    _print_dataset_summary(df_unified)

    return df_unified


def _print_dataset_summary(df: pd.DataFrame) -> None:
    """Print summary statistics for the unified dataset."""
    logger.info("=== Dataset Summary ===")
    logger.info("Records: %d", len(df))
    logger.info("Date range: %s to %s", df["timestamp"].min(), df["timestamp"].max())
    logger.info("Columns: %s", df.columns.tolist())

    if "ci_actual" in df.columns:
        valid = df["ci_actual"].dropna()
        logger.info("Carbon intensity: %.1f ± %.1f g/kWh (range: %.1f - %.1f)",
                    valid.mean(), valid.std(), valid.min(), valid.max())

    if "WS10M" in df.columns:
        valid_wind = df["WS10M"].dropna()
        logger.info("Wind speed (10m): %.1f ± %.1f m/s", valid_wind.mean(), valid_wind.std())

    if "ALLSKY_SFC_SW_DWN" in df.columns:
        valid_solar = df["ALLSKY_SFC_SW_DWN"].dropna()
        logger.info("Solar irradiance: %.1f ± %.1f W/m²", valid_solar.mean(), valid_solar.std())

    if "T2M" in df.columns:
        valid_temp = df["T2M"].dropna()
        logger.info("Temperature: %.1f ± %.1f °C", valid_temp.mean(), valid_temp.std())

    # Data coverage
    total_possible = len(df)
    for col_group, cols in {
        "weather": ["WS10M", "T2M", "ALLSKY_SFC_SW_DWN"],
        "carbon": ["ci_actual"],
        "fuel_mix": [c for c in df.columns if c.startswith("fuel_")],
    }.items():
        if cols:
            available = df[cols].notna().any(axis=1).sum()
            coverage = available / total_possible * 100
            logger.info("%s coverage: %.1f%% (%d/%d)", col_group, coverage, available, total_possible)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    # Build dataset for 2022-2024 (3 years)
    # Start with a 1-month test to verify the pipeline
    df = build_unified_dataset(
        start_date="2024-01-01",
        end_date="2024-03-31",
        location="edinburgh",
        use_existing_carbon=True,
    )

    if not df.empty:
        print(f"\nDataset shape: {df.shape}")
        print(f"Columns: {df.columns.tolist()}")
        print(df.head(10))
