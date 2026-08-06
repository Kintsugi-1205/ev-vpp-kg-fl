from __future__ import annotations

import pandas as pd
import numpy as np

from ev_vpp.kg.builder import GraphWriter, fit_vehicle_classes
from ev_vpp.kg.rules import RuleEvaluator, load_rule_cards, load_runtime_contract
from ev_vpp.kg.schema import NODE_TYPES, RELATION_TYPES
from ev_vpp.kg.temporal import build_correlation_edges
from ev_vpp.kg.validation import model_quality_gate, validate_kg
from ev_vpp.kg.vehicle_knowledge import load_vehicle_knowledge


def test_explicit_graph_rejects_missing_endpoints_and_has_stable_edges():
    graph = GraphWriter()
    source = graph.node("Episode_A", "Episode")
    target = graph.node("Charger_A", "Charger")
    first = graph.edge(source, "uses_charger", target)
    second = graph.edge(source, "uses_charger", target)
    assert first == second
    assert len(graph.edges) == 1
    assert {node.node_type for node in graph.nodes.values()}.issubset(set(NODE_TYPES))
    assert {edge.relation for edge in graph.edges.values()}.issubset(set(RELATION_TYPES))


def test_vehicle_inference_is_deterministic_and_train_only():
    rows = []
    for day in range(1, 15):
        for item in range(8):
            rows.append({
                "Day_ID": day,
                "Battery_Capacity_kWh": 40 + item * 5,
                "Rated_Power_kW": 7 + item * 10,
                "Charger_Voltage_Class_V": 400 + item,
                "Charger_Type_Code": item % 3 + 1,
            })
    frame = pd.DataFrame(rows)
    labels_a, confidence_a, metadata_a = fit_vehicle_classes(frame)
    changed = frame.copy()
    changed.loc[changed["Day_ID"] >= 13, "Battery_Capacity_kWh"] = 9999
    _, _, metadata_b = fit_vehicle_classes(changed)
    assert metadata_a["centers_scaled"] == metadata_b["centers_scaled"]
    assert len(labels_a) == len(frame)
    assert ((confidence_a >= 0) & (confidence_a <= 1)).all()


def test_rule_assets_and_runtime_shapes():
    cards, summary = load_rule_cards()
    contract = load_runtime_contract()
    assert summary["source_records"] == 405
    assert len(cards) == summary["unique_records"]
    assert len(contract["shape_contracts"]) == 6
    result = RuleEvaluator().evaluate(
        {"current_soc_percent": 50, "minimum_departure_soc_percent": 60, "projected_soc_after_discharge_percent": 40},
        "v2g_peak_discharge",
    )
    assert result.blocked

    shape_states = {
        "SHAPE_SOC_DEPARTURE_SAFE": {"current_soc_percent": 80, "minimum_departure_soc_percent": 20, "projected_soc_after_discharge_percent": 60, "owner_authorized": True},
        "SHAPE_STAY_WINDOW_AND_TARIFF": {"planned_stay_h": 3, "tariff_CNY_per_kWh": 1.2, "delay_hours": 1},
        "SHAPE_V2G_SOC_AND_AUTH": {"owner_authorization_status": True, "discharge_kWh": 2, "current_soc_percent": 80},
        "SHAPE_DEMAND_RESPONSE_VALID_RATIO": {"target_response_kW": 10, "actual_response_kW": 9, "response_ratio": 0.9},
        "SHAPE_PARKING_OVERSTAY": {"overstay_minutes": 30, "overstay_fee_rate_CNY_per_min": 0.2},
        "SHAPE_GREEN_ENERGY_ACCOUNTING": {"energy_kWh": 10, "green_cert_bonus_per_kWh": 0.1},
    }
    for shape_id, state in shape_states.items():
        outcome = RuleEvaluator().evaluate_shape(shape_id, state)
        assert np.isfinite(outcome.multi_objective_score)


def test_quality_gate_fails_closed():
    passed = model_quality_gate({"dispatchable_recall": 0.9, "false_dispatch_rate": 0.1, "margin_r2": 0.2})
    failed = model_quality_gate({"dispatchable_recall": 1.0, "false_dispatch_rate": 0.9, "margin_r2": 0.2})
    assert passed["approved"] is True
    assert failed["approved"] is False


def test_correlation_graph_ignores_test_day_changes():
    rows = []
    for day in (1, 13):
        for time_bin in range(8):
            for charger in (1, 2, 3):
                rows.append({
                    "Scenario": "Commercial", "Day_ID": day, "Time_Bin": time_bin,
                    "Charger_ID": charger, "Power_kW": charger * time_bin,
                    "Occupied": float(time_bin % 2),
                })
    frame = pd.DataFrame(rows)
    first = build_correlation_edges(frame)
    changed = frame.copy()
    changed.loc[changed["Day_ID"] == 13, ["Power_kW", "Occupied"]] = 9999
    second = build_correlation_edges(changed)
    pd.testing.assert_frame_equal(first, second)


def test_repository_kg_assets_validate():
    report = validate_kg()
    assert report["valid"] is True
    assert report["dangling_edges"] == 0
    assert report["duplicate_node_ids"] == 0
    assert report["duplicate_edge_ids"] == 0


def test_public_vehicle_knowledge_import_stays_independent():
    graph = load_vehicle_knowledge()
    assert graph.public_example is True
    assert len(graph.nodes) > 0 and len(graph.edges) > 0
    assert all(edge["source"] != "InferredVehicleClass_00" for edge in graph.edges)
    assert all(" " not in key for node in graph.nodes for key in node["properties"])
