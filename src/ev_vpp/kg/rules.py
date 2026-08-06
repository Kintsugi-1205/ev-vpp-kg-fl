"""Versioned policy-rule asset loader and small runtime evaluator."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd


ASSET_DIR = Path(__file__).resolve().parent / "assets"
RULE_FILES = (
    ASSET_DIR / "rules" / "stage1_rule_cards.csv",
    ASSET_DIR / "rules" / "supplement_rule_cards.csv",
)
RUNTIME_CONTRACT = ASSET_DIR / "policy" / "dispatch_runtime_contract.json"


def canonical_hash(value: object) -> str:
    return hashlib.sha256(str(value or "").strip().encode("utf-8")).hexdigest()


def load_rule_cards() -> tuple[pd.DataFrame, dict[str, int]]:
    frames = []
    for path in RULE_FILES:
        frame = pd.read_csv(path, dtype=str).fillna("")
        frame["asset_file"] = path.name
        frame["canonical_text_hash"] = frame["rule_text_canonical"].map(canonical_hash)
        frames.append(frame)
    combined = pd.concat(frames, ignore_index=True)
    before = len(combined)
    combined = combined.drop_duplicates(["record_id", "canonical_text_hash"], keep="first")
    return combined, {"source_records": before, "unique_records": len(combined), "duplicates": before - len(combined)}


def load_runtime_contract() -> dict[str, Any]:
    return json.loads(RUNTIME_CONTRACT.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class RuleEvaluation:
    blocked: bool
    cost_terms: dict[str, float]
    reward_terms: dict[str, float]
    carbon_reward: float
    multi_objective_score: float
    settlement_eligible: bool | None
    reasons: tuple[str, ...]


class RuleEvaluator:
    """Execute the six migrated dispatch shapes on typed state dictionaries."""

    def evaluate(self, state: dict[str, Any], action: str) -> RuleEvaluation:
        state = dict(state)
        aliases = {
            "owner_authorization_status": "owner_authorized",
            "discharge_kWh": "discharge_kwh",
            "tariff_CNY_per_kWh": "tariff_cny_per_kwh",
            "overstay_fee_rate_CNY_per_min": "overstay_fee_rate",
            "energy_kWh": "energy_kwh",
            "green_cert_bonus_per_kWh": "green_cert_bonus_per_kwh",
        }
        for source, target in aliases.items():
            if source in state and target not in state:
                state[target] = state[source]
        reasons: list[str] = []
        blocked = False
        settlement_eligible: bool | None = None
        current_soc = float(state.get("current_soc_percent", 0.0))
        minimum_soc = float(state.get("minimum_departure_soc_percent", 0.0))
        projected_soc = float(state.get("projected_soc_after_discharge_percent", current_soc))
        if action == "v2g_peak_discharge" and (
            not bool(state.get("owner_authorized", False)) or projected_soc < minimum_soc
        ):
            blocked = True
            reasons.append("SOC_OR_AUTHORIZATION_CONSTRAINT")
        if action == "delay_to_valley" and float(state.get("delay_hours", 0.0)) > float(state.get("planned_stay_h", 0.0)):
            blocked = True
            reasons.append("STAY_WINDOW_CONSTRAINT")
        if action == "settle_demand_response":
            target = float(state.get("target_response_kW", 0.0))
            actual = float(state.get("actual_response_kW", 0.0))
            ratio = float(state.get("response_ratio", actual / target if target > 0 else 0.0))
            settlement_eligible = target > 0 and actual >= 0 and 0 <= ratio <= 2 and ratio >= 0.8
            if not settlement_eligible:
                blocked = True
                reasons.append("DEMAND_RESPONSE_RATIO_CONSTRAINT")

        cost_terms: dict[str, float] = {}
        reward_terms: dict[str, float] = {}
        if action in {"charge_now", "delay_to_valley"}:
            cost_terms["energy_cost"] = max(0.0, float(state.get("energy_kwh", 0.0))) * max(
                0.0, float(state.get("tariff_cny_per_kwh", 0.0))
            )
        if action == "release_overstay_parking":
            reward_terms["avoided_overstay_cost"] = max(0.0, float(state.get("overstay_minutes", 0.0))) * max(
                0.0, float(state.get("overstay_fee_rate", 0.0))
            )
        if action == "v2g_peak_discharge" and not blocked:
            reward_terms["v2g_reward"] = max(0.0, float(state.get("discharge_kwh", 0.0))) * max(
                0.0, float(state.get("v2g_reward_per_kwh", 0.0))
            )
        carbon_reward = max(0.0, float(state.get("green_energy_kwh", 0.0))) * max(
            0.0, float(state.get("green_cert_bonus_per_kwh", 0.0))
        )
        score = sum(reward_terms.values()) + carbon_reward - sum(cost_terms.values())
        if blocked:
            score = float("-inf")
        return RuleEvaluation(blocked, cost_terms, reward_terms, carbon_reward, score, settlement_eligible, tuple(reasons))

    def evaluate_shape(self, shape_id: str, state: dict[str, Any]) -> RuleEvaluation:
        contract = load_runtime_contract()
        shapes = contract.get("shape_contracts", {})
        if shape_id not in shapes:
            raise ValueError(f"unknown shape contract: {shape_id}")
        missing = [field for field in shapes[shape_id]["required_fields"] if field not in state]
        if missing:
            raise ValueError(f"shape {shape_id} missing required fields: {missing}")
        actions = {
            "SHAPE_SOC_DEPARTURE_SAFE": "v2g_peak_discharge",
            "SHAPE_STAY_WINDOW_AND_TARIFF": "delay_to_valley",
            "SHAPE_V2G_SOC_AND_AUTH": "v2g_peak_discharge",
            "SHAPE_DEMAND_RESPONSE_VALID_RATIO": "settle_demand_response",
            "SHAPE_PARKING_OVERSTAY": "release_overstay_parking",
            "SHAPE_GREEN_ENERGY_ACCOUNTING": "charge_now",
        }
        return self.evaluate(state, actions[shape_id])
