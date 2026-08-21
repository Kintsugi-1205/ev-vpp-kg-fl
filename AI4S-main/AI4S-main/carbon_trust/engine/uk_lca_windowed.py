from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd

from carbon_trust.engine.physical_models import (
    compute_amortized_mfg,
    compute_battery_loss,
    compute_grid_demand,
    dynamic_grid_loss,
    temperature_adjusted_r,
)
from carbon_trust.engine.session_allocator import allocate_sessions_to_periods
from carbon_trust.engine.uk_carbon_signal import UKCarbonSignalConfig, UKCarbonSignalProvider
from infrastructure.data_sources.gridcharge_load import GridChargeEVLoadSource

logger = logging.getLogger(__name__)

UK_GRID_LOSS_BASE = 0.04
UK_BATT_R_REF = 0.040
UK_COAL_REFERENCE_CEF = 852.5
UK_MC_PARAMS = {
    "gas_cef": {"mean": 460.0, "std": 30.0, "dist": "normal"},
    "grid_loss": {"low": 0.02, "mid": 0.04, "high": 0.06, "dist": "triangular"},
    "mfg_factor": {"mean": 1.0, "std": 0.15, "dist": "lognormal"},
    "charger_eff": {"low": -0.02, "high": 0.02, "dist": "uniform"},
    "n_simulations": 1000,
}


@dataclass
class UKEpisodeResult:
    episode_id: int
    scenario: str
    start_time: datetime
    duration_hours: float
    energy_kwh: float
    ci_gen_g_kwh: float
    ci_con_g_kwh: float
    ci_mef_g_kwh: float
    carbon_gen_kg: float
    carbon_con_kg: float
    carbon_mef_kg: float
    charger_loss_kwh: float = 0.0
    battery_loss_kwh: float = 0.0
    grid_loss_kwh: float = 0.0
    bms_cooling_loss_kwh: float = 0.0
    mfg_amortized_kg: float = 0.0
    grid_demand_kwh: float = 0.0
    green_ratio: float = 0.0
    renewable_pct: float = 0.0
    mc_gen_low: float = 0.0
    mc_gen_high: float = 0.0
    mc_con_low: float = 0.0
    mc_con_high: float = 0.0
    credit_grade: str = "B"
    credited_kg: float = 0.0
    ci_source: str = "hybrid"


