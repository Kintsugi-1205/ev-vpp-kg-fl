"""P2-1 反馈数据模型：充电反馈骨架（直接 + 推断两类占位）。

设计要点（KISS，决策 D5）:
- 用 ``str, Enum`` 让枚举值既受控又可直接 JSON 序列化（.value 为可读字符串）。
- 基类 ``ChargingFeedback`` 承载所有共性字段；子类只追加专有字段。
- ``to_dict``/``from_dict`` 往返一致；枚举存为 .value，便于落 JSONL（与
  trust/credit_registry 同构）。
- ID 由 ``recsys.storage.ids.deterministic_id`` 派生，确保 recsys 自包含、
  绝不 import credit/trust。

注：NO_SHOW / OVERTIME_CHARGING / ABNORMAL_SOC 属"推断"类，本任务仅占位枚举，
不实现任何检测器。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional

from ev_charging.recsys.storage.ids import deterministic_id


class FeedbackType(str, Enum):
    """反馈类型。前 8 项为用户直接/行为反馈；后 3 项为系统推断（占位）。"""

    SATISFACTION_RATING = "satisfaction_rating"
    TEXT_REVIEW = "text_review"
    COMPLAINT = "complaint"
    SUGGESTION = "suggestion"
    STRATEGY_ADJUSTMENT = "strategy_adjustment"
    TIME_MODIFICATION = "time_modification"
    CANCELLATION = "cancellation"
    EARLY_COMPLETION = "early_completion"
    # 以下为"推断"类，仅占位，本任务不实现检测器
    NO_SHOW = "no_show"
    OVERTIME_CHARGING = "overtime_charging"
    ABNORMAL_SOC = "abnormal_soc"


class FeedbackCategory(str, Enum):
    """反馈归类维度。"""

    PREFERENCE = "preference"
    PERFORMANCE = "performance"
    RELIABILITY = "reliability"
    UX = "ux"


class FeedbackSource(str, Enum):
    """反馈来源。"""

    USER_DIRECT = "user_direct"
    USER_BEHAVIOR = "user_behavior"
    SYSTEM_DETECTED = "system_detected"
    THIRD_PARTY = "third_party"


def make_feedback_id(
    user_hash: str,
    strategy_id: Optional[str],
    feedback_type: FeedbackType,
    created_at: str,
) -> str:
    """由 (用户, 策略, 类型, 时间) 确定性派生反馈 ID（前缀 ``FB``）。

    同输入 → 同 ID（可追溯、防重复）；任一组件不同 → 不同 ID。
    """
    return deterministic_id(
        "FB",
        user_hash,
        strategy_id,
        feedback_type.value,
        created_at,
    )


def _coerce_enum(enum_cls: Any, raw: Any) -> Any:
    """把 .value 字符串还原为枚举；若已是枚举则原样返回。"""
    return raw if isinstance(raw, enum_cls) else enum_cls(raw)


@dataclass
class ChargingFeedback:
    """充电反馈基类：承载所有反馈共性字段。"""

    feedback_id: str
    user_hash: str
    strategy_id: Optional[str] = None
    session_id: Optional[str] = None
    feedback_type: FeedbackType = FeedbackType.TEXT_REVIEW
    feedback_category: FeedbackCategory = FeedbackCategory.UX
    source: FeedbackSource = FeedbackSource.USER_DIRECT
    value: Optional[float] = None
    content: Optional[str] = None
    confidence: float = 1.0
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""

    def __post_init__(self) -> None:
        """created_at 缺省时填入当前 UTC ISO 时间戳。"""
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> Dict[str, Any]:
        """序列化为可 JSON 落盘的 dict（枚举转 .value）。"""
        d = asdict(self)
        for key, val in d.items():
            if isinstance(val, Enum):
                d[key] = val.value
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ChargingFeedback":
        """从 dict 还原（枚举字段由 .value 还原），与 to_dict 往返一致。"""
        kwargs = {f.name: d[f.name] for f in fields(cls) if f.name in d}
        if "feedback_type" in kwargs:
            kwargs["feedback_type"] = _coerce_enum(FeedbackType, kwargs["feedback_type"])
        if "feedback_category" in kwargs:
            kwargs["feedback_category"] = _coerce_enum(
                FeedbackCategory, kwargs["feedback_category"]
            )
        if "source" in kwargs:
            kwargs["source"] = _coerce_enum(FeedbackSource, kwargs["source"])
        return cls(**kwargs)


_RATING_MIN = 1.0
_RATING_MAX = 5.0


@dataclass
class SatisfactionFeedback(ChargingFeedback):
    """满意度反馈：星级评分 + 分项评分 + 是否推荐。"""

    rating: float = 5.0
    aspect_ratings: Dict[str, float] = field(default_factory=dict)
    would_recommend: Optional[bool] = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if not (_RATING_MIN <= self.rating <= _RATING_MAX):
            raise ValueError(
                f"rating 必须在 [{_RATING_MIN}, {_RATING_MAX}] 之间，得到 {self.rating}"
            )


@dataclass
class AdjustmentFeedback(ChargingFeedback):
    """策略调整反馈：记录用户对推荐策略的改动及原因。"""

    original_strategy_id: Optional[str] = None
    adjusted_strategy_id: Optional[str] = None
    adjustment_type: Optional[str] = None
    adjustment_reason: Optional[str] = None
