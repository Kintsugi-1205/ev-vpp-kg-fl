"""Leakage-safe lead-matched Elexon BMRS features (WINDFOR, NDF).

For an origin T0 predicting target T0+h, the only legitimate Elexon forecast
value is the one from the latest issue whose ``publishTime <= T0`` for the
target period T0+h. This mirrors the methodology already validated for the
old v23 pipeline in ``forecast/v23/archive/_elexon_experiment.py`` (WINDFOR
national wind generation forecast, MW; NDF national demand forecast, MW),
generalized here into a reusable component for the new forward-forecast
scheme.
"""

from __future__ import annotations

import glob
import logging
from pathlib import Path

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def _epoch(ts) -> np.ndarray:
    return (pd.to_datetime(pd.Series(ts), utc=True).astype("int64") // 10**9).to_numpy()


def _build_issue_map(df: pd.DataFrame, target_col: str, value_col: str, hourly: bool) -> dict:
    """dict: target_epoch -> (sorted publish_epoch array, value array)."""
    t = pd.to_datetime(df[target_col], utc=True)
    if hourly:
        t = t.dt.floor("h")
    tgt = (t.astype("int64") // 10**9).to_numpy()
    pub = (pd.to_datetime(df["publishTime"], utc=True).astype("int64") // 10**9).to_numpy()
    val = df[value_col].to_numpy(float)
    order = np.lexsort((pub, tgt))
    tgt, pub, val = tgt[order], pub[order], val[order]
    out: dict = {}
    bounds = np.where(np.diff(tgt) != 0)[0] + 1
    for grp in np.split(np.arange(len(tgt)), bounds):
        if grp.size:
            out[int(tgt[grp[0]])] = (pub[grp], val[grp])
    return out


def _leadmatched_column(grid_epoch: np.ndarray, target_key_epoch: np.ndarray, issues: dict, h_steps: int) -> np.ndarray:
    """value(target ts[i+h], latest publishTime <= ts[i]) for every row i."""
    n = len(grid_epoch)
    tk = pd.Series(target_key_epoch).shift(-h_steps).to_numpy()
    out = np.full(n, np.nan)
    for i in range(n):
        k = tk[i]
        if not np.isfinite(k):
            continue
        ent = issues.get(int(k))
        if ent is None:
            continue
        pubs, vals = ent
        j = np.searchsorted(pubs, grid_epoch[i], side="right") - 1
        if j >= 0:
            out[i] = vals[j]
    return out


class ElexonLeadMatcher:
    """Computes leakage-safe lead-matched WINDFOR/NDF columns for any horizon."""

    def __init__(self, windfor_df: pd.DataFrame, ndf_df: pd.DataFrame):
        if "boundary" in ndf_df.columns:
            ndf_df = ndf_df[ndf_df["boundary"] == "N"]
        self._wf_issues = _build_issue_map(windfor_df, "startTime", "generation", hourly=True)
        self._nd_issues = _build_issue_map(ndf_df, "startTime", "demand", hourly=False)

    def windfor_column(self, timestamps, horizon_steps: int) -> np.ndarray:
        grid_epoch = _epoch(timestamps)
        hour_key = _epoch(pd.to_datetime(pd.Series(timestamps), utc=True).dt.floor("h"))
        return _leadmatched_column(grid_epoch, hour_key, self._wf_issues, horizon_steps)

    def ndf_column(self, timestamps, horizon_steps: int) -> np.ndarray:
        grid_epoch = _epoch(timestamps)
        return _leadmatched_column(grid_epoch, grid_epoch, self._nd_issues, horizon_steps)

    @classmethod
    def from_data_dir(cls, data_dir: Path) -> "ElexonLeadMatcher | None":
        wf_files = sorted(glob.glob(str(data_dir / "elexon_WINDFOR_*.csv")))
        nd_files = sorted(glob.glob(str(data_dir / "elexon_NDF_*.csv")))
        if not wf_files or not nd_files:
            logger.warning("Elexon WINDFOR/NDF CSVs not found under %s; skipping Elexon features", data_dir)
            return None
        wf = pd.concat([pd.read_csv(f) for f in wf_files], ignore_index=True)
        wf = wf.drop_duplicates(subset=["publishTime", "startTime"], keep="first")
        nd = pd.concat([pd.read_csv(f) for f in nd_files], ignore_index=True)
        nd = nd.drop_duplicates(subset=["publishTime", "startTime"], keep="first")
        logger.info("Loaded Elexon WINDFOR (%d rows) and NDF (%d rows)", len(wf), len(nd))
        return cls(wf, nd)
