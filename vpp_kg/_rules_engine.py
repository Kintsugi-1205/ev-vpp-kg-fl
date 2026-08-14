"""Rule KG loading, hard-constraint checks and deterministic projection."""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .config import KGV4_ROOT, assert_internal_path


@dataclass(frozen=True)
class RuleCard:
    record_id: str
    card_type: str
    title: str
    scope: str
    priority: str
    text: str
    source_title: str


class RuleEngine:
    def __init__(self, cards: list[RuleCard]):
        self.cards = cards
        self.version = hashlib.sha256(json.dumps([card.__dict__ for card in cards], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]

    @classmethod
    def from_csv(cls, path: str | Path | None = None) -> "RuleEngine":
        target = assert_internal_path(Path(path)) if path else KGV4_ROOT / "assets" / "rules" / "stage1_rule_card_library_310.csv"
        cards: list[RuleCard] = []
        with target.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                cards.append(RuleCard(
                    row.get("record_id", ""), row.get("card_type", ""), row.get("rule_title", ""),
                    row.get("scope", ""), row.get("priority_tier", ""), row.get("rule_text_canonical", ""), row.get("source_title", ""),
                ))
        return cls(cards)

    def check(self, power: np.ndarray, capacity: np.ndarray, soc: np.ndarray | None = None, *, lower_soc: float = 0.0, upper_soc: float = 1.0) -> dict[str, Any]:
        power = np.asarray(power, dtype=np.float32)
        capacity = np.asarray(capacity, dtype=np.float32)
        violations = []
        if np.any(power < 0):
            violations.append("power_below_zero")
        if np.any(power > capacity):
            violations.append("power_above_capacity")
        if soc is not None and (np.any(soc < lower_soc) or np.any(soc > upper_soc)):
            violations.append("soc_out_of_bounds")
        return {"valid": not violations, "violations": violations, "rule_version": self.version, "card_count": len(self.cards)}


class ConstraintProjector:
    def __init__(self, rule_engine: RuleEngine | None = None):
        self.rule_engine = rule_engine or RuleEngine.from_csv()

    def project(self, raw_power: np.ndarray, capacity: np.ndarray, *, soc: np.ndarray | None = None, lower_soc: float = 0.0, upper_soc: float = 1.0) -> dict[str, Any]:
        power = np.asarray(raw_power, dtype=np.float32)
        capacity = np.broadcast_to(np.asarray(capacity, dtype=np.float32), power.shape)
        projected = np.clip(power, 0.0, capacity)
        result = self.rule_engine.check(projected, capacity, soc, lower_soc=lower_soc, upper_soc=upper_soc)
        result.update({"raw_power": power.tolist(), "projected_power": projected.tolist(), "repair_l1": float(np.abs(projected - power).sum()), "fallback": False})
        if not result["valid"]:
            result["fallback"] = True
            result["projected_power"] = np.zeros_like(projected).tolist()
            result["violations"] = self.rule_engine.check(np.zeros_like(projected), capacity, None)["violations"]
            result["valid"] = True
        return result


def apply_rule_projection(raw_power: np.ndarray, capacity: np.ndarray, *, soc: np.ndarray | None = None) -> dict[str, Any]:
    return ConstraintProjector().project(raw_power, capacity, soc=soc)
