from __future__ import annotations

import numpy as np
import pandas as pd

from carbon_trust.engine.elexon_features import ElexonLeadMatcher


def _synthetic_windfor() -> pd.DataFrame:
    return pd.DataFrame({
        "publishTime": ["2024-01-01T00:00:00Z", "2024-01-01T02:00:00Z"],
        "startTime": ["2024-01-01T04:00:00Z", "2024-01-01T04:00:00Z"],
        "generation": [1000.0, 9999.0],
    })


def _synthetic_ndf() -> pd.DataFrame:
    return pd.DataFrame({
        "publishTime": ["2024-01-01T00:00:00Z", "2024-01-01T02:00:00Z"],
        "startTime": ["2024-01-01T04:00:00Z", "2024-01-01T04:00:00Z"],
        "demand": [20000.0, 88888.0],
        "boundary": ["N", "N"],
    })


def _grid() -> pd.Series:
    # 00:00 .. 05:30 in 30-min steps (12 rows); the lead-match shift trick is
    # positional over this evenly-spaced grid, so single-row inputs don't work.
    return pd.Series(pd.date_range("2024-01-01T00:00:00Z", periods=12, freq="30min", tz="UTC"))


def test_leadmatch_ignores_issues_published_after_origin():
    """Origin at 01:30 (idx 3) predates the 02:00 issue; only the 00:00 issue may be used for target 04:00 (idx 8)."""
    matcher = ElexonLeadMatcher(_synthetic_windfor(), _synthetic_ndf())
    grid = _grid()

    wf_val = matcher.windfor_column(grid, horizon_steps=5)
    nd_val = matcher.ndf_column(grid, horizon_steps=5)

    assert np.isclose(wf_val[3], 1000.0)
    assert np.isclose(nd_val[3], 20000.0)


def test_leadmatch_advances_to_newer_issue_once_published():
    """Origin at 02:00 (idx 4) coincides with the newer issue's publishTime, so it becomes eligible for target 04:00 (idx 8)."""
    matcher = ElexonLeadMatcher(_synthetic_windfor(), _synthetic_ndf())
    grid = _grid()

    wf_val = matcher.windfor_column(grid, horizon_steps=4)
    nd_val = matcher.ndf_column(grid, horizon_steps=4)

    assert np.isclose(wf_val[4], 9999.0)
    assert np.isclose(nd_val[4], 88888.0)


def test_leadmatch_nan_when_no_issue_covers_target():
    """Target 05:00 (idx 10) has no issue in the synthetic history at all -> NaN, regardless of origin."""
    matcher = ElexonLeadMatcher(_synthetic_windfor(), _synthetic_ndf())
    grid = _grid()

    wf_val = matcher.windfor_column(grid, horizon_steps=8)  # origin idx 2 (01:00) -> target idx 10 (05:00)
    assert np.isnan(wf_val[2])
