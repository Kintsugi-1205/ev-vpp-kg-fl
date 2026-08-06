"""Integrity and provenance validation for KG v2 assets and models."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ev_vpp.kg.schema import KG_SCHEMA_VERSION, NODE_TYPES, RELATION_TYPES, TEST_DAYS, TRAIN_DAYS, VAL_DAYS
from ev_vpp.paths import KG_DIR, PROJECT_ROOT


def validate_kg() -> dict[str, Any]:
    required = [
        KG_DIR / "nodes.csv", KG_DIR / "edges.csv", KG_DIR / "kg_schema.json",
        KG_DIR / "temporal_5min.csv", KG_DIR / "vehicle_inference.json", KG_DIR / "source_hashes.json",
    ]
    missing = [str(path.relative_to(PROJECT_ROOT)) for path in required if not path.exists()]
    if missing:
        return {"valid": False, "schema_version": KG_SCHEMA_VERSION, "missing_files": missing}

    nodes = pd.read_csv(KG_DIR / "nodes.csv")
    edges = pd.read_csv(KG_DIR / "edges.csv")
    temporal = pd.read_csv(KG_DIR / "temporal_5min.csv", usecols=["Day_ID"])
    node_ids = set(nodes["node_id"].astype(str))
    dangling = edges[~edges["source"].astype(str).isin(node_ids) | ~edges["target"].astype(str).isin(node_ids)]
    duplicate_nodes = int(nodes["node_id"].duplicated().sum())
    duplicate_edges = int(edges["edge_id"].duplicated().sum())
    invalid_types = sorted(set(nodes["node_type"].astype(str)) - set(NODE_TYPES))
    invalid_relations = sorted(set(edges["relation"].astype(str)) - set(RELATION_TYPES))
    days = set(int(value) for value in temporal["Day_ID"].unique())
    expected_days = set(TRAIN_DAYS + VAL_DAYS + TEST_DAYS)
    hashes = json.loads((KG_DIR / "source_hashes.json").read_text(encoding="utf-8"))

    forbidden_references: list[str] = []
    forbidden_tokens = ("src" + "_kg", "archive/" + "kg_backup")
    for path in list((PROJECT_ROOT / "src").rglob("*.py")) + list((PROJECT_ROOT / "configs").rglob("*")):
        if path.is_file():
            try:
                content = path.read_text(encoding="utf-8")
                if any(token in content for token in forbidden_tokens):
                    forbidden_references.append(str(path.relative_to(PROJECT_ROOT)))
            except UnicodeDecodeError:
                pass

    report = {
        "valid": not any([len(dangling), duplicate_nodes, duplicate_edges, invalid_types, invalid_relations, days != expected_days, len(hashes) != 56, forbidden_references]),
        "schema_version": KG_SCHEMA_VERSION,
        "nodes": len(nodes),
        "edges": len(edges),
        "dangling_edges": int(len(dangling)),
        "duplicate_node_ids": duplicate_nodes,
        "duplicate_edge_ids": duplicate_edges,
        "invalid_node_types": invalid_types,
        "invalid_relation_types": invalid_relations,
        "temporal_days": sorted(days),
        "source_file_count": len(hashes),
        "forbidden_runtime_references": sorted(forbidden_references),
    }
    return report


def model_quality_gate(metrics: dict[str, Any]) -> dict[str, Any]:
    requirements = {
        "dispatchable_recall": (float(metrics.get("dispatchable_recall", float("nan"))), 0.80, ">="),
        "false_dispatch_rate": (float(metrics.get("false_dispatch_rate", float("nan"))), 0.25, "<="),
        "margin_r2": (float(metrics.get("margin_r2", float("nan"))), 0.0, ">="),
    }
    checks = {}
    for name, (value, threshold, op) in requirements.items():
        finite = bool(np.isfinite(value))
        passed = finite and (value >= threshold if op == ">=" else value <= threshold)
        checks[name] = {"value": value if finite else None, "threshold": threshold, "operator": op, "passed": passed}
    return {"approved": all(item["passed"] for item in checks.values()), "checks": checks}


def main() -> None:
    report = validate_kg()
    path = KG_DIR / "validation_report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["valid"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
