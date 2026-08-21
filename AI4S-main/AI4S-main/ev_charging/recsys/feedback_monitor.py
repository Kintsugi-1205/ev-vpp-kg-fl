"""P6-2 FeedbackQualityMonitor：JSONL 纯函数聚合反馈健康分（替代 Prometheus）。

设计要点（决策 D5/可观测）：
- 不引入 Prometheus 等外部依赖，仅基于 FeedbackLog 的事件列表做纯函数聚合，
  结果可直接被 pytest 断言。
- recsys 自包含：不 import credit/ 或 trust/。
- 健康分从 100 起，按三条阈值规则扣分，并列出触发的问题字符串。

阈值（模块常量，便于测试与调参）：
- ``_COLLECTION_MIN`` : 反馈采集率下限（低于则扣分）
- ``_NEGATIVE_MAX``   : 负面情绪占比上限（高于则扣分）
- ``_PROCESSING_MIN`` : 反馈处理率下限（低于则扣分）
"""

from __future__ import annotations

from ev_charging.recsys.protocols import FeedbackLog

# --- 健康分阈值（模块常量，单源真相）------------------------------------------
_COLLECTION_MIN = 0.3
_NEGATIVE_MAX = 0.4
_PROCESSING_MIN = 0.8

# --- 扣分权重（每条规则触发时的扣减分值）--------------------------------------
_PENALTY_COLLECTION = 30
_PENALTY_NEGATIVE = 30
_PENALTY_PROCESSING = 30

# --- 情绪判定阈值 -------------------------------------------------------------
_RATING_POSITIVE_MIN = 4.0  # rating >= 4 → 正面
_RATING_NEUTRAL = 3.0  # rating == 3 → 中性；< 3 → 负面


def _classify_sentiment(event: dict) -> str:
    """将单条反馈事件归类为 positive / neutral / negative。

    优先按 ``rating``（>=4 正 / ==3 中 / <3 负）；
    无 rating 时按 ``value`` 符号（>0 正 / <0 负 / ==0 中）；
    两者皆缺则记为 neutral（无信号，不偏向好/坏）。
    """
    rating = event.get("rating")
    if isinstance(rating, (int, float)):
        if rating >= _RATING_POSITIVE_MIN:
            return "positive"
        if rating == _RATING_NEUTRAL:
            return "neutral"
        return "negative"

    value = event.get("value")
    if isinstance(value, (int, float)):
        if value > 0:
            return "positive"
        if value < 0:
            return "negative"
        return "neutral"

    return "neutral"


def _is_processed(event: dict) -> bool:
    """事件是否已被处理；缺省视为已处理（保守，不无端拉低处理率）。"""
    return bool(event.get("processed", True))


class FeedbackQualityMonitor:
    """基于 FeedbackLog 的反馈质量监控器（纯函数聚合，无副作用）。"""

    def __init__(self, feedback_log: FeedbackLog) -> None:
        """注入 FeedbackLog（依赖抽象 Protocol，便于测试替身/后端替换）。"""
        self._log = feedback_log

    def health_report(self, total_sessions: int) -> dict:
        """聚合反馈健康报告。

        参数:
            total_sessions: 同期推荐会话总数（采集率分母）。

        返回 dict:
            - collection_rate: 反馈数 / max(1, total_sessions)
            - sentiment_distribution: {positive, neutral, negative} 比例（有反馈时和≈1）
            - processing_rate: 已处理反馈占比（无反馈时为 0）
            - health_score: ∈ [0, 100]
            - issues: 触发扣分的问题字符串列表
        """
        events = self._log.read_all()
        n_feedback = len(events)

        collection_rate = n_feedback / max(1, total_sessions)
        sentiment = self._sentiment_distribution(events)
        processing_rate = self._processing_rate(events)

        health_score, issues = self._score(collection_rate, sentiment, processing_rate)

        return {
            "collection_rate": collection_rate,
            "sentiment_distribution": sentiment,
            "processing_rate": processing_rate,
            "health_score": health_score,
            "issues": issues,
        }

    # -- 内部纯函数 -----------------------------------------------------------
    @staticmethod
    def _sentiment_distribution(events: list[dict]) -> dict:
        """统计三类情绪占比；无反馈时三类均为 0。"""
        counts = {"positive": 0, "neutral": 0, "negative": 0}
        for event in events:
            counts[_classify_sentiment(event)] += 1

        total = len(events)
        if total == 0:
            return {"positive": 0.0, "neutral": 0.0, "negative": 0.0}
        return {k: v / total for k, v in counts.items()}

    @staticmethod
    def _processing_rate(events: list[dict]) -> float:
        """已处理反馈占比；无反馈时为 0。"""
        if not events:
            return 0.0
        processed = sum(1 for e in events if _is_processed(e))
        return processed / len(events)

    @staticmethod
    def _score(
        collection_rate: float,
        sentiment: dict,
        processing_rate: float,
    ) -> tuple:
        """从 100 起按三阈值扣分，返回 (clamp 到 [0,100] 的分值, issues)。"""
        score = 100
        issues: list[str] = []

        if collection_rate < _COLLECTION_MIN:
            score -= _PENALTY_COLLECTION
            issues.append(
                f"low collection rate: {collection_rate:.2f} < {_COLLECTION_MIN}"
            )

        if sentiment["negative"] > _NEGATIVE_MAX:
            score -= _PENALTY_NEGATIVE
            issues.append(
                f"high negative sentiment: {sentiment['negative']:.2f} > {_NEGATIVE_MAX}"
            )

        if processing_rate < _PROCESSING_MIN:
            score -= _PENALTY_PROCESSING
            issues.append(
                f"low processing rate: {processing_rate:.2f} < {_PROCESSING_MIN}"
            )

        # clamp 保证恒 ∈ [0, 100]
        score = max(0, min(100, score))
        return score, issues
