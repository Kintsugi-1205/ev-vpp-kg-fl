from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

from ev_vpp.governance.ledger import BlockchainLedger
from ev_vpp.governance.attestation import AttestationPayload
from ev_vpp.governance.contribution import ContributionInput, ContributionScorer
from ev_vpp.governance.settlement import SettlementResult, ValueSettlement


@dataclass
class DataUsagePolicy:
    """数据使用授权策略。"""

    scope: str
    retention_days: int
    allow_model_training: bool
    allow_carbon_accounting: bool
    raw_data_export_allowed: bool = False


@dataclass
class TrainingTask:
    """智能合约下发的联邦训练任务。"""

    task_id: str
    model_version: str
    participants: List[str]
    rounds: int
    local_epochs: int
    metric_name: str
    created_at: float
    status: str = "CREATED"


class GovernanceContract:
    def __init__(
        self,
        capacity_threshold=100.0,
        quality_threshold=0.8,
        ledger: Optional[BlockchainLedger] = None,
        settlement_priority_threshold: float = 0.55,
        contribution_priority_weight: float = 0.7,
        carbon_priority_weight: float = 0.3,
    ):
        # 容量门槛：VPP 聚合商可调容量需大于此值才可能获得调度资格。
        self.capacity_threshold = capacity_threshold
        # 数据质量门槛：联邦学习模型评估分数需大于此值，用于防范搭便车行为。
        self.quality_threshold = quality_threshold
        # 存储各注册 VPP 的结构化状态。
        self.vpp_registry: Dict[str, Dict[str, Any]] = {}
        # 数据使用授权登记表。
        self.data_policies: Dict[str, DataUsagePolicy] = {}
        # 训练任务登记表。
        self.training_tasks: Dict[str, TrainingTask] = {}
        # 验证结果登记表。
        self.validation_results: Dict[str, Dict[str, Any]] = {}
        # 权益结算登记表。
        self.settlement_results: Dict[str, SettlementResult] = {}
        # 本地链式账本，用于固化治理过程。
        self.ledger = ledger or BlockchainLedger()
        self.contribution_scorer = ContributionScorer()
        self.value_settlement = ValueSettlement(
            priority_threshold=settlement_priority_threshold,
            contribution_priority_weight=contribution_priority_weight,
            carbon_priority_weight=carbon_priority_weight,
        )

    def verify_and_record(self, vpp_id, vpp_capacity, data_quality_score):
        """
        [子任务1.2] 上链与验证：接收VPP提交的数据并生成优先权代币 [cite: 10, 11]
        通过比对容量容量和数据质量门槛，生成对应的 priority_token (布尔状态)。
        如果条件满足，具有对应的调度优先权。
        """
        # 核心逻辑：判断是否满足优先调度权条件，均需满足
        has_priority = (data_quality_score > self.quality_threshold and
                        vpp_capacity >= self.capacity_threshold)

        # 缓存当前评估周期的VPP状态指标
        self.vpp_registry[vpp_id] = {
            "capacity": vpp_capacity,
            "quality": data_quality_score,
            "base_eligible": has_priority,
            "priority_token": has_priority
        }
        self.ledger.append_transaction(
            "DATA_CONTRIBUTION",
            {
                "vpp_id": vpp_id,
                "capacity_kw": float(vpp_capacity),
                "data_quality_score": float(data_quality_score),
                "priority_token": bool(has_priority),
            },
        )
        return has_priority

    def emit_priority_mask(self, vpp_order_list):
        """
        [子任务1.2] 输出至下游：生成一维数组 Priority_Mask
        按照指定 VPP ID 顺序，将内部注册表的优先权转化为纯数字数组，传递给环境。
        """
        # 遍历要求的 VPP 列表，如果 priority_token 为 True 则记为 1，否则为 0
        mask = [1 if self.vpp_registry.get(vid, {}).get("priority_token") else 0
                for vid in vpp_order_list]
        self.ledger.append_transaction(
            "PRIORITY_MASK",
            {"vpp_order": vpp_order_list, "priority_mask": mask},
        )
        return mask

    def register_data_usage_policy(self, vpp_id: str, policy: DataUsagePolicy) -> None:
        """登记 VPP 数据使用范围，明确数据只能用于哪些任务。"""
        self.data_policies[vpp_id] = policy
        self.ledger.append_transaction(
            "DATA_USAGE_POLICY",
            {"vpp_id": vpp_id, "policy": asdict(policy)},
        )

    def attest_record(
        self,
        *,
        record_type: str,
        subject_id: str,
        payload: Dict[str, Any],
        source: str,
        permission_scope: str,
        model_version: Optional[str] = None,
        carbon_credit: Optional[float] = None,
        carbon_points: Optional[float] = None,
        credit_policy_version: Optional[str] = None,
    ) -> AttestationPayload:
        """Record a privacy-preserving attestation hash for data, carbon, credit, or settlement outputs."""
        attestation = AttestationPayload.create(
            record_type=record_type,
            subject_id=subject_id,
            payload=payload,
            source=source,
            permission_scope=permission_scope,
            model_version=model_version,
            carbon_credit=carbon_credit,
            carbon_points=carbon_points,
            credit_policy_version=credit_policy_version,
        )
        self.ledger.append_transaction("ATTESTATION", attestation.to_ledger_payload())
        return attestation

    def create_training_task(
        self,
        participants: List[str],
        model_version: str = "kg-v1",
        rounds: int = 10,
        local_epochs: int = 2,
        metric_name: str = "mae",
    ) -> TrainingTask:
        """由合约创建并固化联邦训练任务。"""
        task = TrainingTask(
            task_id=f"task-{uuid.uuid4().hex[:10]}",
            model_version=model_version,
            participants=participants,
            rounds=rounds,
            local_epochs=local_epochs,
            metric_name=metric_name,
            created_at=time.time(),
        )
        self.training_tasks[task.task_id] = task
        self.ledger.append_transaction("TRAINING_TASK", asdict(task))
        return task

    def submit_validation_result(
        self,
        task_id: str,
        vpp_id: str,
        metric_value: float,
        baseline_metric_value: Optional[float] = None,
        passed: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """提交模型验证结果，并计算相对基线的改进幅度。"""
        if passed is None:
            passed = metric_value <= baseline_metric_value if baseline_metric_value is not None else True
        improvement = 0.0
        if baseline_metric_value and baseline_metric_value > 0:
            # MAE/MSE 越低越好，因此用基线误差下降比例作为模型收益。
            improvement = max(0.0, (baseline_metric_value - metric_value) / baseline_metric_value)

        result = {
            "task_id": task_id,
            "vpp_id": vpp_id,
            "metric_value": float(metric_value),
            "baseline_metric_value": baseline_metric_value,
            "validation_improvement": round(improvement, 4),
            "passed": bool(passed),
        }
        self.validation_results[f"{task_id}:{vpp_id}"] = result
        self.ledger.append_transaction("VALIDATION_RESULT", result)
        return result

    def calculate_contribution_and_settle(
        self,
        vpp_id: str,
        record_count: int,
        extreme_scene_count: int = 0,
        task_id: Optional[str] = None,
        carbon_priority_score: float | None = None,
    ) -> SettlementResult:
        """计算贡献分并完成收益、优先权、碳核算额度结算。"""
        state = self.vpp_registry.get(vpp_id, {})
        policy = self.data_policies.get(vpp_id)
        state["base_eligible"] = bool(
            state.get("base_eligible", False)
            and policy is not None
            and policy.allow_carbon_accounting
        )
        validation_improvement = 0.0
        if task_id is not None:
            validation_improvement = self.validation_results.get(f"{task_id}:{vpp_id}", {}).get(
                "validation_improvement",
                0.0,
            )

        contribution = self.contribution_scorer.score(
            ContributionInput(
                vpp_id=vpp_id,
                record_count=record_count,
                data_quality_score=float(state.get("quality", 0.0)),
                extreme_scene_count=extreme_scene_count,
                validation_improvement=validation_improvement,
                capacity_kw=float(state.get("capacity", 0.0)),
            )
        )

        # 先临时写入贡献分，随后用全体贡献分之和计算收益比例。
        state["contribution_score"] = contribution.score
        state["carbon_priority_score"] = carbon_priority_score
        self.vpp_registry[vpp_id] = state
        self._resettle_all_vpps()
        settlement = self.settlement_results[vpp_id]

        self.ledger.append_transaction(
            "REWARD_SETTLEMENT",
            {
                "vpp_id": vpp_id,
                "contribution": asdict(contribution),
                "settlement": asdict(settlement),
                "settlement_amount": self.value_settlement.settle_amount(settlement),
            },
        )
        return settlement

    def _resettle_all_vpps(self) -> None:
        """所有 VPP 贡献分更新后，统一归一化收益比例。"""
        total_score = sum(float(v.get("contribution_score", 0.0)) for v in self.vpp_registry.values())
        for registered_vpp_id, state in self.vpp_registry.items():
            contribution_score = float(state.get("contribution_score", 0.0))
            settlement = self.value_settlement.settle(
                registered_vpp_id,
                contribution_score,
                total_score,
                carbon_priority_score=state.get("carbon_priority_score"),
                base_eligible=bool(state.get("base_eligible", False)),
            )
            self.settlement_results[registered_vpp_id] = settlement
            state["priority_token"] = settlement.priority_token
            state["priority_credit"] = settlement.priority_credit
