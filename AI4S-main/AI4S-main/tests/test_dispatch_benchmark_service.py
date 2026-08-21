"""ev_charging.recsys.serving.dispatch_benchmark_service 单元测试。"""
from __future__ import annotations

import pytest

from ev_charging.recsys.serving.dispatch_benchmark_service import (
    CHARGER_FIELDS,
    NODE_FIELDS,
    DispatchBenchmarkError,
    DispatchBenchmarkService,
)


def test_generate_chargers_full_fields() -> None:
    chargers = DispatchBenchmarkService.generate_charger_states()
    assert len(chargers) == 20
    assert all(all(f in cp for f in CHARGER_FIELDS) for cp in chargers)


def test_generate_nodes_full_fields() -> None:
    nodes = DispatchBenchmarkService.generate_grid_nodes()
    assert len(nodes) == 10
    assert all(all(f in gn for f in NODE_FIELDS) for gn in nodes)


def test_benchmark_pass(tmp_path) -> None:
    service = DispatchBenchmarkService(tmp_path, concurrent_requests=50)
    result = service.run()
    assert result.status == "PASS"
    assert result.charger_fields_complete
    assert result.node_fields_complete
    assert result.errors == 0
    assert result.error_rate_pct == 0.0


def test_invalid_concurrency_raises(tmp_path) -> None:
    with pytest.raises(DispatchBenchmarkError):
        DispatchBenchmarkService(tmp_path, concurrent_requests=0)


def test_latency_stats_present(tmp_path) -> None:
    service = DispatchBenchmarkService(tmp_path, concurrent_requests=10)
    result = service.run()
    for key in ["avg_ms", "p50_ms", "p95_ms", "p99_ms"]:
        assert key in result.latency_stats
        assert result.latency_stats[key] >= 0
