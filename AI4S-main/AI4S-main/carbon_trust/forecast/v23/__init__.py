"""v23: Multi-output single model for 7-day carbon intensity forecasting.

One model predicts all horizons (0.5h~168h, 336 points) simultaneously.

Public API:
    from carbon_trust.forecast.v23 import run_one, run_all_origins, ShortTermCIForecaster

    result = run_one("2024-12-24")
    # result["point"]  — 336-step point forecast
    # result["q10"]    — 10th percentile
    # result["q90"]    — 90th percentile

    # Use as CIProvider for recsys
    from carbon_trust.forecast.v23 import ShortTermCIForecaster
    from recsys.ci_forecast import set_provider
    set_provider(ShortTermCIForecaster(T0_str="2024-12-24"))
"""

from typing import Optional
from carbon_trust.forecast.v23.forecast_7day_v3 import run_one, run_all_origins


class ShortTermCIForecaster:
    """CIProvider implementation using v23 short-term forecast model.

    Wraps the v23 forecast model to provide CI readings for the recsys
    recommendation engine. Implements the CIProvider Protocol from
    recsys.ci_forecast.

    Usage:
        from carbon_trust.forecast.v23 import ShortTermCIForecaster
        from recsys.ci_forecast import set_provider

        provider = ShortTermCIForecaster(T0_str="2024-12-24")
        set_provider(provider)

    Note:
        This forecaster uses a fixed T0 (forecast origin time). For production
        use, consider updating T0 periodically or using a rolling window.
    """

    def __init__(self, T0_str: str, region: str = "national"):
        """Initialize with forecast origin time.

        Args:
            T0_str: Forecast origin time in "YYYY-MM-DD" or "YYYY-MM-DD HH:MM:SS" format
            region: Grid region (default: "national")
        """
        self.T0_str = T0_str
        self.region = region
        self._forecast_cache: Optional[dict] = None

    def _load_forecast(self) -> "np.ndarray":
        """Load and cache point forecast array (336 steps, 30-min resolution)."""
        if self._forecast_cache is None:
            import numpy as np
            pred, q10, q90, actual, neso_f, tstamp = run_one(
                self.T0_str, do_leakcheck=False, fit_quantile=False
            )
            self._forecast_cache = pred
        return self._forecast_cache

    def get_ci(self, hour: int, region: str) -> "CIReading":
        """Get CI reading for a specific hour.

        Args:
            hour: Hour of day (0-23)
            region: Grid region (ignored, uses UK national grid model)

        Returns:
            CIReading with v23-forecasted CI and estimated green ratio
        """
        from ev_charging.recsys.ci_forecast import CIReading
        from ev_charging.recsys.tariff import TariffModel

        point_forecast = self._load_forecast()

        # 30-min steps: hour h covers steps h*2 and h*2+1; use first step
        step_idx = min(hour * 2, len(point_forecast) - 1)
        ci_g_kwh = float(point_forecast[step_idx])

        tariff = TariffModel()
        period = tariff.get_period(hour, region)

        # Green ratio heuristic: lower CI → higher renewables share
        if ci_g_kwh < 200:
            green_ratio = 0.85
        elif ci_g_kwh < 400:
            green_ratio = 0.45
        else:
            green_ratio = 0.20

        return CIReading(
            hour=hour,
            region=region,
            period=period.name,
            ci_g_kwh=ci_g_kwh,
            green_ratio=green_ratio,
        )


__all__ = ["run_one", "run_all_origins", "ShortTermCIForecaster"]
