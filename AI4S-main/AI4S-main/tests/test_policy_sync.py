from __future__ import annotations

import json
from pathlib import Path

from ev_charging.recsys.rl.policy_sync import EdgeCloudPolicySync
from ev_charging.recsys.rl.rl_strategy import RLStrategy


def test_seeds_local_from_bundled_snapshot(tmp_path):
    bundled = tmp_path / "bundled.json"
    bundled.write_text(json.dumps({
        "type": "sac_compat",
        "actor_W": [[0, 0, 0, 0, 0, 0]] * 6,
        "actor_b": [0, 0, 0, 0, 0, 0],
        "alpha": 0.2,
        "dims": ["carbon", "cost", "distance", "availability", "time", "satisfaction"],
    }), encoding="utf-8")
    local = tmp_path / "workspace" / "policy.json"

    sync = EdgeCloudPolicySync(local_path=local, bundled_path=bundled)
    status = sync.status()

    assert local.exists()
    assert status.source == "bundled"
    assert status.synced_at is not None
    assert json.loads(local.read_text(encoding="utf-8"))["type"] == "sac_compat"


def test_cloud_snapshot_still_overrides_seeded_local(tmp_path):
    import os

    bundled = tmp_path / "bundled.json"
    bundled.write_text(json.dumps({
        "type": "sac_compat",
        "actor_W": [[0, 0, 0, 0, 0, 0]] * 6,
        "actor_b": [0, 0, 0, 0, 0, 0],
        "alpha": 0.2,
        "dims": ["carbon", "cost", "distance", "availability", "time", "satisfaction"],
    }), encoding="utf-8")
    cloud = tmp_path / "cloud.json"
    cloud.write_text(json.dumps({
        "type": "sac_compat",
        "actor_W": [[1, 0, 0, 0, 0, 0]] * 6,
        "actor_b": [1, 0, 0, 0, 0, 0],
        "alpha": 0.3,
        "dims": ["carbon", "cost", "distance", "availability", "time", "satisfaction"],
    }), encoding="utf-8")
    local = tmp_path / "workspace" / "policy.json"

    sync = EdgeCloudPolicySync(local_path=local, cloud_path=cloud, bundled_path=bundled)
    cloud_mtime = local.stat().st_mtime + 5
    os.utime(cloud, (cloud_mtime, cloud_mtime))
    status = sync.refresh()

    assert status.source == "cloud"
    assert json.loads(local.read_text(encoding="utf-8"))["alpha"] == 0.3


def test_rl_strategy_loads_seeded_sac_snapshot(tmp_path):
    bundled = tmp_path / "bundled.json"
    bundled.write_text(json.dumps({
        "type": "sac_compat",
        "actor_W": [
            [3.0, 0, 0, 0, 0, 0],
            [0.5, 0, 0, 0, 0, 0],
            [0.2, 0, 0, 0, 0, 0],
            [0.1, 0, 0, 0, 0, 0],
            [0.1, 0, 0, 0, 0, 0],
            [0.1, 0, 0, 0, 0, 0],
        ],
        "actor_b": [0, 0, 0, 0, 0, 0],
        "alpha": 0.2,
        "dims": ["carbon", "cost", "distance", "availability", "time", "satisfaction"],
    }), encoding="utf-8")
    local = tmp_path / "workspace" / "policy.json"
    EdgeCloudPolicySync(local_path=local, bundled_path=bundled)

    strat = RLStrategy(policy_path=str(local), confidence_threshold=0.05)
    weights = strat.recommend_weights({"soc": 1.0, "ci": 300, "tariff": 0.5, "hours_left": 4, "distance": 2, "availability": 0.9})
    assert weights["carbon"] > weights["cost"]
