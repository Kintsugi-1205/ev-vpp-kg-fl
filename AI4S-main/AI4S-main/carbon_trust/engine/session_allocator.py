from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd


@dataclass(frozen=True)
class SessionAllocationConfig:
    strategy: str = "uniform"
    freq_minutes: int = 30


def split_session_into_periods(
    start: pd.Timestamp,
    duration_hours: float,
    freq: str = "30min",
) -> pd.DatetimeIndex:
    end = start + pd.Timedelta(hours=duration_hours)
    period_starts = pd.date_range(
        start.floor(freq),
        end.ceil(freq) - pd.Timedelta(freq),
        freq=freq,
    )
    if len(period_starts) == 0:
        period_starts = pd.DatetimeIndex([start.floor(freq)])
    return period_starts


def allocate_session_energy(
    energy_kwh: float,
    duration_hours: float,
    period_starts: pd.DatetimeIndex,
    strategy: str = "uniform",
) -> pd.DataFrame:
    n_periods = len(period_starts)
    if strategy != "uniform":
        raise ValueError(f"Unsupported allocation strategy in phase 1: {strategy}")

    energy_per_period = energy_kwh / n_periods
    duration_per_period = duration_hours / n_periods

    return pd.DataFrame({
        "period_start": period_starts,
        "period_end": period_starts + pd.Timedelta(minutes=30),
        "energy_kwh": energy_per_period,
        "duration_hours": duration_per_period,
        "avg_power_kw": energy_per_period / max(duration_per_period, 0.001),
        "allocation_strategy": strategy,
    })


def allocate_sessions_to_periods(
    sessions: pd.DataFrame,
    max_episodes: Optional[int] = None,
    strategy: str = "uniform",
) -> pd.DataFrame:
    rows: list[dict] = []
    if max_episodes:
        sessions = sessions.head(max_episodes)

    for idx, row in sessions.iterrows():
        start = row["Start"]
        duration_h = row["Duration_hours"]
        energy = row["Consumed(kWh)"]

        if duration_h <= 0 or energy <= 0:
            continue

        period_starts = split_session_into_periods(start, duration_h, freq="30min")
        alloc_df = allocate_session_energy(
            energy_kwh=energy,
            duration_hours=duration_h,
            period_starts=period_starts,
            strategy=strategy,
        )

        episode_id = idx if isinstance(idx, int) else int(hash(str(idx)) % 100000)
        for _, alloc in alloc_df.iterrows():
            rows.append({
                "episode_id": episode_id,
                "period_start": alloc["period_start"],
                "period_end": alloc["period_end"],
                "energy_kwh": alloc["energy_kwh"],
                "duration_hours": alloc["duration_hours"],
                "avg_power_kw": alloc["avg_power_kw"],
                "allocation_strategy": alloc["allocation_strategy"],
                "session_start": start,
                "session_duration_hours": duration_h,
                "session_energy_kwh": energy,
                "cp_id": row.get("CP ID", 0),
                "connector": row.get("Connector", 0),
            })

    return pd.DataFrame(rows)
