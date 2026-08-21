"""P2-2 反馈采集器：显式（评分/文本）+ 隐式（调整/取消）。

职责单一（KISS）：把外部输入转换为 ``recsys.feedback`` 中的结构化反馈对象，
统一完成三件小事——
1. 用户标识匿名化（``anon_hash``），绝不存明文 user_id；
2. 时间戳由 ``ChargingFeedback.__post_init__`` 自动填入当前 UTC；
3. feedback_id 由 ``make_feedback_id`` 确定性派生（可追溯、防重复）。

采集器只采集、不分析：文本评价存原文，情感分析属 optional O-2，本任务不做。
recsys 自包含：仅 import recsys 内部模块，绝不依赖 credit/trust。
"""

from __future__ import annotations

from typing import Dict, Optional

from ev_charging.recsys.feedback import (
    AdjustmentFeedback,
    ChargingFeedback,
    FeedbackCategory,
    FeedbackSource,
    FeedbackType,
    SatisfactionFeedback,
    make_feedback_id,
)
from ev_charging.recsys.storage.ids import anon_hash


class ExplicitFeedbackCollector:
    """显式反馈采集器：处理用户主动提供的评分与文本评价。"""

    def collect_satisfaction(
        self,
        user_id: str,
        strategy_id: Optional[str],
        session_id: Optional[str],
        rating: float,
        aspect_ratings: Optional[Dict[str, float]] = None,
        would_recommend: Optional[bool] = None,
    ) -> SatisfactionFeedback:
        """采集满意度评分，构造 ``SatisfactionFeedback``。

        来源 USER_DIRECT、归类 UX、类型 SATISFACTION_RATING。``rating`` 越界
        （非 [1, 5]）由 ``SatisfactionFeedback`` 抛 ``ValueError``，此处透传。
        """
        user_hash = anon_hash(user_id)
        feedback_type = FeedbackType.SATISFACTION_RATING
        feedback_id = make_feedback_id(user_hash, strategy_id, feedback_type, "")
        return SatisfactionFeedback(
            feedback_id=feedback_id,
            user_hash=user_hash,
            strategy_id=strategy_id,
            session_id=session_id,
            feedback_type=feedback_type,
            feedback_category=FeedbackCategory.UX,
            source=FeedbackSource.USER_DIRECT,
            value=float(rating),
            rating=rating,
            aspect_ratings=aspect_ratings if aspect_ratings is not None else {},
            would_recommend=would_recommend,
        )

    def collect_text_review(
        self,
        user_id: str,
        strategy_id: Optional[str],
        session_id: Optional[str],
        content: str,
    ) -> ChargingFeedback:
        """采集文本评价，原文存入 ``content``（不做情感分析）。

        来源 USER_DIRECT、类型 TEXT_REVIEW。
        """
        user_hash = anon_hash(user_id)
        feedback_type = FeedbackType.TEXT_REVIEW
        feedback_id = make_feedback_id(user_hash, strategy_id, feedback_type, "")
        return ChargingFeedback(
            feedback_id=feedback_id,
            user_hash=user_hash,
            strategy_id=strategy_id,
            session_id=session_id,
            feedback_type=feedback_type,
            feedback_category=FeedbackCategory.UX,
            source=FeedbackSource.USER_DIRECT,
            content=content,
        )


class ImplicitFeedbackCollector:
    """隐式反馈采集器：从用户行为推断偏好（策略调整、取消）。"""

    def detect_adjustment(
        self,
        user_id: str,
        original_strategy_id: Optional[str],
        adjusted_strategy_id: Optional[str],
        adjustment_type: str,
        reason: Optional[str] = None,
    ) -> AdjustmentFeedback:
        """检测到用户改动推荐策略，构造 ``AdjustmentFeedback``。

        来源 USER_BEHAVIOR、归类 PREFERENCE、类型 STRATEGY_ADJUSTMENT。
        strategy_id 取调整后的策略，便于下游关联当前生效策略。
        """
        user_hash = anon_hash(user_id)
        feedback_type = FeedbackType.STRATEGY_ADJUSTMENT
        feedback_id = make_feedback_id(
            user_hash, adjusted_strategy_id, feedback_type, ""
        )
        return AdjustmentFeedback(
            feedback_id=feedback_id,
            user_hash=user_hash,
            strategy_id=adjusted_strategy_id,
            feedback_type=feedback_type,
            feedback_category=FeedbackCategory.PREFERENCE,
            source=FeedbackSource.USER_BEHAVIOR,
            content=reason,
            original_strategy_id=original_strategy_id,
            adjusted_strategy_id=adjusted_strategy_id,
            adjustment_type=adjustment_type,
            adjustment_reason=reason,
        )

    def detect_cancellation(
        self,
        user_id: str,
        strategy_id: Optional[str],
        reason: Optional[str] = None,
    ) -> ChargingFeedback:
        """检测到用户取消充电策略，构造 ``CANCELLATION`` 反馈。

        来源 USER_BEHAVIOR、归类 RELIABILITY、类型 CANCELLATION。
        ``reason`` 缺省时 ``content`` 为 None。
        """
        user_hash = anon_hash(user_id)
        feedback_type = FeedbackType.CANCELLATION
        feedback_id = make_feedback_id(user_hash, strategy_id, feedback_type, "")
        return ChargingFeedback(
            feedback_id=feedback_id,
            user_hash=user_hash,
            strategy_id=strategy_id,
            feedback_type=feedback_type,
            feedback_category=FeedbackCategory.RELIABILITY,
            source=FeedbackSource.USER_BEHAVIOR,
            content=reason,
        )
