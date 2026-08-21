"""F1 ForecastCIProvider：包装真实预测器，注入到 recsys 推荐链路。"""
from __future__ import annotations

import pandas as pd
import pytest


class _MockForecaster:
    """最小 mock：forecast_24h 返回固定 24h CI 序列。"""

    def __init__(self, base_ci: float = 250.0):
        self._base = base_ci

    def forecast_24h(self, region: str | None = None):
        return pd.DataFrame({
            "CEF_Gen_g_kWh": [self._base + h * 5 for h in range(24)],
            "CEF_Low": [self._base] * 24,
            "CEF_High": [self._base + 100] * 24,
        })


class _FailingForecaster:
    def forecast_24h(self, region: str | None = None):
        raise RuntimeError("model not loaded")


def test_forecast_provider_returns_real_ci():
    """ForecastCIProvider 取真实预测 CI（非查表常量）。"""
    from ev_charging.recsys.ci_forecast import ForecastCIProvider

    p = ForecastCIProvider(_MockForecaster(base_ci=200.0))
    reading = p.get_ci(3, "shanghai_public")
    assert reading.ci_g_kwh == 200.0 + 3 * 5
    # period / green_ratio 由 TariffBased 兜底（forecast_24h 未输出）
    assert reading.period in {"valley", "flat", "peak"}
    assert 0.0 <= reading.green_ratio <= 1.0


def test_forecast_provider_caches_within_instance():
    """同 region 多次调用只触发一次 forecast_24h。"""
    from ev_charging.recsys.ci_forecast import ForecastCIProvider

    f = _MockForecaster()
    n_calls = {"n": 0}
    orig = f.forecast_24h

    def wrapped(region=None):
        n_calls["n"] += 1
        return orig(region)

    f.forecast_24h = wrapped
    p = ForecastCIProvider(f)
    for h in range(24):
        p.get_ci(h)
    assert n_calls["n"] == 1


def test_forecast_provider_falls_back_on_failure():
    """预测器异常 → 回退查表，不抛错。"""
    from ev_charging.recsys.ci_forecast import ForecastCIProvider, TariffBasedCIProvider

    p = ForecastCIProvider(_FailingForecaster())
    fallback = TariffBasedCIProvider().get_ci(10, "shanghai_public")
    reading = p.get_ci(10, "shanghai_public")
    assert reading.ci_g_kwh == fallback.ci_g_kwh
    assert reading.green_ratio == fallback.green_ratio


def test_forecast_provider_short_series_falls_back():
    """预测序列 < 24 点 → 回退查表。"""
    from ev_charging.recsys.ci_forecast import ForecastCIProvider, TariffBasedCIProvider

    class _Short:
        def forecast_24h(self, region=None):
            return pd.DataFrame({"CEF_Gen_g_kWh": [300.0] * 5})

    p = ForecastCIProvider(_Short())
    # 取一个 flat 时段小时（06–07 / 12 / 16–17 / 22），fallback CI=350
    fallback = TariffBasedCIProvider().get_ci(12, "shanghai_public")
    assert fallback.period == "flat"
    reading = p.get_ci(12, "shanghai_public")
    assert reading.ci_g_kwh == 350.0
