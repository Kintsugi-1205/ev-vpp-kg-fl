from __future__ import annotations

import json
from pathlib import Path

from vpp_kg.dashboard import build_dashboard_payload, load_v31_benchmark, render_static_dashboard
from vpp_kg.config import DATASET_ROOT, KGV4_ROOT, RuntimeConfig


def test_v31_benchmark_is_frozen_and_exact() -> None:
    benchmark = load_v31_benchmark()
    tracks = benchmark["tracks"]
    assert tracks["centralized"]["mrr"] == 0.942137598991394
    assert tracks["strict_dp_fedavg"]["mrr"] == 0.004697458905657112
    assert tracks["strict_dp_proposed"]["mrr"] == 0.9414604842662812
    assert tracks["strict_dp_proposed"]["hits_at_10"] == 1.0
    assert benchmark["comparison"]["strict_dp_mrr_gap_percent"] == 0.0718700459293609


def test_static_dashboard_has_embedded_data_and_no_network_dependency() -> None:
    page = render_static_dashboard(
        {
            "schema_version": "kgv4-dashboard-3.0",
            "dashboard_metadata": {"mode": "static"},
            "v31_model_comparison": load_v31_benchmark(),
        }
    )
    assert '<script id="dashboard-data" type="application/json">' in page
    assert "fetch(" not in page
    assert "http://" not in page
    assert "https://" not in page
    assert "cdn." not in page
    assert "0.942137598991394" in page
    assert "0.9414604842662812" in page
    assert "KGv4 当前指标属于 ST-GNN" in page


def test_dashboard_payload_is_resilient_to_missing_artifacts(tmp_path: Path) -> None:
    output_root = KGV4_ROOT / "runs" / "test-dashboard-missing-artifacts"
    checkpoint_root = KGV4_ROOT / "checkpoints" / "test-dashboard-missing-artifacts"
    config = RuntimeConfig(dataset_root=DATASET_ROOT, output_root=output_root, checkpoint_root=checkpoint_root)
    payload = build_dashboard_payload(config)
    assert payload["dashboard_metadata"]["mode"] == "static"
    assert payload["v31_model_comparison"]["benchmark_id"] == "v31-kg-relation-completion"
    json.dumps(payload, ensure_ascii=False)
