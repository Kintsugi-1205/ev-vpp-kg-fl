"""Weather feature provider for recommendation-time personalization.

Keeps the recommendation path deterministic by default while allowing tests or
production code to inject richer weather signals. The default provider is a
small heuristic model keyed by hour.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class WeatherReading:
    hour: int
    temperature_c: float
    precipitation_prob: float
    comfort_penalty: float
    travel_penalty: float


@runtime_checkable
class WeatherProvider(Protocol):
    def get_weather(self, hour: int, region: str = "shanghai_public") -> WeatherReading: ...


class HeuristicWeatherProvider:
    def get_weather(self, hour: int, region: str = "shanghai_public") -> WeatherReading:
        hour = int(hour) % 24
        if 6 <= hour <= 8:
            temp = 27.0
            precip = 0.20
        elif 9 <= hour <= 17:
            temp = 33.0
            precip = 0.10
        elif 18 <= hour <= 22:
            temp = 29.0
            precip = 0.25
        else:
            temp = 25.0
            precip = 0.05
        comfort_penalty = min(abs(temp - 24.0) / 20.0, 1.0)
        travel_penalty = min(precip * 1.5 + comfort_penalty * 0.3, 1.0)
        return WeatherReading(
            hour=hour,
            temperature_c=temp,
            precipitation_prob=precip,
            comfort_penalty=round(comfort_penalty, 4),
            travel_penalty=round(travel_penalty, 4),
        )


_provider: WeatherProvider = HeuristicWeatherProvider()


def get_weather_provider() -> WeatherProvider:
    return _provider


def set_weather_provider(provider: WeatherProvider) -> None:
    global _provider
    _provider = provider
