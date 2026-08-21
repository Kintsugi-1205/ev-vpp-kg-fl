"""ev_charging.recsys.rl.training_service 单元测试。"""
from __future__ import annotations

import pandas as pd
import pytest

from ev_charging.recsys.rl.training_service import (
    RlTrainingError,
    RlTrainingService,
    SimpleChargingEnv,
)


def _make_sessions(n: int = 6) -> pd.DataFrame:
    return pd.DataFrame({
        "Start": pd.date_range("2024-08-01", periods=n, freq="3h", tz="UTC"),
        "Duration": [1.0] * n,
        "Consumed(kWh)": [20.0] * n,
    })


def _make_ci() -> pd.DataFrame:
    idx = pd.date_range("2024-08-01", periods=48, freq="30min", tz="UTC")
    return pd.DataFrame({"timestamp": idx, "intensity_actual": [200.0] * 24 + [80.0] * 24})


def test_env_reset_and_step() -> None:
    env = SimpleChargingEnv(_make_sessions(), _make_ci())
    state = env.reset()
    assert state is not None and state.shape == (3,)
    next_state, reward, done, info = env.step(0)
    assert next_state is not None
    assert isinstance(reward, float)
    assert isinstance(done, bool)
    assert "baseline_co2" in info


def test_training_improves_over_baseline(tmp_path) -> None:
    service = RlTrainingService(
        _make_sessions(), _make_ci(), tmp_path,
        n_episodes=20, n_seeds=2,
    )
    result = service.run()
    assert result.improvement_pct > 0
    assert result.n_episodes == 20
    assert result.n_seeds == 2


def test_empty_sessions_raises(tmp_path) -> None:
    with pytest.raises(RlTrainingError):
        RlTrainingService(pd.DataFrame(), _make_ci(), tmp_path)


def test_result_status_logic(tmp_path) -> None:
    service = RlTrainingService(_make_sessions(), _make_ci(), tmp_path, n_episodes=5, n_seeds=1)
    result = service.run()
    assert result.status in ("PASS", "FAIL")
