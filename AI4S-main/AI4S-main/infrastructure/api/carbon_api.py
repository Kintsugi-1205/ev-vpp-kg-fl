"""碳积分 HTTP API — 薄封装 carbon_trust.credit.points 服务层。

四个端点挂载到 APIRouter（tags=["carbon"]），由 scripts/carbon_api_server.py
以 /api 前缀 include_router 接入，供 nanobot WebUI 定制前端 fetch：
- GET  /carbon/summary?user=   → 余额 + 累计发放/核销 + 折算减排统计
- GET  /carbon/records?user=   → 积分流水明细（倒序，limit 截断）
- GET  /carbon/catalog         → 兑换目录
- POST /carbon/redeem          → 积分兑换

依赖注入（测试友好）：模块级 ``_ledger`` / ``_service`` 单例，
``init_dependencies(ledger_path=...)`` 供测试或启动脚本重定向账本路径。
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from carbon_trust.credit.contract.credit_contract import CreditContract
from carbon_trust.credit.points.conversion import RATE_PER_KG
from carbon_trust.credit.points.points_ledger import PointsLedger
from carbon_trust.credit.points.points_service import PointsService
from infrastructure.core.envelope import ApiEnvelope

# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

router = APIRouter(tags=["carbon"])

# 与 ev_charging/skills/nanobot_carbon_points.py 保持同一账本路径
_DEFAULT_LEDGER_PATH = "carbon_trust/trust/credit_registry/points_ledger.jsonl"

# ---------------------------------------------------------------------------
# Dependency injection (module-level singletons)
# ---------------------------------------------------------------------------

_ledger: Optional[PointsLedger] = None
_service: Optional[PointsService] = None


def init_dependencies(ledger_path: str = _DEFAULT_LEDGER_PATH) -> None:
    """注入运行时依赖（测试 / app startup 调用）。"""
    global _ledger, _service
    _ledger = PointsLedger(ledger_path=ledger_path)
    _service = PointsService(contract=CreditContract(ledger=_ledger))


def _ensure() -> tuple[PointsLedger, PointsService]:
    if _ledger is None or _service is None:
        init_dependencies()
    assert _ledger is not None and _service is not None
    return _ledger, _service


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class RedeemRequest(BaseModel):
    user: str = Field(min_length=1)
    item: str = Field(min_length=1, description="兑换项 ID，如 CHG-001")
    ref: str = ""


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/carbon/summary")
def carbon_summary(user: str = Query(min_length=1)) -> dict:
    """余额 + 累计统计（发放/核销/笔数/折算减排 kg）。"""
    ledger, _ = _ensure()
    history = ledger.history(user)
    total_earned = sum(e["delta"] for e in history if e["delta"] > 0)
    total_redeemed = -sum(e["delta"] for e in history if e["delta"] < 0)
    return ApiEnvelope.ok(
        data={
            "user": user,
            "balance": total_earned - total_redeemed,
            "total_earned": total_earned,
            "total_redeemed": total_redeemed,
            "txn_count": len(history),
            # 逆用 conversion.RATE_PER_KG 估算累计减排（展示用途）
            "estimated_co2_kg": round(total_earned / RATE_PER_KG, 2),
        },
    ).to_dict()


@router.get("/carbon/records")
def carbon_records(
    user: str = Query(min_length=1),
    limit: int = Query(default=20, ge=1, le=200),
) -> dict:
    """积分流水明细（issued_at 倒序）。"""
    ledger, _ = _ensure()
    history = sorted(
        ledger.history(user),
        key=lambda e: e.get("issued_at", ""),
        reverse=True,
    )
    return ApiEnvelope.ok(
        data={
            "user": user,
            "count": len(history),
            "records": history[:limit],
        },
    ).to_dict()


@router.get("/carbon/catalog")
def carbon_catalog() -> dict:
    """兑换目录。"""
    _, service = _ensure()
    return service.get_catalog()


@router.post("/carbon/redeem")
def carbon_redeem(req: RedeemRequest) -> dict:
    """积分兑换（服务层 envelope 原样透传，失败在 envelope 内表达）。"""
    _, service = _ensure()
    return service.redeem(req.user, req.item, ref=req.ref or f"webui-redeem-{req.item}")
