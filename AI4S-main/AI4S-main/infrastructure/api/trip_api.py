"""行程闭环 API — 选站导航结束后的「碳核算 → 存证 → 积分」一站式端点。

POST /trip/complete（由 scripts/carbon_api_server.py 以 /api 前缀挂载，
供 WebUI StationCards 在导航结束后自动调用）：

  1. 碳核算：确定性模拟本次充电会话的碳强度区间（真实系统应来自充电桩
     遥测 + LCA 引擎），grade_credit_ci_based 评级并按等级折算 credited_kg；
  2. 防双计：generate_unique_credit_id 确定性派生 credit_id，
     register_credit 写 append-only 注册表，同一行程重复提交拒绝重发；
  3. 存证：anchor_credit_records 把信用记录锚定到 Merkle 块账本
     （链上 root 可用 carbon_trust.trust.verify 独立验证）；
  4. 积分：carbon_to_points 换算后 CreditContract.issue 入账，与
     /carbon/summary 共用同一积分账本，面板余额实时可见。

依赖注入：init_trip_dependencies(registry_dir=..., chain_path=...)
供测试 / 启动脚本重定向注册表与块账本路径（对齐 carbon_api 约定）。
"""

from __future__ import annotations

import hashlib
import os
import random
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from infrastructure.api import carbon_api
from carbon_trust.credit.anti_double_count import generate_unique_credit_id, register_credit
from carbon_trust.credit.baselines import (
    SCENARIO_BASELINE_G_PER_KWH as _SCENARIO_BASELINE_G_PER_KWH,
    COAL_BASELINE_G_PER_KWH as _COAL_BASELINE_G_PER_KWH,
)
from carbon_trust.credit.contract.credit_contract import CreditContract
from carbon_trust.credit.grading import grade_credit_ci_based
from carbon_trust.credit.points.conversion import carbon_to_points
from carbon_trust.trust.ledger.anchor import anchor_credit_records
from ev_charging.recsys.ci_forecast import get_provider
from infrastructure.core.envelope import ApiEnvelope, ErrorCode

router = APIRouter(tags=["trip"])

# 分时 CI 查表（谷150/平350/峰520 g/kWh），与推荐链路同源
_CI_PROVIDER = get_provider()

# ---------------------------------------------------------------------------
# Dependency injection (module-level, 对齐 carbon_api 约定)
# ---------------------------------------------------------------------------

_DEFAULT_REGISTRY_DIR = "carbon_trust/trust/credit_registry"
_DEFAULT_CHAIN_PATH = "carbon_trust/trust/credit_registry/anchor_chain.jsonl"

_registry_dir: str = _DEFAULT_REGISTRY_DIR
_chain_path: str = _DEFAULT_CHAIN_PATH


def init_trip_dependencies(
    registry_dir: str = _DEFAULT_REGISTRY_DIR,
    chain_path: str = _DEFAULT_CHAIN_PATH,
) -> None:
    """注入注册表目录与块账本路径（测试 / app startup 调用）。"""
    global _registry_dir, _chain_path
    _registry_dir = registry_dir
    _chain_path = chain_path


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class TripCompleteRequest(BaseModel):
    user: str = Field(min_length=1)
    station_name: str = Field(min_length=1)
    distance_km: float = Field(default=0.0, ge=0)
    energy_kwh: float = Field(default=30.0, gt=0, le=200)
    started_at: str = Field(default="", description="导航开始时刻（ISO8601）")
    ended_at: str = Field(default="", description="导航结束时刻（ISO8601）")
    # 真实遥测（可选）：缺失 → 走 _simulate_session 模拟；存在 → 走 realtime_engine LCA
    # TRIP_MODE=demo 强制模拟（演示 / 缺数据兜底）。字段约定见
    # carbon_trust.engine.realtime_engine.account_from_telemetry。
    telemetry: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "充电桩遥测：ci_series / ci_mean / ci_low / ci_high / green_ratio。"
            "缺省时按分时 CI 查表 + 站级偏移确定性模拟。"
        ),
    )


# ---------------------------------------------------------------------------
# 碳核算（确定性会话模拟）
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _charge_hour(ended_at: str) -> int:
    """开充时段小时：取导航结束（到站即充）的本地时刻，解析失败回退当前。"""
    try:
        dt = datetime.fromisoformat(ended_at.replace("Z", "+00:00"))
    except ValueError:
        return datetime.now().astimezone().hour
    if dt.tzinfo is None:
        return dt.hour
    return dt.astimezone().hour