class UKLCAEngine:
    def __init__(
        self,
        model_path: Optional[str] = None,
        unified_dataset_path: Optional[str] = None,
    ):
        config = UKCarbonSignalConfig(
            model_path=model_path or UKCarbonSignalConfig.model_path,
            unified_dataset_path=unified_dataset_path or UKCarbonSignalConfig.unified_dataset_path,
        )
        self.signal_provider = UKCarbonSignalProvider(config)

    def get_ci_for_period(self, timestamp: datetime) -> dict:
        return self.signal_provider.get_ci_for_period(timestamp)

    def get_ci_curve_for_day(self, date: str, sigma: float = 1.5) -> pd.DataFrame:
        return self.signal_provider.get_ci_curve_for_day(date, sigma=sigma)

    def get_ci_for_period_smoothed(self, timestamp: datetime, sigma: float = 1.5) -> dict:
        return self.signal_provider.get_ci_for_period_smoothed(timestamp, sigma=sigma)

    def build_aligned_episode_table(
        self,
        sessions_csv: str,
        ci_csv: Optional[str] = None,
        max_episodes: Optional[int] = None,
    ) -> pd.DataFrame:
        source = GridChargeEVLoadSource()
        sessions = source.load_raw_sessions(sessions_csv)
        aligned = allocate_sessions_to_periods(sessions, max_episodes=max_episodes, strategy="uniform")

        if ci_csv and os.path.exists(ci_csv):
            ci_df = pd.read_csv(ci_csv, parse_dates=["timestamp"])
            logger.info("Loaded CI from file: %d records", len(ci_df))
        else:
            ci_df = None

        if aligned.empty:
            return aligned

        ci_rows = []
        for _, row in aligned.iterrows():
            ci_data = self.signal_provider.lookup_ci(ci_df, row["period_start"])
            ci_rows.append({
                "ci_gen": ci_data["ci_gen"],
                "ci_con": ci_data["ci_con"],
                "ci_mef": ci_data["ci_mef"],
                "temperature": ci_data["temperature"],
                "ci_source": ci_data["ci_source"],
                "green_ratio": ci_data["green_ratio"],
            })

        ci_df_rows = pd.DataFrame(ci_rows)
        result = pd.concat([aligned.reset_index(drop=True), ci_df_rows], axis=1)
        logger.info("Aligned table: %d episode-periods from %d sessions", len(result), sessions.shape[0] if max_episodes is None else min(max_episodes, sessions.shape[0]))
        return result

    def calculate_episode_lca_windowed(self, aligned_table: pd.DataFrame, scenario: str = "Office") -> pd.DataFrame:
        if aligned_table.empty:
            return pd.DataFrame()
        scenario_config = self._get_scenario_config(scenario)
        results = []
        for ep_id, ep_windows in aligned_table.groupby("episode_id"):
            results.append(self._calculate_single_episode_windowed(ep_id, ep_windows, scenario_config))
        return pd.DataFrame(results)

    def _calculate_single_episode_windowed(self, episode_id: int, windows: pd.DataFrame, scenario_config: dict) -> dict:
        total_energy = 0.0
        total_grid_demand = 0.0
        total_carbon_gen = 0.0
        total_carbon_con = 0.0
        total_carbon_mef = 0.0
        total_charger_loss = 0.0
        total_battery_loss = 0.0
        total_bms_loss = 0.0
        total_grid_loss = 0.0

        r_batt_ref = scenario_config["r_batt_ref"]
        grid_loss_base = scenario_config["grid_loss_base"]
        mfg_amortized_g_kwh = compute_amortized_mfg(62.0, 15.0, 2000, 0.9)

        ci_values = []
        temp_values = []

        for _, w in windows.iterrows():
            energy_kwh = w["energy_kwh"]
            duration_h = w["duration_hours"]
            avg_power = w["avg_power_kw"]
            ci_gen = w["ci_gen"]
            ci_con = w["ci_con"]
            ci_mef = w["ci_mef"]
            temp = w["temperature"]
            duration_s = duration_h * 3600

            if duration_s <= 0 or energy_kwh <= 0:
                continue

            rated_power = max(avg_power * 1.2, 7.0)
            charger_eff = self._get_charger_efficiency(avg_power, rated_power)
            r_batt = temperature_adjusted_r(r_batt_ref, temp)
            voltage = 400.0
            current = avg_power * 1000 / voltage if voltage > 0 else 0
            battery_loss = compute_battery_loss(current, r_batt, duration_s)
            bms_loss = self._bms_cooling_loss(temp, duration_h)
            load_factor = min(1.0, avg_power / 50.0)
            grid_loss_rate = dynamic_grid_loss(grid_loss_base, load_factor)
            net_energy = energy_kwh
            charger_loss = net_energy * (1 - charger_eff)
            grid_loss = net_energy * grid_loss_rate
            grid_demand = compute_grid_demand(net_energy, battery_loss, bms_loss, charger_eff, grid_loss_rate)

            carbon_gen = (grid_demand * ci_gen + net_energy * mfg_amortized_g_kwh) / 1e3
            carbon_con = (grid_demand * ci_con + net_energy * mfg_amortized_g_kwh) / 1e3
            carbon_mef = (grid_demand * ci_mef + net_energy * mfg_amortized_g_kwh) / 1e3

            total_energy += net_energy
            total_grid_demand += grid_demand
            total_carbon_gen += carbon_gen
            total_carbon_con += carbon_con
            total_carbon_mef += carbon_mef
            total_charger_loss += charger_loss
            total_battery_loss += battery_loss
            total_bms_loss += bms_loss
            total_grid_loss += grid_loss
            ci_values.append(ci_gen)
            temp_values.append(temp)

        if total_energy <= 0:
            return {"episode_id": episode_id, "total_energy_kwh": 0, "total_grid_demand_kwh": 0, "carbon_gen_kg": 0, "carbon_con_kg": 0, "carbon_mef_kg": 0}

        intensity_gen = total_carbon_gen * 1000 / total_energy
        intensity_con = total_carbon_con * 1000 / total_energy
        intensity_mef = total_carbon_mef * 1000 / total_energy
        green_ratio = max(0, 1 - np.mean(ci_values) / UK_COAL_REFERENCE_CEF)
        mc_gen_low, mc_gen_high, mc_con_low, mc_con_high = self._run_mc_uk(total_grid_demand, total_carbon_gen, total_carbon_con, intensity_gen)
        credit_grade, credited_kg = self._grade_credit_uk(total_carbon_gen, mc_gen_low, intensity_gen)

        return {
            "episode_id": episode_id,
            "session_start": windows["session_start"].iloc[0],
            "session_duration_hours": windows["session_duration_hours"].iloc[0],
            "session_energy_kwh": windows["session_energy_kwh"].iloc[0],
            "n_windows": len(windows),
            "total_energy_kwh": round(total_energy, 4),
            "total_grid_demand_kwh": round(total_grid_demand, 4),
            "intensity_gen_g_kwh": round(intensity_gen, 1),
            "intensity_con_g_kwh": round(intensity_con, 1),
            "intensity_mef_g_kwh": round(intensity_mef, 1),
            "carbon_gen_kg": round(total_carbon_gen, 4),
            "carbon_con_kg": round(total_carbon_con, 4),
            "carbon_mef_kg": round(total_carbon_mef, 4),
            "charger_loss_kwh": round(total_charger_loss, 4),
            "battery_loss_kwh": round(total_battery_loss, 4),
            "bms_loss_kwh": round(total_bms_loss, 4),
            "grid_loss_kwh": round(total_grid_loss, 4),
            "ci_gen_min": round(min(ci_values), 1),
            "ci_gen_max": round(max(ci_values), 1),
            "ci_gen_avg": round(np.mean(ci_values), 1),
            "ci_gen_std": round(np.std(ci_values), 1),
            "temp_avg": round(np.mean(temp_values), 1),
            "green_ratio": round(green_ratio, 4),
            "mc_gen_low": round(mc_gen_low, 4),
            "mc_gen_high": round(mc_gen_high, 4),
            "mc_con_low": round(mc_con_low, 4),
            "mc_con_high": round(mc_con_high, 4),
            "credit_grade": credit_grade,
            "credited_kg": round(credited_kg, 4),
        }

    @staticmethod
    def _get_scenario_config(scenario: str) -> dict:
        configs = {
            "Office": {"grid_loss_base": 0.04, "r_batt_ref": 0.040},
            "Residential": {"grid_loss_base": 0.05, "r_batt_ref": 0.045},
            "Commercial": {"grid_loss_base": 0.04, "r_batt_ref": 0.035},
            "Highway": {"grid_loss_base": 0.03, "r_batt_ref": 0.030},
        }
        return configs.get(scenario, configs["Office"])

    def calculate_episode_lca(
        self,
        episode_id: int,
        start_time: datetime,
        duration_hours: float,
        energy_kwh: float,
        avg_power_kw: float,
        temperature_c: float = 10.0,
        scenario: str = "Office",
    ) -> UKEpisodeResult:
        if duration_hours <= 0 or energy_kwh <= 0:
            raise ValueError("Duration and energy must be positive")

        num_windows = max(1, int(duration_hours * 2))
        ci_values = []
        temp_values = []
        for w in range(num_windows):
            window_time = start_time + pd.Timedelta(minutes=30 * w)
            ci_data = self.get_ci_for_period(window_time)
            ci_values.append(ci_data["ci_gen"])
            temp_values.append(ci_data.get("temperature", temperature_c))

        ci_gen_avg = np.mean(ci_values)
        temp_avg = np.mean(temp_values) if temp_values else temperature_c
        ci_source = "hybrid"
        ci_con_avg = ci_gen_avg * 0.88
        ci_mef_avg = ci_gen_avg * 1.15

        charger_eff = self._get_charger_efficiency(avg_power_kw, avg_power_kw * 1.2)
        charger_loss = energy_kwh * (1 - charger_eff)
        r_batt = temperature_adjusted_r(UK_BATT_R_REF, temp_avg)
        voltage = 400.0
        current = avg_power_kw * 1000 / voltage
        duration_s = duration_hours * 3600
        battery_loss = compute_battery_loss(current, r_batt, duration_s)
        bms_loss = self._bms_cooling_loss(temp_avg, duration_hours)
        load_factor = min(1.0, avg_power_kw / 50.0)
        grid_loss_rate = dynamic_grid_loss(UK_GRID_LOSS_BASE, load_factor)
        grid_loss = energy_kwh * grid_loss_rate
        mfg_amortized = 47.0 * 60.0 * 0.90 / 2000
        total_losses = charger_loss + battery_loss + bms_loss + grid_loss
        grid_demand = (energy_kwh + total_losses) / charger_eff * (1 + grid_loss_rate)
        carbon_gen = grid_demand * ci_gen_avg / 1000
        carbon_con = grid_demand * ci_con_avg / 1000
        carbon_mef = grid_demand * ci_mef_avg / 1000
        green_ratio = max(0, 1 - ci_gen_avg / UK_COAL_REFERENCE_CEF)
        mc_gen_low, mc_gen_high, mc_con_low, mc_con_high = self._run_mc_uk(grid_demand, carbon_gen, carbon_con, ci_gen_avg)
        credit_grade, credited_kg = self._grade_credit_uk(carbon_gen, mc_gen_low, ci_gen_avg)

        return UKEpisodeResult(
            episode_id=episode_id,
            scenario=scenario,
            start_time=start_time,
            duration_hours=duration_hours,
            energy_kwh=energy_kwh,
            ci_gen_g_kwh=round(ci_gen_avg, 1),
            ci_con_g_kwh=round(ci_con_avg, 1),
            ci_mef_g_kwh=round(ci_mef_avg, 1),
            carbon_gen_kg=round(carbon_gen, 4),
            carbon_con_kg=round(carbon_con, 4),
            carbon_mef_kg=round(carbon_mef, 4),
            charger_loss_kwh=round(charger_loss, 4),
            battery_loss_kwh=round(battery_loss, 4),
            grid_loss_kwh=round(grid_loss, 4),
            bms_cooling_loss_kwh=round(bms_loss, 4),
            mfg_amortized_kg=round(mfg_amortized, 4),
            grid_demand_kwh=round(grid_demand, 4),
            green_ratio=round(green_ratio, 4),
            mc_gen_low=round(mc_gen_low, 4),
            mc_gen_high=round(mc_gen_high, 4),
            mc_con_low=round(mc_con_low, 4),
            mc_con_high=round(mc_con_high, 4),
            credit_grade=credit_grade,
            credited_kg=round(credited_kg, 4),
            ci_source=ci_source,
        )

    def process_gridcharge_sessions(
        self,
        csv_path: str,
        max_episodes: Optional[int] = None,
        ci_csv: Optional[str] = None,
        scenario: str = "Office",
        method: str = "windowed",
        include_comparison: bool = False,
    ) -> pd.DataFrame:
        if method == "windowed" or include_comparison:
            logger.info("Building aligned episode table...")
            aligned = self.build_aligned_episode_table(csv_path, ci_csv=ci_csv, max_episodes=max_episodes)
            if aligned.empty:
                logger.warning("Aligned table is empty")
                if not include_comparison:
                    return pd.DataFrame()
            logger.info("Running windowed LCA (%d rows)...", len(aligned))
            windowed_df = self.calculate_episode_lca_windowed(aligned, scenario=scenario)
            logger.info("Windowed results: %d episodes", len(windowed_df))
            if not include_comparison:
                return windowed_df

        if method == "averaged" or include_comparison:
            source = GridChargeEVLoadSource()
            sessions = source.load_raw_sessions(csv_path)
            if max_episodes:
                sessions = sessions.head(max_episodes)

            old_results = []
            errors = 0
            for idx, row in sessions.iterrows():
                try:
                    result = self.calculate_episode_lca(
                        episode_id=idx,
                        start_time=row["Start"],
                        duration_hours=row["Duration_hours"],
                        energy_kwh=row["Consumed(kWh)"],
                        avg_power_kw=row["Avg_Power_kW"],
                        scenario=scenario,
                    )
                    old_results.append(result)
                except Exception as e:
                    errors += 1
                    if errors <= 5:
                        logger.warning("Episode %d failed: %s", idx, e)
            if not old_results:
                if method == "averaged":
                    return pd.DataFrame()
                averaged_df = pd.DataFrame()
            else:
                averaged_df = pd.DataFrame([vars(r) for r in old_results])

        if method == "averaged":
            return averaged_df

        if averaged_df.empty or windowed_df.empty:
            return windowed_df if not windowed_df.empty else averaged_df

        merged = windowed_df.merge(
            averaged_df[["episode_id", "carbon_gen_kg", "carbon_con_kg", "carbon_mef_kg", "ci_gen_g_kwh", "ci_con_g_kwh", "ci_mef_g_kwh", "green_ratio", "credit_grade", "grid_demand_kwh"]],
            on="episode_id",
            how="inner",
            suffixes=("", "_old"),
        )
        rename_map = {
            "carbon_gen_kg_old": "old_carbon_gen_kg",
            "carbon_con_kg_old": "old_carbon_con_kg",
            "carbon_mef_kg_old": "old_carbon_mef_kg",
            "ci_gen_g_kwh_old": "old_ci_gen_g_kwh",
            "ci_con_g_kwh_old": "old_ci_con_g_kwh",
            "ci_mef_g_kwh_old": "old_ci_mef_g_kwh",
            "green_ratio_old": "old_green_ratio",
            "credit_grade_old": "old_credit_grade",
            "grid_demand_kwh_old": "old_grid_demand_kwh",
        }
        merged.rename(columns=rename_map, inplace=True)
        merged["diff_gen_pct"] = ((merged["carbon_gen_kg"] - merged["old_carbon_gen_kg"]) / merged["old_carbon_gen_kg"].replace(0, np.nan) * 100).round(2)
        return merged

    @staticmethod
    def _get_charger_efficiency(power_kw: float, rated_power_kw: float) -> float:
        load_rate = power_kw / rated_power_kw if rated_power_kw > 0 else 0.5
        base_eff = 0.93
        load_penalty = 0.03 * (1 - load_rate) ** 2
        return max(0.85, min(0.96, base_eff - load_penalty))

    @staticmethod
    def _bms_cooling_loss(temp_c: float, duration_hours: float) -> float:
        base_kw = 0.5
        threshold = 30.0
        scale = 0.15
        if temp_c > threshold:
            cooling_kw = base_kw + scale * (temp_c - threshold)
        else:
            cooling_kw = base_kw * 0.3
        return cooling_kw * duration_hours

    def _run_mc_uk(self, grid_demand: float, carbon_gen: float, carbon_con: float, ci_gen: float, n_sims: int = 1000) -> tuple:
        rng = np.random.default_rng(seed=42)
        gas_cef = rng.normal(UK_MC_PARAMS["gas_cef"]["mean"], UK_MC_PARAMS["gas_cef"]["std"], n_sims)
        gas_cef = np.clip(gas_cef, 380, 540)
        gl = rng.triangular(UK_MC_PARAMS["grid_loss"]["low"], UK_MC_PARAMS["grid_loss"]["mid"], UK_MC_PARAMS["grid_loss"]["high"], n_sims)
        rng.lognormal(np.log(1.0), 0.15, n_sims)
        rng.uniform(UK_MC_PARAMS["charger_eff"]["low"], UK_MC_PARAMS["charger_eff"]["high"], n_sims)
        ci_ratio = gas_cef / UK_MC_PARAMS["gas_cef"]["mean"]
        carbon_gen_samples = carbon_gen * ci_ratio * (1 + gl - UK_MC_PARAMS["grid_loss"]["mid"])
        gen_low = np.percentile(carbon_gen_samples, 2.5)
        gen_high = np.percentile(carbon_gen_samples, 97.5)
        con_low = gen_low * 0.88
        con_high = gen_high * 0.88
        return gen_low, gen_high, con_low, con_high

    @staticmethod
    def _grade_credit_uk(carbon_gen: float, mc_gen_low: float, ci_gen: float) -> tuple:
        green_ratio = max(0, 1 - ci_gen / UK_COAL_REFERENCE_CEF)
        if green_ratio >= 0.70:
            return "A", carbon_gen * 1.0
        if green_ratio >= 0.40:
            return "B", carbon_gen * 0.7
        return "C", carbon_gen * 0.3
