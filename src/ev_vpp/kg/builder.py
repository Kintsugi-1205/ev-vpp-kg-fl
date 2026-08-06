"""Build the canonical KG v2 from repository episodes and static rule assets."""

from __future__ import annotations

import json
import math
from dataclasses import asdict

import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler

from ev_vpp.data_pipeline import episodes
from ev_vpp.kg.rules import load_rule_cards, load_runtime_contract
from ev_vpp.kg.schema import (
    KG_SCHEMA_VERSION,
    NODE_TYPES,
    RELATION_TYPES,
    TRAIN_DAYS,
    EdgeRecord,
    NodeRecord,
    stable_id,
)
from ev_vpp.kg.temporal import build_temporal_assets
from ev_vpp.paths import CONFIG_DIR, EPISODE_DIR, KG_DIR, PROJECT_ROOT


EPISODE_PATH = EPISODE_DIR / "episode_all.csv"
VEHICLE_FEATURES = [
    "Battery_Capacity_kWh", "Rated_Power_kW", "Charger_Voltage_Class_V", "Charger_Type_Code"
]


class GraphWriter:
    def __init__(self) -> None:
        self.nodes: dict[str, NodeRecord] = {}
        self.edges: dict[str, EdgeRecord] = {}

    def node(self, node_id: str, node_type: str, *, scenario: str = "", provenance: str = "main_raw", **attrs) -> str:
        if node_type not in NODE_TYPES:
            raise ValueError(f"unknown node type: {node_type}")
        record = NodeRecord(
            node_id=node_id,
            node_type=node_type,
            scenario=scenario,
            provenance=provenance,
            attributes_json=json.dumps(attrs, ensure_ascii=False, sort_keys=True),
        )
        existing = self.nodes.get(node_id)
        if existing is not None and existing.node_type != node_type:
            raise ValueError(f"node id collision: {node_id}")
        self.nodes.setdefault(node_id, record)
        return node_id

    def edge(self, source: str, relation: str, target: str, *, weight=1.0, confidence=1.0, provenance="main_raw", **attrs) -> str:
        if relation not in RELATION_TYPES:
            raise ValueError(f"unknown relation type: {relation}")
        if source not in self.nodes or target not in self.nodes:
            raise ValueError(f"edge endpoint missing: {source} -> {target}")
        edge_id = stable_id("Edge", relation, source, target)
        self.edges[edge_id] = EdgeRecord(
            edge_id=edge_id,
            source=source,
            relation=relation,
            target=target,
            weight=float(weight),
            confidence=float(confidence),
            provenance=provenance,
            attributes_json=json.dumps(attrs, ensure_ascii=False, sort_keys=True),
        )
        return edge_id


