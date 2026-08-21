# Engine package — physical models for LCA calculation
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from carbon_trust.engine.physical_models import (
    temperature_adjusted_r,
    soc_adjusted_r,
    dynamic_grid_loss,
    circular_smooth,
    get_charger_efficiency,
    compute_battery_loss,
    compute_bms_cooling_loss,
    compute_grid_demand,
    compute_amortized_mfg,
)
from carbon_trust.engine.uk_mef import estimate_uk_mef
from carbon_trust.engine.uk_carbon_signal import UKCarbonSignalConfig, UKCarbonSignalProvider
from carbon_trust.engine.session_allocator import (
    SessionAllocationConfig,
    split_session_into_periods,
    allocate_session_energy,
    allocate_sessions_to_periods,
)
from carbon_trust.engine.uk_lca_windowed import UKLCAEngine, UKEpisodeResult
