from __future__ import annotations

from typing import Optional

import pandas as pd

UK_AVG_CI = 154.0
UK_GAS_LIFECYCLE_CEF = 460.0


def estimate_uk_mef(ci_gen: float, row: Optional[pd.Series] = None) -> float:
    """Estimate marginal emission factor for the UK grid.

    Preserves the heuristic previously embedded in scripts/run_uk_lca.py.
    """
    if ci_gen > UK_AVG_CI:
        ratio = min(1.0, (ci_gen - UK_AVG_CI) / (UK_GAS_LIFECYCLE_CEF - UK_AVG_CI + 1.0))
        mef = UK_GAS_LIFECYCLE_CEF * (0.7 + 0.3 * ratio)
    else:
        mef = max(30.0, ci_gen * 1.3)
    return mef
