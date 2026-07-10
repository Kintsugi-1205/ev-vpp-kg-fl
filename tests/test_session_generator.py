from __future__ import annotations

import copy
import json
from collections import Counter
from datetime import datetime

import numpy as np
import pytest

from ev_vpp.carbon.session_generator import (
    MODEL_VERSION,
    TARGET_QUANTILE_PROBS,
    load_session_generator,
    sample_session_features,
    train_session_generator,
    validate_session_generator,
)
from ev_vpp.carbon.sessions import generate_random_session, generate_sample_sessions
from ev_vpp.paths import EPISODE_DIR


@pytest.fixture(scope="module")
def trained_model_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("session-generator") / "model.json"
    train_session_generator(EPISODE_DIR / "episode_all.csv", path)
    return path


def _start_hours(sessions):
    values = []
    for session in sessions:
        started_at = datetime.fromisoformat(session.started_at)
        values.append(
            started_at.hour
            + started_at.minute / 60
            + started_at.second / 3600
            + started_at.microsecond / 3_600_000_000
        )
    return np.asarray(values, dtype=float)


def test_trained_model_is_compact_and_contains_no_source_identifiers(trained_model_path):
    model = load_session_generator(trained_model_path)
    text = trained_model_path.read_text(encoding="utf-8")

    assert model["model_version"] == MODEL_VERSION
    assert model["training_count"] == 4497
    assert len(model["source_sha256"]) == 64
    assert len(model["quantile_probabilities"]) == 101
    assert set(model["scenarios"]) == {"Commercial", "Highway", "Office", "Residential"}
    assert "Episode_Key" not in text
    assert "Episode_ID" not in text
    assert "Charger_ID" not in text


def test_generation_uses_only_persisted_model(trained_model_path, monkeypatch):
    def forbid_training_data_read(*_args, **_kwargs):
        raise AssertionError("generation must not read episode training data")

    monkeypatch.setattr("ev_vpp.carbon.session_generator.pd.read_csv", forbid_training_data_read)
    sessions = generate_sample_sessions(seed=42, count=36, model_path=trained_model_path)

    assert len(sessions) == 36
    assert Counter(session.station_id for session in sessions) == {
        "ST-HIGHWAY": 24,
        "ST-COMMERCIAL": 8,
        "ST-OFFICE": 2,
        "ST-RESIDENTIAL": 2,
    }
    assert all(session.session_id.startswith("CS-SYN-") for session in sessions)
    assert all("Episode" not in session.session_id for session in sessions)


@pytest.mark.parametrize("seed", [1, 42, 2026])
def test_generated_batches_stay_close_to_model_distribution(trained_model_path, seed):
    model = load_session_generator(trained_model_path)
    sessions = generate_sample_sessions(seed=seed, count=36, model_path=trained_model_path)
    generated = {
        "Energy_Actual_kWh": np.asarray([session.charge_kwh for session in sessions]),
        "Start_Hour": _start_hours(sessions),
    }

    for feature, values in generated.items():
        target = model["statistics"][feature]
        mean_error = abs(float(values.mean()) - target["mean"])
        if feature == "Energy_Actual_kWh":
            assert mean_error / target["mean"] <= 0.05
        else:
            assert mean_error <= 0.5
        quantile_error = np.mean(
            np.abs(np.quantile(values, TARGET_QUANTILE_PROBS) - target["quantiles"])
        ) / target["std"]
        assert quantile_error <= 0.2

    green = np.asarray([session.green_energy_ratio for session in sessions])
    intensity = np.asarray([session.grid_ci_g_per_kwh for session in sessions])
    assert np.all((green >= 0.08) & (green <= 0.75))
    assert np.all((intensity >= 0.15 * 530.6) & (intensity <= 530.6))
    assert abs(float(np.corrcoef(green, intensity)[0, 1])) < 0.999


def test_generation_is_reproducible_but_changes_with_seed(trained_model_path):
    first = generate_sample_sessions(seed=42, model_path=trained_model_path)
    repeated = generate_sample_sessions(seed=42, model_path=trained_model_path)
    changed = generate_sample_sessions(seed=43, model_path=trained_model_path)

    assert first == repeated
    assert first != changed
    assert len({session.session_id for session in first}) == len(first)


def test_single_generation_samples_scenarios_without_batch_bias(trained_model_path):
    sessions = [
        generate_random_session(seed=seed, model_path=trained_model_path)
        for seed in range(32)
    ]

    assert {session.station_id for session in sessions} == {
        "ST-COMMERCIAL",
        "ST-HIGHWAY",
        "ST-OFFICE",
        "ST-RESIDENTIAL",
    }
    assert len({session.session_id for session in sessions}) == len(sessions)
    assert all(session.charge_kwh > 0 for session in sessions)
    assert all(0.08 <= session.green_energy_ratio <= 0.75 for session in sessions)
    assert all(session.grid_ci_g_per_kwh <= 530.6 for session in sessions)


def test_model_validation_and_sampling_errors(trained_model_path, tmp_path):
    model = load_session_generator(trained_model_path)
    broken = copy.deepcopy(model)
    broken["model_version"] = "unknown"
    with pytest.raises(ValueError, match="unsupported.*version"):
        validate_session_generator(broken)

    broken = copy.deepcopy(model)
    broken["scenarios"]["Highway"]["probability"] = 0.1
    with pytest.raises(ValueError, match="probabilities must sum to 1"):
        validate_session_generator(broken)

    with pytest.raises(ValueError, match="non-negative"):
        sample_session_features(model, count=-1)
    with pytest.raises(FileNotFoundError, match="train-generator"):
        load_session_generator(tmp_path / "missing.json")

    corrupt_path = tmp_path / "corrupt.json"
    corrupt_path.write_text("not-json", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid charging-session generator model"):
        load_session_generator(corrupt_path)


def test_model_json_round_trip(trained_model_path, tmp_path):
    model = load_session_generator(trained_model_path)
    copied_path = tmp_path / "copied.json"
    copied_path.write_text(json.dumps(model), encoding="utf-8")
    assert load_session_generator(copied_path) == model