def _simulate_session(station_name: str, energy_kwh: float, hour: int) -> dict:
    """按「时段基准 CI + 站级偏移」确定性模拟充电会话碳参数。

    真实系统中 ci/green_ratio 来自充电桩遥测与 LCA 引擎（Monte Carlo CI95）。
    这里时段基准取分时 CI 查表（体现电网风光出力随时段波动：谷电低碳、
    峰电高碳），站级偏移用站名 hash 播种（体现站点绿电采购/线损差异）；
    同站同时段 → 同结果，保证卡片预估与结算口径一致。
    """
    base = _CI_PROVIDER.get_ci(hour, "shanghai_public")
    seed = int(hashlib.sha256(station_name.encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    ci_mean = base.ci_g_kwh + rng.random() * 230.0  # 时段基准 + 站级偏移 0-230
    ci_half = 25.0 + rng.random() * 40.0            # CI95 半宽
    green_ratio = round(
        min(0.95, max(0.05, base.green_ratio + (rng.random() - 0.5) * 0.2)), 2
    )
    # 积分口径：对比场景均值（额外性）；煤电口径仅供文案展示
    saved_kg = energy_kwh * max(0.0, _SCENARIO_BASELINE_G_PER_KWH - ci_mean) / 1000.0
    coal_saved_kg = energy_kwh * max(0.0, _COAL_BASELINE_G_PER_KWH - ci_mean) / 1000.0
    return {
        "ci_mean": round(ci_mean, 1),
        "ci_low": round(ci_mean - ci_half, 1),
        "ci_high": round(ci_mean + ci_half, 1),
        "green_ratio": green_ratio,
        "saved_kg": round(saved_kg, 4),
        "coal_saved_kg": round(coal_saved_kg, 4),
    }


def _episode_id(user: str, station_name: str, started_at: str) -> int:
    """行程级确定性 episode id（用户+站点+开始时刻）。"""
    raw = f"{user}:{station_name}:{started_at}"
    return int(hashlib.sha256(raw.encode()).hexdigest()[:8], 16)


def _account_session(req: "TripCompleteRequest", hour: int) -> dict:
    """核算分发器：有真实遥测走 LCA，否则（演示/缺数）走 _simulate_session。

    - ``TRIP_MODE=demo`` 强制模拟（兼容演示 / 离线测试）；
    - ``req.telemetry`` 非空 → 调 ``realtime_engine.account_from_telemetry``；
    - 输出字段与 ``_simulate_session`` 完全对齐，后续存证/积分链路零改动。
    """
    if req.telemetry and os.environ.get("TRIP_MODE", "auto") != "demo":
        from carbon_trust.engine.realtime_engine import account_from_telemetry

        return account_from_telemetry(
            station=req.station_name,
            energy_kwh=req.energy_kwh,
            telemetry=req.telemetry,
            scenario_baseline_g_per_kwh=_SCENARIO_BASELINE_G_PER_KWH,
            coal_baseline_g_per_kwh=_COAL_BASELINE_G_PER_KWH,
        )
    return _simulate_session(req.station_name, req.energy_kwh, hour)


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------


@router.post("/trip/complete")
def trip_complete(req: TripCompleteRequest) -> dict:
    """导航结束 → 碳核算 → 存证 → 积分入账（原子闭环）。"""
    started_at = req.started_at or _now_iso()
    ended_at = req.ended_at or _now_iso()

    # ---- 1. 碳核算：会话模拟（开充时段 CI + 站级偏移）+ CI 评级折算 ----
    session = _account_session(req, _charge_hour(ended_at))
    grade_res = grade_credit_ci_based(
        saved_kg=session["saved_kg"],
        mc_ci_low=session["ci_low"],
        mc_ci_high=session["ci_high"],
        # 评级与积分同用场景均值基线（煤电基线仅留文案，不进核算）
        coal_baseline_intensity=_SCENARIO_BASELINE_G_PER_KWH,
        grading_baseline=_SCENARIO_BASELINE_G_PER_KWH,
    )

    # ---- 2. 防双计：确定性 credit_id + append-only 注册 ----
    record = generate_unique_credit_id(
        episode_id=_episode_id(req.user, req.station_name, started_at),
        scenario="webui-trip",
        accounting_date=ended_at[:10],
        charger_id=req.station_name,
        time_start=started_at,
        time_end=ended_at,
        user_id=req.user,
    )
    record.credited_kg = grade_res.credited_kg
    record.grade = grade_res.grade
    if not register_credit(record, registry_dir=_registry_dir):
        return ApiEnvelope.error(
            ErrorCode.REDEEM_FAILED, "该行程已核算并存证过，请勿重复提交"
        ).to_dict()

    # ---- 3. 存证：锚定 Merkle 块账本 ----
    anchor_info = anchor_credit_records([asdict(record)], _chain_path, timestamp=ended_at)

    # ---- 4. 积分：减排 → 积分入账（与 /carbon/summary 同一账本）----
    points = carbon_to_points(record.credited_kg, record.grade)
    ledger, _ = carbon_api._ensure()
    contract = CreditContract(ledger)
    if points > 0:
        issue = contract.issue(req.user, points, source="trip", ref=record.credit_id)
        balance_after, txn_id = issue.balance_after, issue.txn_id
    else:
        balance_after, txn_id = contract.balance(req.user), ""

    return ApiEnvelope.ok(
        data={
            "station": req.station_name,
            "accounting": {
                "credit_id": record.credit_id,
                "grade": record.grade,
                "credited_kg": record.credited_kg,
                "saved_kg": session["saved_kg"],
                "coal_saved_kg": session["coal_saved_kg"],
                "ci_g_per_kwh": session["ci_mean"],
                "green_ratio": session["green_ratio"],
                "energy_kwh": req.energy_kwh,
                "description": grade_res.description,
            },
            "anchor": anchor_info,
            "points": {
                "issued": points,
                "balance_after": balance_after,
                "txn_id": txn_id,
            },
        },
    ).to_dict()
