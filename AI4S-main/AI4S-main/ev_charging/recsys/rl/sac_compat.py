"""Lightweight SAC-compatible policy for edge-side charging strategy.

This is a small, dependency-free actor used as a practical substitute for a full
SAC stack in constrained environments. It preserves the key serving behavior we
need from SAC: temperature-controlled stochastic preferences over 6 objective
weights and entropy-aware confidence.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

_DIMS = ("carbon", "cost", "distance", "availability", "time", "satisfaction")
_STATE_DIM = 6


@dataclass(frozen=True)
class SoftActorCriticCompatPolicy:
    actor_W: np.ndarray
    actor_b: np.ndarray
    alpha: float = 0.2

    def __post_init__(self):
        object.__setattr__(self, "actor_W", np.asarray(self.actor_W, dtype=np.float64).reshape(len(_DIMS), _STATE_DIM))
        object.__setattr__(self, "actor_b", np.asarray(self.actor_b, dtype=np.float64).reshape(len(_DIMS)))
        object.__setattr__(self, "alpha", max(float(self.alpha), 1e-6))

    def logits(self, state) -> np.ndarray:
        s = np.asarray(state, dtype=np.float64).reshape(_STATE_DIM)
        return self.actor_W @ s + self.actor_b

    def weight_vector(self, state) -> np.ndarray:
        logits = self.logits(state) / self.alpha
        logits -= logits.max()
        e = np.exp(logits)
        return e / e.sum()

    def predict(self, state) -> dict:
        weights = self.weight_vector(state)
        entropy = float(-(weights * np.log(weights + 1e-12)).sum())
        max_entropy = float(np.log(len(_DIMS)))
        confidence = 1.0 - min(entropy / max_entropy, 1.0)
        return {
            "weights": {d: float(weights[i]) for i, d in enumerate(_DIMS)},
            "confidence": float(confidence),
            "alpha": float(self.alpha),
        }

    def to_json(self) -> dict:
        return {
            "type": "sac_compat",
            "actor_W": self.actor_W.tolist(),
            "actor_b": self.actor_b.tolist(),
            "alpha": float(self.alpha),
            "dims": list(_DIMS),
        }


def save_policy(policy: SoftActorCriticCompatPolicy, path: str | Path) -> None:
    Path(path).write_text(json.dumps(policy.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")


def load_policy(path: str | Path) -> SoftActorCriticCompatPolicy:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return SoftActorCriticCompatPolicy(
        actor_W=data["actor_W"],
        actor_b=data.get("actor_b", [0.0] * len(_DIMS)),
        alpha=data.get("alpha", 0.2),
    )
