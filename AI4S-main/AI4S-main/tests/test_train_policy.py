from __future__ import annotations

import json

from ev_charging.recsys.rl.sac_compat import SoftActorCriticCompatPolicy
from ev_charging.recsys.rl.train_policy import (
    LinearPolicy,
    evaluate_policy,
    load_policy,
    save_policy,
    train,
    train_sac_compat,
)


def test_train_linear_policy_roundtrip(tmp_path):
    policy = train(iterations=1, pop=6, elite_frac=0.5, seed=7)
    assert isinstance(policy, LinearPolicy)

    out = tmp_path / "linear_policy.json"
    save_policy(policy, str(out))
    loaded = load_policy(str(out))

    assert isinstance(loaded, LinearPolicy)
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["type"] == "linear_softmax"

    pred = loaded.predict([0.5, 0.3, 0.2, 0.4, 0.1, 0.2])
    assert abs(sum(pred["weights"].values()) - 1.0) < 1e-6


def test_train_sac_compat_roundtrip(tmp_path):
    policy = train_sac_compat(iterations=1, pop=6, elite_frac=0.5, seed=11, alpha=0.3)
    assert isinstance(policy, SoftActorCriticCompatPolicy)

    out = tmp_path / "sac_policy.json"
    save_policy(policy, str(out))
    loaded = load_policy(str(out))

    assert isinstance(loaded, SoftActorCriticCompatPolicy)
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["type"] == "sac_compat"
    assert payload["alpha"] == 0.3

    pred = loaded.predict([0.5, 0.3, 0.2, 0.4, 0.1, 0.2])
    assert abs(sum(pred["weights"].values()) - 1.0) < 1e-6
    assert 0.0 <= pred["confidence"] <= 1.0


def test_evaluate_policy_accepts_sac_compat():
    policy = SoftActorCriticCompatPolicy(
        actor_W=[
            [2.0, 0, 0, 0, 0, 0],
            [1.0, 0, 0, 0, 0, 0],
            [0.5, 0, 0, 0, 0, 0],
            [0.2, 0, 0, 0, 0, 0],
            [0.1, 0, 0, 0, 0, 0],
            [0.1, 0, 0, 0, 0, 0],
        ],
        actor_b=[0, 0, 0, 0, 0, 0],
        alpha=0.2,
    )
    sessions = [{
        "ci_curve": [180.0, 400.0, 700.0],
        "tariff_curve": [0.4, 0.8, 1.2],
        "target_kwh": 20.0,
        "max_kwh_per_hour": 10.0,
        "start_hour": 0,
        "deadline_hour": 3,
        "station_distance_km": 2.0,
        "station_availability": 0.8,
        "satisfaction_rating": 4.0,
    }]
    score = evaluate_policy(policy, sessions)
    assert isinstance(score, float)
