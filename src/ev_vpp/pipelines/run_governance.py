"""EV-VPP cross-organization governance pipeline."""

from __future__ import annotations

import json
import os
from dataclasses import asdict

import pandas as pd

from ev_vpp.carbon.accounting import CarbonAccountingService
from ev_vpp.dispatch.bridge import DownstreamBridge
from ev_vpp.governance.client import VPPClient
from ev_vpp.governance.contract import DataUsagePolicy, GovernanceContract
from ev_vpp.paths import RAW_DIR, KG_SCORE_DIR, LEDGER_DIR, REPORT_DIR, ensure_runtime_dirs
from ev_vpp.kg.training import save_json


SITE_CONFIGS = {
    "VPP_01_Commercial": RAW_DIR / "EV_Dataset_Commercial_D01.csv",
    "VPP_02_Highway": RAW_DIR / "EV_Dataset_Highway_D01.csv",
    "VPP_03_Office": RAW_DIR / "EV_Dataset_Office_D01.csv",
    "VPP_04_Residential": RAW_DIR / "EV_Dataset_Residential_D01.csv",
}


def count_extreme_scene(csv_file: str) -> int:
    if not os.path.exists(csv_file):
        return 0
    try:
        df = pd.read_csv(csv_file, usecols=["Weather_Code", "Human_Interference_Flag"])
    except ValueError:
        return 0
    weather_extreme = df["Weather_Code"].fillna(1).astype(int) >= 4
    human_interference = df["Human_Interference_Flag"].fillna(0).astype(int) > 0
    return int((weather_extreme | human_interference).sum())


def count_records(csv_file: str) -> int:
    if not os.path.exists(csv_file):
        return 0
    with open(csv_file, "r", encoding="utf-8") as handle:
        return max(0, sum(1 for _ in handle) - 1)


def load_quality_scores() -> dict[str, float]:
    score_file = KG_SCORE_DIR / "approved_vpp_scores.json"
    if not score_file.exists():
        rejection_file = KG_SCORE_DIR / "model_rejection.json"
        detail = rejection_file.read_text(encoding="utf-8") if rejection_file.exists() else "no approved KG v2 model score"
        raise RuntimeError(f"governance blocked: {detail}")
    raw_scores = json.loads(score_file.read_text(encoding="utf-8"))
    mapped = {}
    for site_id in SITE_CONFIGS:
        for key, value in raw_scores.items():
            if key.split("_")[-1] in site_id:
                mapped[site_id] = float(value)
    if set(mapped) != set(SITE_CONFIGS):
        raise RuntimeError("governance blocked: approved VPP scores are incomplete")
    return mapped


def main() -> None:
    ensure_runtime_dirs()
    ledger_path = LEDGER_DIR / "governance_ledger.jsonl"
    if ledger_path.exists():
        ledger_path.unlink()
    carbon_service = CarbonAccountingService()
    contract = GovernanceContract(
        capacity_threshold=100.0,
        quality_threshold=0.8,
        contribution_priority_weight=carbon_service.policy.priority_contribution_weight,
        carbon_priority_weight=carbon_service.policy.priority_carbon_weight,
    )
    bridge = DownstreamBridge()

    quality_scores = load_quality_scores()
    current_time_s = 45000
    vpp_clients: dict[str, VPPClient] = {}

    for vpp_id, csv_file in SITE_CONFIGS.items():
        client = VPPClient(vpp_id=vpp_id, dataset_path=str(csv_file))
        client.data_quality_score = quality_scores[vpp_id]
        vpp_clients[vpp_id] = client
        policy = DataUsagePolicy(
            scope="仅用于 EV 聚合行为建模、联邦训练、碳足迹核算与调度优先权结算",
            retention_days=30,
            allow_model_training=True,
            allow_carbon_accounting=True,
            raw_data_export_allowed=False,
        )
        contract.register_data_usage_policy(vpp_id, policy)
        contract.attest_record(
            record_type="data_authorization",
            subject_id=vpp_id,
            payload=asdict(policy),
            source=vpp_id,
            permission_scope=policy.scope,
        )
        client.upload_to_contract(contract, current_time_s=current_time_s)

    task = contract.create_training_task(
        participants=list(SITE_CONFIGS.keys()),
        model_version="federated-kg-v2",
        rounds=5,
        local_epochs=1,
        metric_name="dispatchable_recall",
    )
    for vpp_id in SITE_CONFIGS:
        quality = float(vpp_clients[vpp_id].data_quality_score)
        metric_value = max(0.0, 1.0 - quality)
        validation = contract.submit_validation_result(
            task_id=task.task_id,
            vpp_id=vpp_id,
            metric_value=metric_value,
            baseline_metric_value=1.0,
        )
        contract.attest_record(
            record_type="model_validation",
            subject_id=vpp_id,
            payload=validation,
            source="federated_kg",
            permission_scope="模型验证结果存证",
            model_version=task.model_version,
        )

    capacities = {
        vpp_id: vpp_clients[vpp_id].get_realtime_capacity(current_time_s=current_time_s)
        for vpp_id in SITE_CONFIGS
    }
    carbon_records = carbon_service.make_records_from_capacity(
        capacities_kw=capacities,
        grid_green_ratio=0.55,
        duration_h=0.5,
        hour=12,
    )
    carbon_summary = carbon_service.summarize(carbon_records)
    for vpp_id, summary in carbon_summary.items():
        contract.attest_record(
            record_type="carbon_accounting",
            subject_id=vpp_id,
            payload=asdict(summary),
            source="carbon_accounting",
            permission_scope="碳足迹核算与碳效积分发放",
            model_version=task.model_version,
            carbon_credit=summary.total_carbon_points,
            carbon_points=summary.total_carbon_points,
            credit_policy_version=summary.credit_policy_version,
        )

    for vpp_id, csv_file in SITE_CONFIGS.items():
        contract.calculate_contribution_and_settle(
            vpp_id=vpp_id,
            record_count=count_records(str(csv_file)),
            extreme_scene_count=count_extreme_scene(str(csv_file)),
            task_id=task.task_id,
            carbon_priority_score=carbon_summary[vpp_id].carbon_priority_score,
        )

    settlement_payload = {
        vpp_id: asdict(contract.settlement_results[vpp_id])
        for vpp_id in SITE_CONFIGS
    }
    for vpp_id, payload in settlement_payload.items():
        contract.attest_record(
            record_type="settlement",
            subject_id=vpp_id,
            payload=payload,
            source="governance_contract",
            permission_scope="收益分配与调度优先权结算",
        )

    priority_mask = contract.emit_priority_mask(list(SITE_CONFIGS.keys()))
    bridge.sync_constraints(priority_mask)

    output = {
        "Priority_Mask": priority_mask,
        "vpp_order": list(SITE_CONFIGS.keys()),
        "settlement_results": settlement_payload,
        "carbon_summary": {key: asdict(value) for key, value in carbon_summary.items()},
        "ledger_path": str(contract.ledger.ledger_path),
        "ledger_valid": contract.ledger.verify_chain(),
    }
    save_json(output, REPORT_DIR / "settlement_results.json")
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
