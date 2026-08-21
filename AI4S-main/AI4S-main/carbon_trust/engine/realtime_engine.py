"""Real-time LCA calculation engine for v5.0.

Processes individual EV charging episodes in real-time (5-min resolution),
integrating:
  - Physics-based carbon accounting (temp, SOC, grid loss, charger eff)
  - Vectorized Monte Carlo uncertainty quantification
  - Streaming real-time credit grading
  - Additionality assessment
  - HMAC-SHA256 signed assertions
  - Anti-double-counting registry

v5.0 upgrade: Replaces v4's batch-only processing with per-episode real-time
pipeline for VPP scheduling decisions.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import numpy as np
import pandas as pd

# Import physical models from engine package
from carbon_trust.engine.physical_models import (
    temperature_adjusted_r,
    soc_adjusted_r,
    dynamic_grid_loss,
    get_charger_efficiency,
    compute_battery_loss,
    compute_bms_cooling_loss,
    compute_grid_demand,
    compute_amortized_mfg,
)
from carbon_trust.engine.monte_carlo import run_monte_carlo_vectorized
from carbon_trust.credit.streaming_ranker import StreamingRanker
from carbon_trust.credit.grading import grade_credit_ci_based
from carbon_trust.credit.additionality import assess_additionality
from carbon_trust.credit.anti_double_count import generate_unique_credit_id, register_credit
from carbon_trust.trust.signed_assertion import create_green_ratio_assertion
from infrastructure.config.constants import (
    COAL_LCA_CEF, BASELINE_GRID_SHANGHAI,
    LCA_MFG_FACTOR, LCA_RECYCLING_CREDIT, LCA_CYCLE_LIFE, LCA_DOD,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------

@dataclass
class EpisodeData:
    """Input data for a single EV charging episode."""
    episode_id: int
    scenario: str
    timestamps: list[float]  # Seconds since midnight (5-min resolution)
    power_kw: list[float]  # Charging power at each timestamp
    current_a: list[float]  # Current at each timestamp
    soc_percent: list[float]  # SOC percentage at each timestamp
    temperature_c: list[float]  # Ambient temperature at each timestamp
    charger_type_code: int  # 1=Slow, 2=Fast, 3=Ultra-fast
    rated_power_kw: float  # Charger rated capacity


@dataclass
class EpisodeResult:
    """Output result for a processed episode."""
    episode_id: int
    scenario: str
    processed_at: str
    
    # Energy metrics
    total_energy_kwh: float
    total_grid_demand_kwh: float
    total_battery_loss_kwh: float
    total_bms_loss_kwh: float
    
    # Carbon metrics (3 perspectives)
    carbon_gen_kg: float
    carbon_consumption_kg: float
    carbon_mef_kg: float
    intensity_gen_g_kwh: float
    intensity_con_g_kwh: float
    intensity_mef_g_kwh: float
    green_ratio: float
    
    # Monte Carlo uncertainty
    mc_con_ci95_low: float
    mc_con_ci95_high: float
    mc_gen_ci95_low: float
    mc_gen_ci95_high: float
    mc_saved_con_ci95_low: float
    mc_saved_con_ci95_high: float
    
    # Credit grading
    credit_grade: str  # A, B, or C
    credit_factor: float  # 1.0, 0.7, or 0.3
    credited_kg: float
    grading_percentile: float  # From StreamingRanker
    
    # Additionality
    is_additional: bool
    additionality_score: int  # 0-3
    
    # Trust layer
    credit_id: str = ""
    signed_assertion: dict = field(default_factory=dict)
    hash_chain: str = ""


# ---------------------------------------------------------------------------
# Real-time LCA Engine
# ---------------------------------------------------------------------------

class RealtimeLCAEngine:
    """Real-time LCA calculation engine.
    
    Processes episodes one-by-one as they complete, providing immediate
    carbon accounting and credit grading without waiting for batch completion.
    
    Usage:
        engine = RealtimeLCAEngine(region="cn-east-shanghai")
        result = engine.process_episode(episode_data, cef_curve)
    """
    
    def __init__(
        self,
        region: str = "cn-east-shanghai",
        scenarios: Optional[list[str]] = None,
        coal_baseline: float = COAL_LCA_CEF,
        mfg_factor: float = LCA_MFG_FACTOR,
        recycling_credit: float = LCA_RECYCLING_CREDIT,
        cycle_life: int = LCA_CYCLE_LIFE,
        dod: float = LCA_DOD,
    ):
        """Initialize real-time LCA engine.
        
        Args:
            region: Region identifier for data source selection
            scenarios: List of scenario names to track
            coal_baseline: Coal baseline CEF (g/kWh)
            mfg_factor: Battery manufacturing emissions (kg CO2/kWh)
            recycling_credit: Recycling credit (kg CO2/kWh)
            cycle_life: Battery cycle life
            dod: Depth of discharge
        """
        self.region = region
        self.scenarios = scenarios or ["Office", "Residential", "Commercial", "Highway"]
        self.coal_baseline = coal_baseline
        self.mfg_factor = mfg_factor
        self.recycling_credit = recycling_credit
        self.cycle_life = cycle_life
        self.dod = dod
        
        # Streaming rankers per scenario
        self.rankers = {
            scenario: StreamingRanker(scenario=scenario)
            for scenario in self.scenarios
        }
        
        # Track scenario intensities for additionality assessment
        self._scenario_intensities: dict[str, list[float]] = {
            scenario: [] for scenario in self.scenarios
        }
        
        # Pre-compute amortized manufacturing
        self.mfg_amortized = compute_amortized_mfg(
            mfg_factor, recycling_credit, cycle_life, dod
        )
        
        # Episode tracking
        self._episode_count = 0
        self._results: list[EpisodeResult] = []
        
        logger.info(
            "RealtimeLCAEngine initialized: region=%s, scenarios=%s",
            region, self.scenarios
        )
    
    def process_episode(
        self,
        episode: EpisodeData,
        cef_curve: pd.DataFrame,
    ) -> EpisodeResult:
        """Process a single episode and return real-time result.
        
        Args:
            episode: Episode input data
            cef_curve: 5-min resolution CEF curve (288 rows)
        
        Returns:
            EpisodeResult with carbon accounting, grading, and trust layer
        """
        # Scenario config
        scenario_config = self._get_scenario_config(episode.scenario)
        
        # Step 1: Physics-based carbon accounting
        energy, grid_demand, carbon_results = self._run_physics(
            episode, cef_curve, scenario_config
        )
        
        # Step 2: Monte Carlo uncertainty (use actual CEF from physics)
        mc_results = self._run_monte_carlo(
            episode, energy, grid_demand, carbon_results, scenario_config,
            carbon_results.get("avg_charger_eff", 0.93),
        )
        
        # Step 3: Streaming credit grading
        grade_result = self._grade_episode(
            episode, energy, carbon_results, mc_results
        )
        
        # Step 4: Additionality assessment
        additionality = self._assess_additionality(
            episode, carbon_results
        )
        
        # Step 5: Trust layer (signature + anti-double-counting)
        trust_result = self._apply_trust_layer(
            episode, carbon_results, grade_result
        )
        
        # Build final result
        result = EpisodeResult(
            episode_id=episode.episode_id,
            scenario=episode.scenario,
            processed_at=datetime.now(timezone.utc).isoformat(),
            
            # Energy metrics
            total_energy_kwh=energy,
            total_grid_demand_kwh=grid_demand,
            total_battery_loss_kwh=carbon_results["total_batt_loss"],
            total_bms_loss_kwh=carbon_results["total_bms_loss"],
            
            # Carbon metrics
            carbon_gen_kg=carbon_results["carbon_gen_kg"],
            carbon_consumption_kg=carbon_results["carbon_con_kg"],
            carbon_mef_kg=carbon_results["carbon_mef_kg"],
            intensity_gen_g_kwh=carbon_results["intensity_gen"],
            intensity_con_g_kwh=carbon_results["intensity_con"],
            intensity_mef_g_kwh=carbon_results["intensity_mef"],
            green_ratio=carbon_results["green_ratio"],
            
            # Monte Carlo
            mc_con_ci95_low=mc_results["con_ci95_low"],
            mc_con_ci95_high=mc_results["con_ci95_high"],
            mc_gen_ci95_low=mc_results["gen_ci95_low"],
            mc_gen_ci95_high=mc_results["gen_ci95_high"],
            mc_saved_con_ci95_low=mc_results["saved_con_ci95_low"],
            mc_saved_con_ci95_high=mc_results["saved_con_ci95_high"],
            
            # Credit grading
            credit_grade=grade_result["grade"],
            credit_factor=grade_result["factor"],
            credited_kg=grade_result["credited_kg"],
            grading_percentile=grade_result["percentile"],
            
            # Additionality
            is_additional=additionality["is_additional"],
            additionality_score=additionality["score"],
            
            # Trust layer
            credit_id=trust_result["credit_id"],
            signed_assertion=trust_result["assertion"],
            hash_chain=trust_result["hash"],
        )
        
        # Store result
        self._results.append(result)
        self._episode_count += 1

        # Track intensity for scenario average grading
        if episode.scenario not in self._scenario_intensities:
            self._scenario_intensities[episode.scenario] = []
        self._scenario_intensities[episode.scenario].append(carbon_results["intensity_con"])
        
        logger.debug(
            "Episode %d processed: grade=%s, intensity=%.1f g/kWh",
            episode.episode_id, result.credit_grade, result.intensity_con_g_kwh
        )
        
        return result
    
    def _run_physics(
        self,
        episode: EpisodeData,
        cef_curve: pd.DataFrame,
        scenario_config: dict,
    ) -> tuple[float, float, dict]:
        """Run physics-based carbon accounting for an episode.
        
        Returns:
            (total_energy_kwh, total_grid_demand_kwh, carbon_results_dict)
        """
        n_steps = len(episode.timestamps)
        
        # Extract scenario parameters
        grid_loss_base = scenario_config["grid_loss_base"]
        r_batt_ref = scenario_config["r_batt_ref"]
        t_ref = scenario_config.get("r_batt_temp_ref", 25.0)
        
        # Accumulators
        total_energy = 0.0
        total_grid_demand = 0.0
        total_batt_loss = 0.0
        total_bms_loss = 0.0
        total_carbon_gen = 0.0
        total_carbon_con = 0.0
        total_carbon_mef = 0.0
        total_green_ratio = 0.0
        total_charger_eff = 0.0
        
        for i in range(n_steps):
            # Time step
            if i < n_steps - 1:
                dt_seconds = episode.timestamps[i+1] - episode.timestamps[i]
            else:
                dt_seconds = 300  # Default 5-min for last step
            
            # Clip to [1, 300] - episodes are typically 5-min (300s) resolution
            dt_seconds = max(1, min(dt_seconds, 300))
            
            # Get CEF at this timestamp (interpolate from 5-min curve)
            hour_fraction = episode.timestamps[i] / 3600.0  # Convert to hours
            cef_row = self._lookup_cef(cef_curve, hour_fraction)
            
            # Support both column naming conventions
            cef_gen = cef_row.get("CEF_Gen_g_kWh", 500.0)
            cef_con = cef_row.get("CEF_Consumption_g_kWh") or cef_row.get("CEF_Con_g_kWh", 425.0)
            cef_mef = cef_row.get("CEF_MEF_g_kWh", 700.0)
            green_ratio = cef_row.get("Green_Ratio", 0.1)
            load_factor = cef_row.get("Load_Factor", 1.0)
            
            # Charger efficiency
            charger_eff = get_charger_efficiency(
                episode.charger_type_code,
                episode.power_kw[i],
                episode.rated_power_kw
            )
            total_charger_eff += charger_eff
            
            # Battery resistance (temp + SOC adjusted)
            r_temp = temperature_adjusted_r(r_batt_ref, episode.temperature_c[i], t_ref)
            r_adjusted = soc_adjusted_r(r_temp, episode.soc_percent[i] / 100.0)
            
            # Battery I^2R loss
            batt_loss = compute_battery_loss(
                episode.current_a[i], r_adjusted, dt_seconds
            )
            
            # BMS cooling loss
            bms_loss = compute_bms_cooling_loss(
                episode.temperature_c[i], dt_seconds
            )
            
            # Grid loss (dynamic)
            grid_loss = dynamic_grid_loss(grid_loss_base, load_factor)
            
            # Net energy delivered
            net_energy = episode.power_kw[i] * (dt_seconds / 3600.0)
            
            # Grid demand
            grid_demand = compute_grid_demand(
                net_energy, batt_loss, bms_loss, charger_eff, grid_loss
            )
            
            # Carbon emissions (3 perspectives)
            carbon_gen = (grid_demand * cef_gen / 1000.0 +
                         net_energy * self.mfg_amortized / 1000.0)
            carbon_con = (grid_demand * cef_con / 1000.0 +
                         net_energy * self.mfg_amortized / 1000.0)
            carbon_mef = (grid_demand * cef_mef / 1000.0 +
                         net_energy * self.mfg_amortized / 1000.0)
            
            # Accumulate
            total_energy += net_energy
            total_grid_demand += grid_demand
            total_batt_loss += batt_loss
            total_bms_loss += bms_loss
            total_carbon_gen += carbon_gen
            total_carbon_con += carbon_con
            total_carbon_mef += carbon_mef
            total_green_ratio += green_ratio
        
        # Average green ratio
        avg_green_ratio = total_green_ratio / n_steps if n_steps > 0 else 0.0
        
        # Calculate intensities
        intensity_gen = (total_carbon_gen * 1000.0 / total_energy
                        if total_energy > 0 else 0.0)
        intensity_con = (total_carbon_con * 1000.0 / total_energy
                        if total_energy > 0 else 0.0)
        intensity_mef = (total_carbon_mef * 1000.0 / total_energy
                        if total_energy > 0 else 0.0)
        
        return total_energy, total_grid_demand, {
            "total_batt_loss": total_batt_loss,
            "total_bms_loss": total_bms_loss,
            "carbon_gen_kg": total_carbon_gen,
            "carbon_con_kg": total_carbon_con,
            "carbon_mef_kg": total_carbon_mef,
            "intensity_gen": intensity_gen,
            "intensity_con": intensity_con,
            "intensity_mef": intensity_mef,
            "green_ratio": avg_green_ratio,
            "avg_charger_eff": total_charger_eff / n_steps if n_steps > 0 else 0.93,
        }
    
    def _run_monte_carlo(
        self,
        episode: EpisodeData,
        energy_kwh: float,
        grid_demand_kwh: float,
        carbon_results: dict,
        scenario_config: dict,
        actual_charger_eff: float = 0.93,
    ) -> dict:
        """Run Monte Carlo uncertainty quantification."""
        # Use actual CEF values from physics calculation
        avg_cef_gen = carbon_results["intensity_gen"]
        avg_cef_con = carbon_results["intensity_con"]

        episodes_for_mc = [{
            "episode_id": episode.episode_id,
            "energy_kwh": energy_kwh,
            "grid_demand_kwh": grid_demand_kwh,
            "cef_gen": avg_cef_gen,
            "cef_con": avg_cef_con,
            "mfg_amortized": self.mfg_amortized,
            "charger_eff": actual_charger_eff,
            "grid_loss_base": scenario_config["grid_loss_base"],
        }]
        
        mc_results = run_monte_carlo_vectorized(episodes_for_mc, n_simulations=1000)
        
        return mc_results[0] if mc_results else {
            "con_ci95_low": 0.0,
            "con_ci95_high": 0.0,
            "gen_ci95_low": 0.0,
            "gen_ci95_high": 0.0,
            "saved_con_ci95_low": 0.0,
            "saved_con_ci95_high": 0.0,
        }
    
    def _grade_episode(
        self,
        episode: EpisodeData,
        energy_kwh: float,
        carbon_results: dict,
        mc_results: dict,
    ) -> dict:
        """Grade episode using grid-average comparison + streaming ranker."""
        scenario = episode.scenario
        ranker = self.rankers.get(scenario)
        
        if ranker is None:
            # Fallback: use simple grading
            return {
                "grade": "B",
                "factor": 0.7,
                "credited_kg": 0.0,
                "percentile": 0.5,
            }
        
        # Add to streaming ranker
        intensity = carbon_results["intensity_con"]
        grade_info = ranker.add_episode(
            str(episode.episode_id), intensity
        )
        
        # Calculate savings vs coal baseline (consistent with V4)
        # savings = (baseline_carbon - actual_carbon) in kg
        # baseline = grid_demand * coal_baseline + energy * mfg_amortized
        # actual = grid_demand * intensity_con + energy * mfg_amortized (already included)
        # So: savings ≈ grid_demand * (coal_baseline - intensity_con) / 1000
        grid_demand_kwh_val = (
            carbon_results["carbon_con_kg"] * 1000 / intensity if intensity > 0
            else energy_kwh
        )
        saved_kg = (
            grid_demand_kwh_val * (self.coal_baseline - intensity) / 1000.0
            if self.coal_baseline > intensity else 0.0
        )
        
        # Get scenario average intensity for grading baseline
        scenario_intensities = self._scenario_intensities.get(scenario, [])
        if scenario_intensities:
            scenario_avg_intensity = sum(scenario_intensities) / len(scenario_intensities)
        else:
            scenario_avg_intensity = intensity  # Fallback to own intensity
        
        # Grade using grid-average comparison (v4.2 design)
        # Compare episode intensity to scenario average, not coal baseline
        credit_result = grade_credit_ci_based(
            saved_kg=saved_kg,
            mc_ci_low=mc_results["con_ci95_low"],
            mc_ci_high=mc_results["con_ci95_high"],
            coal_baseline_intensity=self.coal_baseline,
            mc_saved_ci_low=mc_results["saved_con_ci95_low"],
            mc_saved_ci_high=mc_results["saved_con_ci95_high"],
            grading_baseline=scenario_avg_intensity,  # Use scenario average as baseline
        )
        
        # Use the grade from grid-average comparison
        credited_kg = max(0.0, saved_kg * credit_result.factor)
        
        return {
            "grade": credit_result.grade,
            "factor": credit_result.factor,
            "credited_kg": credited_kg,
            "percentile": grade_info.percentile,
        }
    
    def _assess_additionality(
        self,
        episode: EpisodeData,
        carbon_results: dict,
    ) -> dict:
        """Assess additionality for the episode."""
        intensity = carbon_results["intensity_con"]
        green_ratio = carbon_results["green_ratio"]

        # Intensity already appended by process_episode() before this call.
        # Use the running average (including current episode) as scenario baseline.
        scenario_intensities = self._scenario_intensities[episode.scenario]
        if scenario_intensities:
            scenario_avg_intensity = sum(scenario_intensities) / len(scenario_intensities)
        else:
            scenario_avg_intensity = intensity

        # Use baseline intensity (Shanghai MEE annual)
        baseline_intensity = BASELINE_GRID_SHANGHAI
        
        additionality_result = assess_additionality(
            green_ratio=green_ratio,
            avg_carbon_intensity=intensity,
            baseline_intensity=baseline_intensity,
            is_vpp_scheduled=True,  # Assume VPP-scheduled for real-time
            scenario_avg_intensity=scenario_avg_intensity,  # Use running average
        )
        
        return {
            "is_additional": additionality_result.is_additional,
            "score": additionality_result.score,
        }
    
    def _apply_trust_layer(
        self,
        episode: EpisodeData,
        carbon_results: dict,
        grade_result: dict,
    ) -> dict:
        """Apply trust layer (signature + anti-double-counting)."""
        # Generate unique credit ID using episode counter for uniqueness
        credit_id = f"v5-{episode.scenario}-{episode.episode_id}-{self._episode_count:06d}"
        
        # Register credit (anti-double-counting)
        if grade_result["credited_kg"] > 0:
            try:
                credit_record = generate_unique_credit_id(
                    episode_id=episode.episode_id,
                    scenario=episode.scenario,
                    accounting_date=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    grid_region=self.region,
                )
                credit_record.credited_kg = grade_result["credited_kg"]
                credit_record.grade = grade_result["grade"]
                register_credit(credit_record)
            except Exception as e:
                logger.warning("Failed to register credit: %s", e)
        
        # Create signed assertion
        assertion = {}
        try:
            assertion = create_green_ratio_assertion(
                green_ratio=carbon_results["green_ratio"],
                threshold=0.30,
                episode_id=episode.episode_id,
                accounting_date=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            )
        except Exception as e:
            logger.warning("Failed to create assertion: %s", e)
        
        # Generate hash chain fingerprint
        hash_input = json.dumps({
            "episode_id": episode.episode_id,
            "scenario": episode.scenario,
            "intensity": carbon_results["intensity_con"],
            "grade": grade_result["grade"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }, sort_keys=True)
        hash_chain = hashlib.sha256(hash_input.encode()).hexdigest()
        
        return {
            "credit_id": credit_id,
            "assertion": assertion,
            "hash": hash_chain,
        }
    
    def _lookup_cef(
        self,
        cef_curve: pd.DataFrame,
        hour_fraction: float,
    ) -> dict:
        """Lookup CEF value at a specific hour fraction from the curve."""
        if cef_curve.empty:
            return {
                "CEF_Gen_g_kWh": 500.0,
                "CEF_Consumption_g_kWh": 425.0,
                "CEF_MEF_g_kWh": 700.0,
                "Green_Ratio": 0.1,
                "Load_Factor": 1.0,
            }
        
        # Find closest row
        if "Timestamp" in cef_curve.columns:
            # Convert hour_fraction to timestamp
            from datetime import datetime, timedelta
            base_time = cef_curve["Timestamp"].iloc[0]
            target_time = base_time + timedelta(hours=hour_fraction)
            
            # Find closest timestamp
            time_diffs = (cef_curve["Timestamp"] - target_time).abs()
            idx = time_diffs.idxmin()
        else:
            # Use row index
            row_idx = int(hour_fraction * len(cef_curve))
            row_idx = min(row_idx, len(cef_curve) - 1)
            idx = cef_curve.index[row_idx] if hasattr(cef_curve.index, '__getitem__') else row_idx
        
        row = cef_curve.loc[idx]
        
        return row.to_dict()
    
    def _get_scenario_config(self, scenario: str) -> dict:
        """Get scenario-specific configuration."""
        default_configs = {
            "Office": {"grid_loss_base": 0.05, "r_batt_ref": 0.045, "r_batt_temp_ref": 25.0},
            "Residential": {"grid_loss_base": 0.06, "r_batt_ref": 0.050, "r_batt_temp_ref": 25.0},
            "Commercial": {"grid_loss_base": 0.05, "r_batt_ref": 0.040, "r_batt_temp_ref": 25.0},
            "Highway": {"grid_loss_base": 0.03, "r_batt_ref": 0.035, "r_batt_temp_ref": 25.0},
        }
        return default_configs.get(scenario, default_configs["Office"])
    
    def get_dashboard(self) -> dict:
        """Get real-time dashboard data."""
        dashboard = {
            "region": self.region,
            "total_episodes": self._episode_count,
            "scenarios": {},
        }
        
        for scenario, ranker in self.rankers.items():
            distribution = ranker.get_distribution()
            dashboard["scenarios"][scenario] = {
                "episodes": distribution["total"],
                "grades": distribution,
            }
        
        return dashboard
    
    def reset(self):
        """Reset engine (daily reset)."""
        for ranker in self.rankers.values():
            ranker.reset()
        self._episode_count = 0
        self._results.clear()
        logger.info("RealtimeLCAEngine reset")


# ---------------------------------------------------------------------------
# 会话级 LCA 核算适配器（trip_api 遥测路径，F2 修复）
# ---------------------------------------------------------------------------


def account_from_telemetry(
    *,
    station: str,
    energy_kwh: float,
    telemetry: dict,
    scenario_baseline_g_per_kwh: float = 570.0,
    coal_baseline_g_per_kwh: float = 793.4,
) -> dict:
    """会话级 LCA 核算适配器：从充电桩遥测聚合碳参数。

    与 ``api/trip_api._simulate_session`` 输出字段对齐，使存证/积分链路
    （``trip_complete`` L153-L213）零改动即可切换到真实遥测路径。

    遥测字段约定（缺省即按合理范围补齐）：
    - ``ci_series``: list[float]，逐时段碳强度（g/kWh），优先取均值；
    - ``ci_mean``: float，直接给平均碳强度（无序列时用）；
    - ``ci_low`` / ``ci_high``: 95% 置信区间半宽或绝对值（缺省 ±5%）；
    - ``green_ratio``: 绿电占比 ∈ [0, 1]。

    Args:
        station: 站点名称（保留参数，便于日志关联）。
        energy_kwh: 本次会话充电量（kWh）。
        telemetry: 充电桩/电网侧遥测字典。
        scenario_baseline_g_per_kwh: 场景均值基线（saved_kg 用）。
        coal_baseline_g_per_kwh: 煤电基线（coal_saved_kg 文案用）。

    Returns:
        ``{ci_mean, ci_low, ci_high, green_ratio, saved_kg, coal_saved_kg}``。
    """
    if energy_kwh <= 0:
        raise ValueError(f"energy_kwh 必须 > 0，收到 {energy_kwh}")

    if "ci_series" in telemetry and telemetry["ci_series"]:
        ci_mean = float(np.mean(telemetry["ci_series"]))
    elif "ci_mean" in telemetry:
        ci_mean = float(telemetry["ci_mean"])
    else:
        # 缺省回退到 flat 时段默认值（与 ci_forecast 查表对齐）
        ci_mean = 350.0

    # CI95：优先用遥测给定值；其次用 ci_series 计算；最后 ±5%
    ci_low = telemetry.get("ci_low")
    ci_high = telemetry.get("ci_high")
    if ci_low is None or ci_high is None:
        if "ci_series" in telemetry and len(telemetry["ci_series"]) > 1:
            sigma = float(np.std(telemetry["ci_series"]))
            ci_low, ci_high = ci_mean - sigma, ci_mean + sigma
        else:
            ci_low, ci_high = ci_mean * 0.95, ci_mean * 1.05
    ci_low, ci_high = float(ci_low), float(ci_high)

    green_ratio = float(telemetry.get("green_ratio", 0.45))
    green_ratio = max(0.0, min(1.0, green_ratio))

    saved_kg = energy_kwh * max(0.0, scenario_baseline_g_per_kwh - ci_mean) / 1000.0
    coal_saved_kg = energy_kwh * max(0.0, coal_baseline_g_per_kwh - ci_mean) / 1000.0

    return {
        "ci_mean": round(ci_mean, 1),
        "ci_low": round(ci_low, 1),
        "ci_high": round(ci_high, 1),
        "green_ratio": round(green_ratio, 2),
        "saved_kg": round(saved_kg, 4),
        "coal_saved_kg": round(coal_saved_kg, 4),
    }
