"""Train and sample a persistent scenario-conditioned charging-session Copula."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from statistics import NormalDist
from typing import Any

import numpy as np
import pandas as pd

from ev_vpp.paths import EPISODE_DIR, MODEL_DIR


MODEL_VERSION = "ev-vpp-session-copula-v1"
DEFAULT_EPISODE_PATH = EPISODE_DIR / "episode_all.csv"
DEFAULT_MODEL_PATH = MODEL_DIR / "charging_session_generator.json"
FEATURE_NAMES = ("Energy_Actual_kWh", "Start_Hour")
REQUIRED_COLUMNS = ("Scenario", "Day_ID", *FEATURE_NAMES)
MODEL_QUANTILE_PROBS = np.linspace(0.005, 0.995, 101)
TARGET_QUANTILE_PROBS = np.array([0.10, 0.25, 0.50, 0.75, 0.90])
DEFAULT_CANDIDATE_BATCHES = 128
_NORMAL = NormalDist()


def train_session_generator(
    episode_path: str | Path = DEFAULT_EPISODE_PATH,
    model_path: str | Path = DEFAULT_MODEL_PATH,
) -> dict[str, Any]:
    """Fit a compact Copula artifact without storing source rows or identifiers."""

    source = Path(episode_path)
    target = Path(model_path)
    if not source.exists():
        raise FileNotFoundError(
            f"episode dataset not found: {source}; run `python run.py build-data` first"
        )

    frame = pd.read_csv(source)
    missing = [column for column in REQUIRED_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"episode dataset missing generator columns: {missing}")

    clean = frame.loc[:, list(REQUIRED_COLUMNS)].copy()
    for column in ("Day_ID", *FEATURE_NAMES):
        clean[column] = pd.to_numeric(clean[column], errors="coerce")
    clean = clean.dropna(subset=list(REQUIRED_COLUMNS))
    clean = clean[
        (clean["Energy_Actual_kWh"] > 0)
        & (clean["Start_Hour"] >= 0)
        & (clean["Start_Hour"] < 24)
        & (clean["Day_ID"] >= 1)
    ]
    if clean.empty:
        raise ValueError("episode dataset contains no valid rows for session generator training")

    scenario_counts = clean["Scenario"].astype(str).value_counts().sort_index()
    if len(scenario_counts) < 2:
        raise ValueError("session generator training requires at least two scenarios")

    total = int(scenario_counts.sum())
    scenarios: dict[str, Any] = {}
    for scenario, scenario_count in scenario_counts.items():
        group = clean[clean["Scenario"].astype(str) == scenario]
        if len(group) < 20:
            raise ValueError(
                f"scenario {scenario!r} has only {len(group)} valid rows; at least 20 are required"
            )

        values = group.loc[:, list(FEATURE_NAMES)].to_numpy(dtype=float)
        latent_columns = []
        for feature_index in range(values.shape[1]):
            ranks = pd.Series(values[:, feature_index]).rank(method="average").to_numpy()
            uniforms = (ranks - 0.5) / len(values)
            latent_columns.append(
                np.array([_NORMAL.inv_cdf(float(value)) for value in uniforms])
            )
        latent = np.column_stack(latent_columns)
        rho = float(np.corrcoef(latent, rowvar=False)[0, 1])
        rho = float(np.clip(rho, -0.98, 0.98))

        day_counts = group["Day_ID"].round().astype(int).value_counts().sort_index()
        day_probabilities = (day_counts / day_counts.sum()).to_numpy(dtype=float)
        scenarios[str(scenario)] = {
            "training_count": int(scenario_count),
            "probability": float(scenario_count / total),
            "latent_correlation": [[1.0, rho], [rho, 1.0]],
            "marginals": {
                feature: [
                    round(float(value), 8)
                    for value in np.quantile(
                        group[feature].to_numpy(dtype=float),
                        MODEL_QUANTILE_PROBS,
                        method="linear",
                    )
                ]
                for feature in FEATURE_NAMES
            },
            "day_distribution": {
                "values": [int(value) for value in day_counts.index],
                "probabilities": [float(value) for value in day_probabilities],
            },
            "statistics": _distribution_statistics(group),
        }

    payload: dict[str, Any] = {
        "model_version": MODEL_VERSION,
        "source_filename": source.name,
        "source_sha256": _sha256(source),
        "training_count": total,
        "features": list(FEATURE_NAMES),
        "quantile_probabilities": [round(float(value), 6) for value in MODEL_QUANTILE_PROBS],
        "target_quantile_probabilities": [round(float(value), 6) for value in TARGET_QUANTILE_PROBS],
        "statistics": _distribution_statistics(clean),
        "scenarios": scenarios,
    }
    validate_session_generator(payload)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def load_session_generator(
    model_path: str | Path = DEFAULT_MODEL_PATH,
) -> dict[str, Any]:
    path = Path(model_path)
    if not path.exists():
        raise FileNotFoundError(
            f"charging-session generator model not found: {path}; run "
            "`python run.py carbon train-generator` or `python run.py build-data` first"
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid charging-session generator model: {path}") from exc
    validate_session_generator(payload)
    return payload


def validate_session_generator(payload: Any) -> None:
    if not isinstance(payload, dict):
        raise ValueError("charging-session generator model must be a JSON object")
    if payload.get("model_version") != MODEL_VERSION:
        raise ValueError(
            f"unsupported charging-session generator model version: {payload.get('model_version')!r}"
        )
    if payload.get("features") != list(FEATURE_NAMES):
        raise ValueError("charging-session generator feature schema mismatch")
    source_sha256 = payload.get("source_sha256")
    if (
        not isinstance(source_sha256, str)
        or len(source_sha256) != 64
        or any(character not in "0123456789abcdef" for character in source_sha256)
    ):
        raise ValueError("charging-session generator source hash is invalid")
    training_count = payload.get("training_count")
    if not isinstance(training_count, int) or training_count <= 0:
        raise ValueError("charging-session generator training count is invalid")

    quantile_probs = _finite_vector(payload.get("quantile_probabilities"), "quantile probabilities")
    if len(quantile_probs) != len(MODEL_QUANTILE_PROBS):
        raise ValueError("charging-session generator must contain 101 marginal quantiles")
    if not np.all(np.diff(quantile_probs) > 0) or quantile_probs[0] <= 0 or quantile_probs[-1] >= 1:
        raise ValueError("charging-session generator quantile probabilities are invalid")

    target_probs = _finite_vector(
        payload.get("target_quantile_probabilities"), "target quantile probabilities"
    )
    if len(target_probs) != len(TARGET_QUANTILE_PROBS):
        raise ValueError("charging-session generator target quantiles are invalid")
    _validate_statistics(payload.get("statistics"), "global")

    scenarios = payload.get("scenarios")
    if not isinstance(scenarios, dict) or not scenarios:
        raise ValueError("charging-session generator contains no scenarios")
    probability_sum = 0.0
    scenario_training_total = 0
    for name, scenario in scenarios.items():
        if not isinstance(name, str) or not isinstance(scenario, dict):
            raise ValueError("charging-session generator scenario schema is invalid")
        probability = _finite_number(scenario.get("probability"), f"scenario {name} probability")
        if probability <= 0:
            raise ValueError(f"scenario {name} probability must be positive")
        probability_sum += probability
        scenario_training_count = scenario.get("training_count")
        if not isinstance(scenario_training_count, int) or scenario_training_count <= 0:
            raise ValueError(f"scenario {name} training count is invalid")
        scenario_training_total += scenario_training_count

        correlation = np.asarray(scenario.get("latent_correlation"), dtype=float)
        if correlation.shape != (2, 2) or not np.isfinite(correlation).all():
            raise ValueError(f"scenario {name} correlation matrix is invalid")
        if not np.allclose(correlation, correlation.T) or not np.allclose(np.diag(correlation), 1.0):
            raise ValueError(f"scenario {name} correlation matrix is invalid")
        if np.linalg.eigvalsh(correlation).min() <= 0:
            raise ValueError(f"scenario {name} correlation matrix is not positive definite")

        marginals = scenario.get("marginals")
        if not isinstance(marginals, dict):
            raise ValueError(f"scenario {name} marginals are missing")
        for feature in FEATURE_NAMES:
            values = _finite_vector(marginals.get(feature), f"scenario {name} {feature} marginal")
            if len(values) != len(quantile_probs) or not np.all(np.diff(values) >= 0):
                raise ValueError(f"scenario {name} {feature} marginal is invalid")

        days = scenario.get("day_distribution")
        if not isinstance(days, dict):
            raise ValueError(f"scenario {name} day distribution is missing")
        day_values = _finite_vector(days.get("values"), f"scenario {name} day values")
        day_probs = _finite_vector(days.get("probabilities"), f"scenario {name} day probabilities")
        if len(day_values) != len(day_probs) or not day_values:
            raise ValueError(f"scenario {name} day distribution is invalid")
        if any(value < 1 or not float(value).is_integer() for value in day_values):
            raise ValueError(f"scenario {name} day values are invalid")
        if any(value < 0 for value in day_probs) or not math.isclose(sum(day_probs), 1.0, abs_tol=1e-8):
            raise ValueError(f"scenario {name} day probabilities are invalid")
        _validate_statistics(scenario.get("statistics"), f"scenario {name}")

    if not math.isclose(probability_sum, 1.0, abs_tol=1e-8):
        raise ValueError("charging-session generator scenario probabilities must sum to 1")
    if scenario_training_total != training_count:
        raise ValueError("charging-session generator scenario counts do not match training count")


def sample_session_features(
    model: dict[str, Any],
    *,
    count: int = 36,
    seed: int = 42,
    candidate_batches: int = DEFAULT_CANDIDATE_BATCHES,
) -> list[dict[str, Any]]:
    """Generate synthetic features using only a validated persisted model."""

    validate_session_generator(model)
    if count < 0:
        raise ValueError("sample count must be non-negative")
    if count == 0:
        return []
    if candidate_batches <= 0:
        raise ValueError("candidate_batches must be positive")

    scenario_names = sorted(model["scenarios"])
    probabilities = np.array(
        [float(model["scenarios"][name]["probability"]) for name in scenario_names]
    )
    allocations = _largest_remainder_allocations(scenario_names, probabilities, count)
    quantile_probs = np.asarray(model["quantile_probabilities"], dtype=float)
    rng = np.random.default_rng(seed)

    best_score: float | None = None
    best_rows: list[dict[str, Any]] | None = None
    for _ in range(candidate_batches):
        rows: list[dict[str, Any]] = []
        for scenario_name in scenario_names:
            scenario_count = allocations[scenario_name]
            if scenario_count == 0:
                continue
            scenario = model["scenarios"][scenario_name]
            correlation = np.asarray(scenario["latent_correlation"], dtype=float)
            latent = rng.multivariate_normal([0.0, 0.0], correlation, size=scenario_count)
            uniforms = _normal_cdf(latent)
            energy = np.interp(
                uniforms[:, 0],
                quantile_probs,
                np.asarray(scenario["marginals"]["Energy_Actual_kWh"], dtype=float),
            )
            start_hour = np.interp(
                uniforms[:, 1],
                quantile_probs,
                np.asarray(scenario["marginals"]["Start_Hour"], dtype=float),
            )
            days = scenario["day_distribution"]
            sampled_days = rng.choice(
                np.asarray(days["values"], dtype=int),
                size=scenario_count,
                p=np.asarray(days["probabilities"], dtype=float),
            )
            rows.extend(
                {
                    "scenario": scenario_name,
                    "charge_kwh": float(sampled_energy),
                    "start_hour": float(sampled_hour),
                    "day_id": int(sampled_day),
                }
                for sampled_energy, sampled_hour, sampled_day in zip(
                    energy, start_hour, sampled_days
                )
            )
        permutation = rng.permutation(len(rows))
        rows = [rows[int(index)] for index in permutation]
        score = _candidate_score(rows, model["statistics"])
        if best_score is None or score < best_score:
            best_score = score
            best_rows = rows

    assert best_rows is not None
    return best_rows


def sample_single_session_feature(
    model: dict[str, Any],
    *,
    seed: int,
) -> dict[str, Any]:
    """Sample one scenario-conditioned session without batch allocation bias."""

    validate_session_generator(model)
    scenario_names = sorted(model["scenarios"])
    probabilities = np.asarray(
        [float(model["scenarios"][name]["probability"]) for name in scenario_names],
        dtype=float,
    )
    quantile_probs = np.asarray(model["quantile_probabilities"], dtype=float)
    rng = np.random.default_rng(seed)
    scenario_name = str(rng.choice(scenario_names, p=probabilities))
    scenario = model["scenarios"][scenario_name]
    correlation = np.asarray(scenario["latent_correlation"], dtype=float)
    latent = rng.multivariate_normal([0.0, 0.0], correlation)
    uniforms = _normal_cdf(np.asarray(latent, dtype=float))
    days = scenario["day_distribution"]
    return {
        "scenario": scenario_name,
        "charge_kwh": float(
            np.interp(
                uniforms[0],
                quantile_probs,
                np.asarray(scenario["marginals"]["Energy_Actual_kWh"], dtype=float),
            )
        ),
        "start_hour": float(
            np.interp(
                uniforms[1],
                quantile_probs,
                np.asarray(scenario["marginals"]["Start_Hour"], dtype=float),
            )
        ),
        "day_id": int(
            rng.choice(
                np.asarray(days["values"], dtype=int),
                p=np.asarray(days["probabilities"], dtype=float),
            )
        ),
    }


def _distribution_statistics(frame: pd.DataFrame) -> dict[str, Any]:
    statistics: dict[str, Any] = {}
    for feature in FEATURE_NAMES:
        values = frame[feature].to_numpy(dtype=float)
        statistics[feature] = {
            "mean": float(np.mean(values)),
            "std": float(np.std(values, ddof=1)),
            "quantiles": [
                float(value)
                for value in np.quantile(values, TARGET_QUANTILE_PROBS, method="linear")
            ],
        }
    return statistics


def _validate_statistics(payload: Any, label: str) -> None:
    if not isinstance(payload, dict):
        raise ValueError(f"{label} training statistics are missing")
    for feature in FEATURE_NAMES:
        stats = payload.get(feature)
        if not isinstance(stats, dict):
            raise ValueError(f"{label} {feature} statistics are missing")
        _finite_number(stats.get("mean"), f"{label} {feature} mean")
        std = _finite_number(stats.get("std"), f"{label} {feature} std")
        quantiles = _finite_vector(stats.get("quantiles"), f"{label} {feature} quantiles")
        if std <= 0 or len(quantiles) != len(TARGET_QUANTILE_PROBS):
            raise ValueError(f"{label} {feature} statistics are invalid")


def _candidate_score(rows: list[dict[str, Any]], statistics: dict[str, Any]) -> float:
    score = 0.0
    for row_key, feature in (("charge_kwh", "Energy_Actual_kWh"), ("start_hour", "Start_Hour")):
        values = np.array([float(row[row_key]) for row in rows], dtype=float)
        target = statistics[feature]
        target_mean = float(target["mean"])
        target_std = float(target["std"])
        target_quantiles = np.asarray(target["quantiles"], dtype=float)
        score += abs(float(values.mean()) - target_mean) / max(abs(target_mean), 1e-9)
        score += float(
            np.mean(
                np.abs(np.quantile(values, TARGET_QUANTILE_PROBS) - target_quantiles)
            )
            / max(target_std, 1e-9)
        )
    return score


def _largest_remainder_allocations(
    names: list[str], probabilities: np.ndarray, count: int
) -> dict[str, int]:
    quotas = probabilities * count
    allocations = np.floor(quotas).astype(int)
    remaining = count - int(allocations.sum())
    order = sorted(
        range(len(names)),
        key=lambda index: (-(quotas[index] - allocations[index]), -probabilities[index], names[index]),
    )
    for index in order[:remaining]:
        allocations[index] += 1
    return {name: int(value) for name, value in zip(names, allocations)}


def _normal_cdf(values: np.ndarray) -> np.ndarray:
    flat = values.reshape(-1)
    transformed = np.array(
        [0.5 * (1.0 + math.erf(float(value) / math.sqrt(2.0))) for value in flat]
    )
    return transformed.reshape(values.shape)


def _finite_number(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} is not numeric") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label} is not finite")
    return number


def _finite_vector(value: Any, label: str) -> list[float]:
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list")
    return [_finite_number(item, label) for item in value]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
