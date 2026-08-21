"""CI forecast provider for VPP-EV recommendation system.

Defines the CIProvider Protocol and two实现：
- ``TariffBasedCIProvider``：默认，分时电价查表（确定性，离线可用）；
- ``ForecastCIProvider``：包装真实预测器（``CarbonIntensityForecaster`` /
  ``ShortTermCIForecaster``），把 24h 预测序列按 hour 取值，输出真实 CI。

启动装配示例（``scripts/carbon_api_server.py``）：

    from ev_charging.recsys.ci_forecast import set_provider, ForecastCIProvider
    try:
        from carbon_trust.forecast.forecaster import CarbonIntensityForecaster
        set_provider(ForecastCIProvider(CarbonIntensityForecaster()))
    except Exception as e:
        logging.warning("CI 预测器加载失败，回退查表：%s", e)
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CIReading:
    """Carbon intensity reading for a single hour."""
    hour: int
    region: str
    period: str       # "valley" / "flat" / "peak"
    ci_g_kwh: float
    green_ratio: float


@runtime_checkable
class CIProvider(Protocol):
    def get_ci(self, hour: int, region: str) -> CIReading: ...


class TariffBasedCIProvider:
    """Default provider: deterministic CI derived from tariff period.

    Produces the same values the old hardcoded dicts did, but through a
    single injectable interface instead of copy-pasted literals.
    """

    _CI_MAP: dict[str, float] = {"valley": 150.0, "flat": 350.0, "peak": 520.0}
    _GREEN_MAP: dict[str, float] = {"valley": 0.85, "flat": 0.45, "peak": 0.20}

    def __init__(self) -> None:
        from ev_charging.recsys.tariff import TariffModel
        self._tariff = TariffModel()

    def get_ci(self, hour: int, region: str = "shanghai_public") -> CIReading:
        period = self._tariff.get_period(hour, region)
        return CIReading(
            hour=hour,
            region=region,
            period=period.name,
            ci_g_kwh=self._CI_MAP.get(period.name, 350.0),
            green_ratio=self._GREEN_MAP.get(period.name, 0.45),
        )


import time as _time


class ForecastCIProvider:
    """包装真实预测器输出，提供与 TariffBasedCIProvider 同形的 CIReading。

    适配 ``CarbonIntensityForecaster.forecast_24h()``（返回带 Timestamp /
    CEF_Gen_g_kWh / CEF_Low / CEF_High 列的 DataFrame）。预测失败或未就绪
    时，逐次调用回退到 ``TariffBasedCIProvider`` 兜底（不阻断推荐链路）。

    预测器对象需实现 ``forecast_24h(region: str | None = None) -> DataFrame``
    或 ``predict_hour(hour: int, region: str) -> (ci_g_kwh, green_ratio)``；
    二者之一即可。

    缓存策略（避免长期跑生产时预测永久陈旧）：
      - 成功预测：缓存 cis 列表，TTL 默认 3600s（1h），过期自动重取；
      - 失败预测：负缓存默认 300s（5min），过期后允许重试，避免短暂故障
        被永久锁定。
    """

    # 缓存 TTL（秒）
    DEFAULT_SUCCESS_TTL_S = 3600.0   # 成功预测：1h（CI 不必更频繁刷新）
    DEFAULT_NEGATIVE_TTL_S = 300.0   # 失败负缓存：5min（短暂故障后允许重试）

    def __init__(
        self,
        forecaster,
        region_default: str = "shanghai_public",
        success_ttl_s: float = DEFAULT_SUCCESS_TTL_S,
        negative_ttl_s: float = DEFAULT_NEGATIVE_TTL_S,
    ) -> None:
        self._f = forecaster
        self._region_default = region_default
        self._fallback = TariffBasedCIProvider()
        self._success_ttl = success_ttl_s
        self._negative_ttl = negative_ttl_s
        # 缓存结构：{region: (cis_list_or_None, fetched_at_timestamp)}
        self._forecast_cache: dict[str, tuple[list[float] | None, float]] = {}

    def _load_24h(self, region: str) -> list[float] | None:
        """调用 forecaster.forecast_24h，返回 24 个 ci_g_kwh；失败返回 None。

        TTL 区分：成功缓存 success_ttl 秒，负缓存（None）negative_ttl 秒，
        过期自动重取，避免长期运行下 CI 永久陈旧 / 故障永久锁定。
        """
        now = _time.monotonic()
        cached = self._forecast_cache.get(region)
        if cached is not None:
            cis, fetched_at = cached
            ttl = self._success_ttl if cis is not None else self._negative_ttl
            if now - fetched_at < ttl:
                return cis  # 命中缓存（成功 or 负缓存未过期）
            # 过期 → 重新获取
        try:
            df = self._f.forecast_24h(region=region)
            cis = list(df["CEF_Gen_g_kWh"].head(24))
            if len(cis) < 24:
                logger.warning("预测序列长度 < 24（%d），回退查表", len(cis))
                self._forecast_cache[region] = (None, now)
                return None
            self._forecast_cache[region] = (cis, now)
            return cis
        except Exception as e:
            logger.warning("forecast_24h 失败 region=%s：%s；回退查表", region, e)
            # 负缓存（短 TTL）— 允许下次过期后重试，避免故障永久锁定
            self._forecast_cache[region] = (None, now)
            return None

    def get_ci(self, hour: int, region: str | None = None) -> CIReading:
        # region 缺省走构造时注入的 region_default（OCR 发现的 dead-code bug 修复）
        region = region or self._region_default
        # 兜底：用 TariffBasedCIProvider 取 period 与 green_ratio（绿电占比预测
        # 由电网调度模型给出，当前不在 forecast_24h 输出范围内）
        base = self._fallback.get_ci(hour, region)
        cis = self._load_24h(region)
        if cis is None:
            return base
        idx = hour % 24
        return CIReading(
            hour=hour,
            region=region,
            period=base.period,
            ci_g_kwh=float(cis[idx]),
            green_ratio=base.green_ratio,
        )

    def refresh(self, region: str | None = None) -> None:
        """强制清缓存下次重取。region=None 清全部。"""
        if region is None:
            self._forecast_cache.clear()
        else:
            self._forecast_cache.pop(region, None)


# Module-level singleton — swap out with set_provider() for real forecasts
_provider: CIProvider = TariffBasedCIProvider()


def get_provider() -> CIProvider:
    return _provider


def set_provider(provider: CIProvider) -> None:
    """Inject a real CI forecast provider (tests or production)."""
    global _provider
    _provider = provider