def fit_vehicle_classes(frame: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, dict[str, object]]:
    values = frame[VEHICLE_FEATURES].astype(float).to_numpy()
    train_mask = frame["Day_ID"].isin(TRAIN_DAYS).to_numpy()
    scaler = StandardScaler().fit(values[train_mask])
    scaled = scaler.transform(values)
    centers = _fit_kmeans(scaled[train_mask], k=8, seed=42, n_init=10)
    labels = np.argmin(((scaled[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2), axis=1)
    distances = np.linalg.norm(scaled - centers[labels], axis=1)
    train_distances = distances[train_mask]
    p95 = float(np.percentile(train_distances, 95)) if len(train_distances) else 1.0
    confidence = np.clip(1.0 - distances / max(p95, 1e-9), 0.0, 1.0)
    metadata = {
        "algorithm": "KMeans",
        "k": 8,
        "seed": 42,
        "n_init": 10,
        "implementation": "numpy_lloyd_kmeans++",
        "features": VEHICLE_FEATURES,
        "fit_days": list(TRAIN_DAYS),
        "scaler_mean": scaler.mean_.tolist(),
        "scaler_scale": scaler.scale_.tolist(),
        "centers_scaled": centers.tolist(),
        "train_distance_p95": p95,
    }
    return labels, confidence, metadata


def _fit_kmeans(values: np.ndarray, *, k: int, seed: int, n_init: int, max_iter: int = 300) -> np.ndarray:
    """Deterministic NumPy KMeans with KMeans++ initialization.

    This avoids platform-specific OpenMP crashes observed in the native sklearn
    kernel while preserving the fixed KMeans(k=8, seed=42) contract.
    """
    values = np.asarray(values, dtype=np.float64)
    if len(values) < k:
        raise ValueError(f"KMeans requires at least {k} training samples")
    best_centers = None
    best_inertia = float("inf")
    for init_index in range(n_init):
        rng = np.random.default_rng(seed + init_index)
        centers = [values[int(rng.integers(len(values)))].copy()]
        closest_sq = ((values - centers[0]) ** 2).sum(axis=1)
        while len(centers) < k:
            total = float(closest_sq.sum())
            if total <= 0:
                candidate = next(index for index in range(len(values)) if not any(np.array_equal(values[index], center) for center in centers))
            else:
                candidate = int(rng.choice(len(values), p=closest_sq / total))
            centers.append(values[candidate].copy())
            closest_sq = np.minimum(closest_sq, ((values - centers[-1]) ** 2).sum(axis=1))
        centers_array = np.asarray(centers)
        for _ in range(max_iter):
            squared = ((values[:, None, :] - centers_array[None, :, :]) ** 2).sum(axis=2)
            labels = np.argmin(squared, axis=1)
            updated = centers_array.copy()
            for cluster in range(k):
                members = values[labels == cluster]
                if len(members):
                    updated[cluster] = members.mean(axis=0)
                else:
                    updated[cluster] = values[int(np.argmax(np.min(squared, axis=1)))]
            if np.allclose(updated, centers_array, rtol=0.0, atol=1e-8):
                centers_array = updated
                break
            centers_array = updated
        inertia = float(np.min(((values[:, None, :] - centers_array[None, :, :]) ** 2).sum(axis=2), axis=1).sum())
        if inertia < best_inertia:
            best_inertia = inertia
            best_centers = centers_array.copy()
    assert best_centers is not None
    return best_centers


def _episode_nodes(
    graph: GraphWriter,
    frame: pd.DataFrame,
    labels: np.ndarray,
    confidence: np.ndarray,
    distances: np.ndarray,
    vehicle_metadata: dict[str, object],
) -> None:
    region = graph.node("Region_UNSPECIFIED", "Region", provenance="explicit_unknown", country="CN")
    for class_idx in range(8):
        graph.node(
            stable_id("InferredVehicleClass", f"{class_idx:02d}"), "InferredVehicleClass",
            provenance="train_kmeans", inference_only=True,
            center_scaled=vehicle_metadata["centers_scaled"][class_idx], feature_order=VEHICLE_FEATURES,
        )

    carbon_policy = json.loads((CONFIG_DIR / "carbon_credit_policy.json").read_text(encoding="utf-8"))
    carbon_factor = float(carbon_policy["regional_baseline_ci_g_per_kwh"]["national"])

    for idx, row in frame.iterrows():
        scenario = str(row["Scenario"])
        grid = graph.node(stable_id("GridNode", scenario), "GridNode", scenario=scenario, provenance="derived_logical_topology")
        vpp = graph.node(stable_id("VPP", scenario), "VPP", scenario=scenario, provenance="derived_logical_topology")
        station = graph.node(stable_id("Station", scenario), "Station", scenario=scenario, provenance="derived_logical_topology")
        charger = graph.node(
            stable_id("Charger", scenario, f"{int(row['Charger_ID']):02d}"), "Charger", scenario=scenario,
            charger_id=int(row["Charger_ID"]), rated_power_kw=float(row["Rated_Power_kW"]),
        )
        episode_id = graph.node(
            stable_id("Episode", row["Episode_Key"]), "Episode", scenario=scenario,
            episode_key=str(row["Episode_Key"]), day_id=int(row["Day_ID"]), flexible_label=int(row["Flexible_Label"]),
        )
        session = graph.node(stable_id("VehicleSession", row["Episode_Key"]), "VehicleSession", scenario=scenario, provenance="anonymous_episode")
        charging = graph.node(stable_id("ChargingEvent", row["Episode_Key"]), "ChargingEvent", scenario=scenario, energy_kwh=float(row["Energy_Actual_kWh"]))
        parking = graph.node(stable_id("ParkingEvent", row["Episode_Key"]), "ParkingEvent", scenario=scenario, overstay_h=float(row["Overstay_h"]))
        carbon = graph.node(stable_id("CarbonRecord", row["Episode_Key"]), "CarbonRecord", scenario=scenario, provenance="derived_from_energy", energy_kwh=float(row["Energy_Actual_kWh"]))
        day = graph.node(stable_id("Day", scenario, f"D{int(row['Day_ID']):02d}"), "Day", scenario=scenario, day_id=int(row["Day_ID"]))
        time_slot = graph.node(
            stable_id("TimeSlot", scenario, f"D{int(row['Day_ID']):02d}", f"T{int(float(row['Start_Hour']) * 12):03d}"),
            "TimeSlot", scenario=scenario, start_hour=float(row["Start_Hour"]),
        )
        tariff = graph.node(stable_id("TariffPeriod", row["Tariff_Period"]), "TariffPeriod", tariff_period=str(row["Tariff_Period"]))
        charger_type = graph.node(stable_id("ChargerType", int(row["Charger_Type_Code"])), "ChargerType", code=int(row["Charger_Type_Code"]))
        soc_bucket = int(float(row["Initial_SOC_percent"]) // 10 * 10)
        soc_level = graph.node(stable_id("SOCLevel", f"{soc_bucket:02d}_{min(soc_bucket + 9, 100):02d}"), "SOCLevel", minimum=soc_bucket, maximum=min(soc_bucket + 9, 100))
        weather = graph.node(stable_id("Weather", int(row["Weather_Code"])), "Weather", code=int(row["Weather_Code"]))
        day_type = graph.node(stable_id("DayType", int(row["DayType_Code"])), "DayType", code=int(row["DayType_Code"]))
        flex_name = "dispatchable" if int(row["Dispatchable_Flexible_Label"]) else ("flexible" if int(row["Flexible_Label"]) else "inflexible")
        flex_class = graph.node(stable_id("FlexibilityClass", flex_name), "FlexibilityClass", label=flex_name)
        vehicle_class = stable_id("InferredVehicleClass", f"{int(labels[idx]):02d}")

        graph.edge(grid, "located_in", region, provenance="derived_logical_topology")
        graph.edge(vpp, "connected_to", grid, provenance="derived_logical_topology")
        graph.edge(station, "aggregated_by", vpp, provenance="derived_logical_topology")
        graph.edge(charger, "located_in", station, provenance="derived_logical_topology")
        graph.edge(episode_id, "uses_charger", charger)
        graph.edge(episode_id, "has_vehicle_session", session)
        graph.edge(
            session, "inferred_as", vehicle_class, confidence=float(confidence[idx]), provenance="train_kmeans",
            feature_basis={name: float(row[name]) for name in VEHICLE_FEATURES},
            center_distance=float(distances[idx]), data_version=KG_SCHEMA_VERSION,
            train_distance_p95=float(vehicle_metadata["train_distance_p95"]),
        )
        graph.edge(charging, "describes", episode_id)
        graph.edge(parking, "describes", episode_id)
        graph.edge(carbon, "accounts_for", charging, provenance="derived_from_energy")
        graph.edge(episode_id, "occurs_on", day)
        graph.edge(episode_id, "starts_at", time_slot)
        graph.edge(episode_id, "uses_tariff", tariff)
        graph.edge(charger, "has_charger_type", charger_type)
        graph.edge(session, "has_soc_level", soc_level)
        graph.edge(episode_id, "has_weather", weather)
        graph.edge(episode_id, "has_day_type", day_type)
        graph.edge(episode_id, "classified_as", flex_class)
        if int(row["Human_Interference_Flag"]) > 0:
            demand_response = graph.node(
                stable_id("DemandResponseEvent", row["Episode_Key"]), "DemandResponseEvent",
                scenario=scenario, provenance="main_raw_interference_flag",
            )
            graph.edge(demand_response, "affects", episode_id)

        # Enrich the carbon record without asserting a physical location or unversioned factor.
        graph.nodes[carbon] = NodeRecord(
            node_id=carbon, node_type="CarbonRecord", scenario=scenario, provenance="derived_from_energy",
            attributes_json=json.dumps({
                "energy_kwh": float(row["Energy_Actual_kWh"]),
                "estimated_carbon_kg": float(row["Energy_Actual_kWh"]) * carbon_factor / 1000.0,
                "factor_version": carbon_policy["factor_version"],
                "factor_g_per_kwh": carbon_factor,
            }, ensure_ascii=False, sort_keys=True),
        )


def _rule_nodes(graph: GraphWriter) -> dict[str, int]:
    cards, summary = load_rule_cards()
    profile = graph.node("DispatchPolicyProfile_v2", "DispatchPolicyProfile", provenance="migrated_static_asset")
    for _, row in cards.iterrows():
        node = graph.node(
            stable_id("PolicyRule", row["record_id"], row["canonical_text_hash"][:12]),
            "PolicyRule",
            provenance="migrated_static_asset",
            record_id=row["record_id"],
            title=row.get("rule_title", ""),
            canonical_text=row.get("rule_text_canonical", ""),
            source_title=row.get("source_title", ""),
            confidence=row.get("confidence", ""),
            canonical_text_hash=row["canonical_text_hash"],
        )
        graph.edge(profile, "contains_rule", node, provenance="migrated_static_asset")
    return summary


def build_kg() -> dict[str, object]:
    if not EPISODE_PATH.exists():
        episodes.main()
    frame = pd.read_csv(EPISODE_PATH).reset_index(drop=True)
    labels, confidence, vehicle_metadata = fit_vehicle_classes(frame)
    values = frame[VEHICLE_FEATURES].astype(float).to_numpy()
    scaled = (values - np.asarray(vehicle_metadata["scaler_mean"])) / np.asarray(vehicle_metadata["scaler_scale"])
    centers = np.asarray(vehicle_metadata["centers_scaled"])
    distances = np.linalg.norm(scaled - centers[labels], axis=1)
    graph = GraphWriter()
    _episode_nodes(graph, frame, labels, confidence, distances, vehicle_metadata)
    rule_summary = _rule_nodes(graph)
    temporal, correlation_edges, hashes = build_temporal_assets()
    for row in correlation_edges.to_dict("records"):
        edge = EdgeRecord(**row)
        if edge.source in graph.nodes and edge.target in graph.nodes:
            graph.edges[edge.edge_id] = edge

    nodes = pd.DataFrame([asdict(item) for item in graph.nodes.values()]).sort_values(["node_type", "node_id"])
    edges = pd.DataFrame([asdict(item) for item in graph.edges.values()]).sort_values(["relation", "source", "target"])
    KG_DIR.mkdir(parents=True, exist_ok=True)
    nodes.to_csv(KG_DIR / "nodes.csv", index=False)
    edges.to_csv(KG_DIR / "edges.csv", index=False)
    edges[["source", "relation", "target"]].to_csv(KG_DIR / "triples.csv", index=False)
    frame.assign(node_id=frame["Episode_Key"].map(lambda value: stable_id("Episode", value))).to_csv(
        KG_DIR / "episode_node_attributes.csv", index=False
    )
    schema = {
        "version": KG_SCHEMA_VERSION,
        "node_types": list(NODE_TYPES),
        "relation_types": list(RELATION_TYPES),
        "node_columns": list(NodeRecord.__dataclass_fields__),
        "edge_columns": list(EdgeRecord.__dataclass_fields__),
        "runtime_contract": load_runtime_contract(),
    }
    (KG_DIR / "kg_schema.json").write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
    (KG_DIR / "vehicle_inference.json").write_text(json.dumps(vehicle_metadata, indent=2), encoding="utf-8")
    summary = {
        "schema_version": KG_SCHEMA_VERSION,
        "episodes": len(frame),
        "nodes": len(nodes),
        "edges": len(edges),
        "temporal_rows": len(temporal),
        "correlation_edges": len(correlation_edges),
        "raw_source_files": len(hashes),
        "rule_assets": rule_summary,
        "node_type_counts": nodes["node_type"].value_counts().sort_index().to_dict(),
        "relation_counts": edges["relation"].value_counts().sort_index().to_dict(),
    }
    (KG_DIR / "kg_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    summary = build_kg()
    print(f"Wrote KG v2 to {KG_DIR.relative_to(PROJECT_ROOT)}")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
