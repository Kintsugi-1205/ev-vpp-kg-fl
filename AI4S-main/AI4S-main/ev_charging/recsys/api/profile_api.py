"""P4-1 Profile + Feedback FastAPI 端点。

五个端点挂载到 APIRouter（tags=["profile"]），由主 app include_router 接入：
- GET  /profile/{user_id}              → 画像 dict（不存在 → 404）
- GET  /profile/{user_id}/segment      → {"segment": "..."}
- POST /feedback/satisfaction          → JSONL append + 画像更新
- POST /feedback/adjustment            → JSONL append
- POST /feedback/cancel                → JSONL append

依赖注入（测试友好）：
- 模块级 ``_store`` / ``_log`` / ``_manager`` / ``_segmenter`` 变量；
- ``init_dependencies(store, log, manager)`` 供测试或启动脚本注入实例。

recsys 自包含：仅 import ev_charging.recsys.* 与标准库，绝不 import credit/ 或 trust/。
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ev_charging.recsys.feedback_collectors import ExplicitFeedbackCollector, ImplicitFeedbackCollector
from ev_charging.recsys.profile import BaseProfile
from ev_charging.recsys.profile_manager import UserProfileManager
from ev_charging.recsys.protocols import FeedbackLog, ProfileStore
from ev_charging.recsys.segmenter import UserSegmenter

# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

router = APIRouter(tags=["profile"])

# ---------------------------------------------------------------------------
# Dependency injection (module-level singletons)
# ---------------------------------------------------------------------------

_store: Optional[ProfileStore] = None
_log: Optional[FeedbackLog] = None
_manager: Optional[UserProfileManager] = None
_segmenter: Optional[UserSegmenter] = None
_explicit_collector: Optional[ExplicitFeedbackCollector] = None
_implicit_collector: Optional[ImplicitFeedbackCollector] = None


def init_dependencies(
    store: ProfileStore,
    log: FeedbackLog,
    manager: UserProfileManager,
    segmenter: Optional[UserSegmenter] = None,
) -> None:
    """注入运行时依赖（测试 / app startup 调用）。

    Args:
        store: 画像持久化后端。
        log: 反馈 JSONL 日志。
        manager: 画像增量学习管理器。
        segmenter: 分群器；缺省构造默认 UserSegmenter。
    """
    global _store, _log, _manager, _segmenter, _explicit_collector, _implicit_collector
    _store = store
    _log = log
    _manager = manager
    _segmenter = segmenter or UserSegmenter()
    _explicit_collector = ExplicitFeedbackCollector()
    _implicit_collector = ImplicitFeedbackCollector()


def _get_store() -> ProfileStore:
    if _store is None:
        raise RuntimeError("profile_api 未初始化：请先调用 init_dependencies()")
    return _store


def _get_log() -> FeedbackLog:
    if _log is None:
        raise RuntimeError("profile_api 未初始化：请先调用 init_dependencies()")
    return _log


def _get_manager() -> UserProfileManager:
    if _manager is None:
        raise RuntimeError("profile_api 未初始化：请先调用 init_dependencies()")
    return _manager


def _get_segmenter() -> UserSegmenter:
    if _segmenter is None:
        raise RuntimeError("profile_api 未初始化：请先调用 init_dependencies()")
    return _segmenter


def _get_explicit() -> ExplicitFeedbackCollector:
    if _explicit_collector is None:
        raise RuntimeError("profile_api 未初始化：请先调用 init_dependencies()")
    return _explicit_collector


def _get_implicit() -> ImplicitFeedbackCollector:
    if _implicit_collector is None:
        raise RuntimeError("profile_api 未初始化：请先调用 init_dependencies()")
    return _implicit_collector


# ---------------------------------------------------------------------------
# Pydantic request / response models
# ---------------------------------------------------------------------------


class SatisfactionRequest(BaseModel):
    """满意度反馈请求体。"""

    user_id: str = Field(..., min_length=1, description="用户 ID")
    rating: float = Field(..., ge=1.0, le=5.0, description="满意度评分 (1-5)")
    strategy_id: Optional[str] = Field(None, description="关联策略 ID")
    session_id: Optional[str] = Field(None, description="关联会话 ID")
    aspect_ratings: Optional[dict] = Field(None, description="分项评分")
    would_recommend: Optional[bool] = Field(None, description="是否推荐")


class SatisfactionResponse(BaseModel):
    """满意度反馈响应。"""

    feedback_id: str
    profile_updates: dict


class AdjustmentRequest(BaseModel):
    """策略调整反馈请求体。"""

    user_id: str = Field(..., min_length=1, description="用户 ID")
    original_strategy_id: Optional[str] = Field(None, description="原策略 ID")
    adjusted_strategy_id: Optional[str] = Field(None, description="调整后策略 ID")
    adjustment_type: str = Field(..., min_length=1, description="调整类型")
    reason: Optional[str] = Field(None, description="调整原因")


class AdjustmentResponse(BaseModel):
    """策略调整反馈响应。"""

    feedback_id: str


class CancelRequest(BaseModel):
    """取消充电反馈请求体。"""

    user_id: str = Field(..., min_length=1, description="用户 ID")
    strategy_id: Optional[str] = Field(None, description="关联策略 ID")
    reason: Optional[str] = Field(None, description="取消原因")


class CancelResponse(BaseModel):
    """取消充电反馈响应。"""

    feedback_id: str


class SegmentResponse(BaseModel):
    """分群响应。"""

    segment: str


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/profile/{user_id}", summary="获取用户画像")
async def get_profile(user_id: str) -> dict:
    """返回 user_id 的完整画像 dict；不存在 → 404。"""
    store = _get_store()
    profile = store.load(user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail=f"用户画像不存在: {user_id}")
    return profile


@router.get(
    "/profile/{user_id}/segment",
    response_model=SegmentResponse,
    summary="获取用户分群",
)
async def get_segment(user_id: str) -> SegmentResponse:
    """返回 user_id 的分群字符串；不存在 → 404。"""
    store = _get_store()
    data = store.load(user_id)
    if data is None:
        raise HTTPException(status_code=404, detail=f"用户画像不存在: {user_id}")
    profile = BaseProfile.from_dict(data)
    segment = _get_segmenter().segment(profile)
    return SegmentResponse(segment=segment)


@router.post(
    "/feedback/satisfaction",
    response_model=SatisfactionResponse,
    summary="提交满意度反馈",
)
async def post_satisfaction(req: SatisfactionRequest) -> SatisfactionResponse:
    """采集满意度评分 → JSONL append → 画像增量更新 → 返回 feedback_id + 画像变更。"""
    collector = _get_explicit()
    log = _get_log()
    manager = _get_manager()

    # 1. 采集反馈
    feedback = collector.collect_satisfaction(
        user_id=req.user_id,
        strategy_id=req.strategy_id,
        session_id=req.session_id,
        rating=req.rating,
        aspect_ratings=req.aspect_ratings,
        would_recommend=req.would_recommend,
    )

    # 2. 追加 JSONL
    log.append(feedback.to_dict())

    # 3. 画像增量更新：由评分推导信号 → apply_feedback
    #    信号映射：rating 5→+1.0 (carbon), 4→+0.5 (carbon), 3→0, 2→-0.5, 1→-1.0
    signal = (float(req.rating) - 3.0) / 2.0  # ∈[-1, 1]
    if signal != 0.0:
        # 满意度默认归 UX → time 维度（与 FeedbackAggregator 的默认维度对齐）
        signals = {"time": signal}
        updated_profile = manager.apply_feedback(req.user_id, signals).to_dict()
    else:
        updated_profile = manager.get_or_create(req.user_id).to_dict()

    return SatisfactionResponse(
        feedback_id=feedback.feedback_id,
        profile_updates=updated_profile,
    )


@router.post(
    "/feedback/adjustment",
    response_model=AdjustmentResponse,
    summary="提交策略调整反馈",
)
async def post_adjustment(req: AdjustmentRequest) -> AdjustmentResponse:
    """检测策略调整 → JSONL append → 返回 feedback_id。"""
    collector = _get_implicit()
    log = _get_log()

    feedback = collector.detect_adjustment(
        user_id=req.user_id,
        original_strategy_id=req.original_strategy_id,
        adjusted_strategy_id=req.adjusted_strategy_id,
        adjustment_type=req.adjustment_type,
        reason=req.reason,
    )
    log.append(feedback.to_dict())

    return AdjustmentResponse(feedback_id=feedback.feedback_id)


@router.post(
    "/feedback/cancel",
    response_model=CancelResponse,
    summary="提交取消充电反馈",
)
async def post_cancel(req: CancelRequest) -> CancelResponse:
    """检测取消充电 → JSONL append → 返回 feedback_id。"""
    collector = _get_implicit()
    log = _get_log()

    feedback = collector.detect_cancellation(
        user_id=req.user_id,
        strategy_id=req.strategy_id,
        reason=req.reason,
    )
    log.append(feedback.to_dict())

    return CancelResponse(feedback_id=feedback.feedback_id)
