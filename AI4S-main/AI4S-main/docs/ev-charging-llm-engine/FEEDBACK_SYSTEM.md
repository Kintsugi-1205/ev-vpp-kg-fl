# 反馈信号系统设计

> 用户反馈驱动的充电策略持续优化机制

---

## 一、反馈系统架构

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        反馈信号数据流                                    │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                           │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                      反馈采集层                                     │  │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐             │  │
│  │  │ 显式反馈     │  │ 隐式反馈     │  │ 推断反馈     │             │  │
│  │  │              │  │              │  │              │             │  │
│  │  │ • 满意度评分 │  │ • 策略调整   │  │ • 充电提前   │             │  │
│  │  │ • 文字评价   │  │ • 时间修改   │  │ • 超时未充   │             │  │
│  │  │ • 投诉举报   │  │ • 取消操作   │  │ • 异常SOC     │             │  │
│  │  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘             │  │
│  └─────────┼──────────────────┼───────────────────┼───────────────────┘  │
│            │                  │                  │                         │
│            └──────────────────┴──────────────────┘                         │
│                                   ↓                                         │
│  ┌─────────────────────────────────────────────────────────────────────┐  │
│  │                      反馈分类层                                       │  │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐              │  │
│  │  │ 偏好反馈     │  │ 性能反馈     │  │ 异常反馈     │              │  │
│  │  │              │  │              │  │              │              │  │
│  │  │ "更喜欢谷电" │  │ "充电太慢"   │  │ "未能充满"   │              │  │
│  │  │ "再晚一点"  │  │ "时间不对"   │  │ "计划出错"   │              │  │
│  │  └──────────────┘  └──────────────┘  └──────────────┘              │  │
│  └─────────────────────────────────────────────────────────────────────┘  │
│                                   ↓                                         │
│  ┌─────────────────────────────────────────────────────────────────────┐  │
│  │                      信号处理层                                       │  │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐              │  │
│  │  │ 信号归一化   │  │ 权重计算     │  │ 噪声过滤     │              │  │
│  │  └──────────────┘  └──────────────┘  └──────────────┘              │  │
│  └─────────────────────────────────────────────────────────────────────┘  │
│                                   ↓                                         │
│  ┌─────────────────────────────────────────────────────────────────────┐  │
│  │                      学习更新层                                       │  │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐              │  │
│  │  │ 用户画像更新 │  │ RL奖励调整   │  │ LLM提示优化  │              │  │
│  │  └──────────────┘  └──────────────┘  └──────────────┘              │  │
│  └─────────────────────────────────────────────────────────────────────┘  │
│                                   ↓                                         │
│  ┌─────────────────────────────────────────────────────────────────────┐  │
│  │                      效果评估层                                       │  │
│  │  • 策略满意度监控                                                     │  │
│  │  • A/B测试                                                            │  │
│  │  • 长期效果追踪                                                       │  │
│  └─────────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 二、反馈数据结构

### 2.1 反馈基础模型

```python
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Any
from enum import Enum

class FeedbackType(Enum):
    """反馈类型"""
    # 显式反馈
    SATISFACTION_RATING = "satisfaction_rating"    # 满意度评分
    TEXT_REVIEW = "text_review"                      # 文字评价
    COMPLAINT = "complaint"                          # 投诉
    SUGGESTION = "suggestion"                        # 建议

    # 隐式反馈
    STRATEGY_ADJUSTMENT = "strategy_adjustment"      # 策略调整
    TIME_MODIFICATION = "time_modification"          # 时间修改
    CANCELLATION = "cancellation"                     # 取消操作
    EARLY_COMPLETION = "early_completion"           # 提前完成

    # 推断反馈
    NO_SHOW = "no_show"                             # 未出现
    OVERTIME_CHARGING = "overtime_charging"         # 超时充电
    ABNORMAL_SOC = "abnormal_soc"                    # 异常SOC

class FeedbackCategory(Enum):
    """反馈类别"""
    PREFERENCE = "preference"       # 偏好相关
    PERFORMANCE = "performance"     # 性能相关
    RELIABILITY = "reliability"    # 可靠性相关
    UX = "ux"                       # 体验相关

class FeedbackSource(Enum):
    """反馈来源"""
    USER_DIRECT = "user_direct"           # 用户直接输入
    USER_BEHAVIOR = "user_behavior"       # 用户行为推断
    SYSTEM_DETECTED = "system_detected"   # 系统检测
    THIRD_PARTY = "third_party"           # 第三方（如客服记录）

@dataclass
class ChargingFeedback:
    """充电反馈基础模型"""
    feedback_id: str                      # 反馈ID
    user_id: str                          # 用户ID
    strategy_id: str                      # 关联的策略ID
    session_id: str                       # 充电会话ID

    # 反馈内容
    feedback_type: FeedbackType           # 反馈类型
    feedback_category: FeedbackCategory   # 反馈类别
    source: FeedbackSource                # 反馈来源

    # 反馈值
    value: Optional[float] = None         # 数值型反馈 (如评分)
    content: Optional[str] = None         # 文本型反馈
    metadata: Dict = field(default_factory=dict)  # 额外元数据

    # 时间戳
    created_at: datetime = field(default_factory=datetime.now)
    feedback_time: Optional[datetime] = None  # 反馈发生时间（用于推断反馈）

    # 状态
    processed: bool = False               # 是否已处理
    processing_result: Optional[Dict] = None  # 处理结果

    def to_dict(self) -> Dict:
        """转换为字典"""
        return {
            "feedback_id": self.feedback_id,
            "user_id": self.user_id,
            "strategy_id": self.strategy_id,
            "session_id": self.session_id,
            "feedback_type": self.feedback_type.value,
            "feedback_category": self.feedback_category.value,
            "source": self.source.value,
            "value": self.value,
            "content": self.content,
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat(),
            "feedback_time": self.feedback_time.isoformat() if self.feedback_time else None,
            "processed": self.processed,
            "processing_result": self.processing_result
        }
```

### 2.2 扩展反馈模型

```python
@dataclass
class SatisfactionFeedback(ChargingFeedback):
    """满意度反馈"""
    rating: float = field(default=5.0)       # 评分 1-5
    rating_aspects: Dict = field(default_factory=lambda: {
        "time_accuracy": None,               # 时间准确性
        "carbon_reduction": None,           # 碳减排效果
        "cost_savings": None,                # 成本节省
        "overall_satisfaction": None        # 整体满意度
    })
    would_recommend: Optional[bool] = None  # 是否推荐

@dataclass
class AdjustmentFeedback(ChargingFeedback):
    """策略调整反馈"""
    original_strategy: Dict = None          # 原始策略
    adjusted_strategy: Dict = None          # 调整后策略
    adjustment_reason: str = None          # 调整原因
    user_initiated: bool = True             # 是否用户主动发起

@dataclass
class InferredFeedback(ChargingFeedback):
    """推断反馈"""
    confidence: float = 0.5                # 推断置信度 [0,1]
    inference_method: str = None           # 推断方法
    raw_signals: Dict = field(default_factory=dict)  # 原始信号
```

---

## 三、反馈采集器

### 3.1 显式反馈采集

```python
class ExplicitFeedbackCollector:
    """显式反馈采集器"""

    async def collect_satisfaction_rating(
        self,
        user_id: str,
        strategy_id: str,
        session_id: str,
        rating: float,
        aspects: Optional[Dict] = None
    ) -> SatisfactionFeedback:
        """
        采集满意度评分

        触发时机:
        1. 充电完成后自动弹出评分
        2. 用户主动评价
        3. 定期满意度调查
        """
        feedback = SatisfactionFeedback(
            feedback_id=self._generate_id(),
            user_id=user_id,
            strategy_id=strategy_id,
            session_id=session_id,
            feedback_type=FeedbackType.SATISFACTION_RATING,
            feedback_category=FeedbackCategory.UX,
            source=FeedbackSource.USER_DIRECT,
            value=rating,
            rating_aspects=aspects or {}
        )

        await self._save_feedback(feedback)
        return feedback

    async def collect_text_review(
        self,
        user_id: str,
        strategy_id: str,
        session_id: str,
        content: str
    ) -> ChargingFeedback:
        """
        采集文字评价

        内容类型:
        1. 具体表扬
        2. 具体投诉
        3. 建议意见
        """
        # 使用LLM分析情感和类别
        analysis = await self._analyze_text_sentiment(content)

        feedback = ChargingFeedback(
            feedback_id=self._generate_id(),
            user_id=user_id,
            strategy_id=strategy_id,
            session_id=session_id,
            feedback_type=FeedbackType.TEXT_REVIEW,
            feedback_category=self._map_category(analysis["category"]),
            source=FeedbackSource.USER_DIRECT,
            content=content,
            metadata={
                "sentiment": analysis["sentiment"],
                "key_aspects": analysis["aspects"]
            }
        )

        await self._save_feedback(feedback)
        return feedback

    async def _analyze_text_sentiment(self, text: str) -> Dict:
        """使用LLM分析文本情感"""
        # 调用SGLang进行情感分析
        prompt = f"""
        分析以下充电服务反馈的情感和关键方面:

        反馈内容: {text}

        请以JSON格式返回:
        {{
            "sentiment": "positive" | "neutral" | "negative",
            "category": "preference" | "performance" | "reliability" | "ux",
            "aspects": ["时间相关", "成本相关", "碳排放相关"]
        }}
        """
        # 实际调用SGLang API
        pass
```

### 3.2 隐式反馈采集

```python
class ImplicitFeedbackCollector:
    """隐式反馈采集器"""

    async def detect_strategy_adjustment(
        self,
        user_id: str,
        original_strategy: Dict,
        adjusted_strategy: Dict,
        adjustment_reason: Optional[str] = None
    ) -> AdjustmentFeedback:
        """
        检测策略调整行为

        调整类型:
        1. 时间调整: 提前/延后充电时间
        2. 功率调整: 修改充电功率
        3. 目标调整: 修改目标SOC
        """
        feedback = AdjustmentFeedback(
            feedback_id=self._generate_id(),
            user_id=user_id,
            strategy_id=original_strategy["id"],
            session_id=original_strategy.get("session_id"),
            feedback_type=FeedbackType.STRATEGY_ADJUSTMENT,
            feedback_category=FeedbackCategory.PREFERENCE,
            source=FeedbackSource.USER_BEHAVIOR,
            original_strategy=original_strategy,
            adjusted_strategy=adjusted_strategy,
            adjustment_reason=adjustment_reason
        )

        # 分析调整幅度
        feedback.metadata = self._analyze_adjustment(
            original_strategy,
            adjusted_strategy
        )

        await self._save_feedback(feedback)
        return feedback

    async def detect_cancellation(
        self,
        user_id: str,
        strategy_id: str,
        cancellation_time: datetime,
        reason: Optional[str] = None
    ) -> ChargingFeedback:
        """
        检测取消行为

        取消原因分析:
        1. 不再需要充电
        2. 策略不符合需求
        3. 系统故障
        """
        feedback = ChargingFeedback(
            feedback_id=self._generate_id(),
            user_id=user_id,
            strategy_id=strategy_id,
            session_id=None,
            feedback_type=FeedbackType.CANCELLATION,
            feedback_category=FeedbackCategory.UX,
            source=FeedbackSource.USER_BEHAVIOR,
            content=reason,
            feedback_time=cancellation_time
        )

        await self._save_feedback(feedback)
        return feedback

    def _analyze_adjustment(
        self,
        original: Dict,
        adjusted: Dict
    ) -> Dict:
        """分析调整详情"""
        return {
            "time_shift_minutes": self._calc_time_shift(original, adjusted),
            "power_change_kw": self._calc_power_change(original, adjusted),
            "soc_change": self._calc_soc_change(original, adjusted),
            "adjustment_magnitude": self._calc_magnitude(original, adjusted)
        }
```

### 3.3 推断反馈采集

```python
class InferredFeedbackCollector:
    """推断反馈采集器"""

    async def detect_no_show(
        self,
        user_id: str,
        strategy_id: str,
        session_id: str,
        scheduled_time: datetime,
        detection_window: int = 60
    ) -> InferredFeedback:
        """
        检测未出现行为

        推断逻辑:
        如果用户在预计充电时间后detection_window分钟内仍未开始充电
        """
        feedback = InferredFeedback(
            feedback_id=self._generate_id(),
            user_id=user_id,
            strategy_id=strategy_id,
            session_id=session_id,
            feedback_type=FeedbackType.NO_SHOW,
            feedback_category=FeedbackCategory.RELIABILITY,
            source=FeedbackSource.SYSTEM_DETECTED,
            feedback_time=scheduled_time,
            confidence=0.7,
            inference_method="scheduled_time_exceeded",
            raw_signals={"detection_window_minutes": detection_window}
        )

        await self._save_feedback(feedback)
        return feedback

    async def detect_abnormal_soc(
        self,
        user_id: str,
        session_id: str,
        expected_soc: float,
        actual_soc: float,
        tolerance: float = 0.05
    ) -> InferredFeedback:
        """
        检测异常SOC

        推断逻辑:
        如果实际SOC与预期SOC差异超过tolerance，可能存在问题
        """
        diff = abs(actual_soc - expected_soc)

        if diff > tolerance:
            feedback = InferredFeedback(
                feedback_id=self._generate_id(),
                user_id=user_id,
                strategy_id=None,
                session_id=session_id,
                feedback_type=FeedbackType.ABNORMAL_SOC,
                feedback_category=FeedbackCategory.RELIABILITY,
                source=FeedbackSource.SYSTEM_DETECTED,
                confidence=min(diff / tolerance, 1.0),
                inference_method="soc_deviation",
                raw_signals={
                    "expected_soc": expected_soc,
                    "actual_soc": actual_soc,
                    "deviation": diff
                }
            )

            await self._save_feedback(feedback)
            return feedback
        return None

    async def detect_charging_pattern_change(
        self,
        user_id: str,
        recent_sessions: List[Dict],
        historical_pattern: Dict
    ) -> Optional[InferredFeedback]:
        """
        检测充电模式变化

        推断逻辑:
        如果最近充电模式与历史模式显著不同，可能表示用户偏好变化
        """
        # 使用统计检验检测模式变化
        pattern_changed = self._statistical_test(recent_sessions, historical_pattern)

        if pattern_changed["significant"]:
            feedback = InferredFeedback(
                feedback_id=self._generate_id(),
                user_id=user_id,
                strategy_id=None,
                session_id=None,
                feedback_type=FeedbackType.STRATEGY_ADJUSTMENT,
                feedback_category=FeedbackCategory.PREFERENCE,
                source=FeedbackSource.SYSTEM_DETECTED,
                confidence=pattern_changed["confidence"],
                inference_method="pattern_change_detection",
                raw_signals={
                    "change_type": pattern_changed["type"],
                    "change_magnitude": pattern_changed["magnitude"]
                }
            )

            await self._save_feedback(feedback)
            return feedback
        return None
```

---

## 四、反馈处理器

### 4.1 反馈分类器

```python
class FeedbackClassifier:
    """反馈分类器"""

    def classify(self, feedback: ChargingFeedback) -> FeedbackCategory:
        """对反馈进行细粒度分类"""
        if feedback.feedback_category != FeedbackCategory.UX:
            return feedback.feedback_category

        # 对UX类别进行细分
        if feedback.content:
            return self._classify_by_content(feedback.content)

        if feedback.value is not None:
            return self._classify_by_rating(feedback.value)

        return FeedbackCategory.UX

    def _classify_by_content(self, content: str) -> FeedbackCategory:
        """基于文本内容分类"""
        content_lower = content.lower()

        # 时间相关
        if any(word in content_lower for word in ["时间", "太晚", "太早", "提前", "延迟"]):
            return FeedbackCategory.PERFORMANCE

        # 成本相关
        if any(word in content_lower for word in ["价格", "贵", "便宜", "省钱"]):
            return FeedbackCategory.PERFORMANCE

        # 碳排放相关
        if any(word in content_lower for word in ["碳", "绿色", "环保", "排放"]):
            return FeedbackCategory.PREFERENCE

        # 技术问题
        if any(word in content_lower for word in ["故障", "失败", "错误", "不行"]):
            return FeedbackCategory.RELIABILITY

        return FeedbackCategory.UX

    def _classify_by_rating(self, rating: float) -> FeedbackCategory:
        """基于评分分类"""
        if rating >= 4:
            return FeedbackCategory.UX  # 满意
        elif rating >= 3:
            return FeedbackCategory.PERFORMANCE  # 一般，可能性能问题
        else:
            return FeedbackCategory.RELIABILITY  # 不满意，可能可靠性问题
```

### 4.2 反馈归一化

```python
class FeedbackNormalizer:
    """反馈信号归一化处理"""

    def normalize(self, feedback: ChargingFeedback) -> float:
        """
        将各种反馈归一化为 [-1, 1] 的信号

        -1: 强负面
        0: 中性
        1: 强正面
        """
        if feedback.feedback_type == FeedbackType.SATISFACTION_RATING:
            return self._normalize_rating(feedback.value)

        elif feedback.feedback_type == FeedbackType.STRATEGY_ADJUSTMENT:
            return self._normalize_adjustment(feedback)

        elif feedback.feedback_type == FeedbackType.CANCELLATION:
            return -0.5  # 取消视为负面

        elif feedback.feedback_type == FeedbackType.NO_SHOW:
            return -0.3  # 未出现视为轻微负面

        else:
            return self._normalize_text(feedback)

    def _normalize_rating(self, rating: float) -> float:
        """归一化评分 [1,5] → [-1, 1]"""
        return (rating - 3) / 2  # 1→-1, 3→0, 5→1

    def _normalize_adjustment(self, feedback: AdjustmentFeedback) -> float:
        """
        归一化调整反馈

        调整幅度越大，信号越强
        方向取决于调整原因
        """
        magnitude = feedback.metadata.get("adjustment_magnitude", 0.5)

        # 如果用户主动调整到更低碳/更低成本的时间，视为正面
        if "carbon" in feedback.metadata.get("improvement_aspects", []):
            return magnitude * 0.5
        elif "cost" in feedback.metadata.get("improvement_aspects", []):
            return magnitude * 0.5
        else:
            # 单纯调整，中性
            return 0

    def _normalize_text(self, feedback: ChargingFeedback) -> float:
        """归一化文本反馈"""
        sentiment = feedback.metadata.get("sentiment", "neutral")

        sentiment_map = {
            "positive": 0.7,
            "neutral": 0,
            "negative": -0.7
        }

        return sentiment_map.get(sentiment, 0)
```

### 4.3 反馈聚合

```python
class FeedbackAggregator:
    """反馈信号聚合器"""

    def aggregate_user_feedback(
        self,
        user_id: str,
        time_window: int = 30,
        min_samples: int = 3
    ) -> Dict[str, float]:
        """
        聚合用户在指定时间窗口内的反馈

        返回各维度的聚合信号
        """
        feedbacks = self._get_user_feedbacks(user_id, time_window)

        if len(feedbacks) < min_samples:
            return self._get_default_signals()

        normalizer = FeedbackNormalizer()
        signals = {"carbon": 0, "cost": 0, "time": 0, "reliability": 0}
        counts = {"carbon": 0, "cost": 0, "time": 0, "reliability": 0}

        for feedback in feedbacks:
            signal = normalizer.normalize(feedback)
            aspects = self._extract_aspects(feedback)

            for aspect in aspects:
                signals[aspect] += signal
                counts[aspect] += 1

        # 平均化
        for aspect in signals:
            if counts[aspect] > 0:
                signals[aspect] /= counts[aspect]

        return signals

    def _extract_aspects(self, feedback: ChargingFeedback) -> List[str]:
        """提取反馈涉及的关键方面"""
        aspects = []

        content = (feedback.content or "").lower()
        metadata = feedback.metadata or {}

        # 文本分析
        if "碳" in content or "green" in content or "carbon" in metadata.get("key_aspects", []):
            aspects.append("carbon")
        if "价格" in content or "钱" in content or "cost" in metadata.get("key_aspects", []):
            aspects.append("cost")
        if "时间" in content or "晚" in content or "time" in metadata.get("key_aspects", []):
            aspects.append("time")

        # 默认关联类别
        if not aspects:
            category = feedback.feedback_category.value
            if category == "preference":
                aspects.append("carbon")
            elif category == "performance":
                aspects.extend(["cost", "time"])
            elif category == "reliability":
                aspects.append("reliability")

        return aspects or ["time"]  # 默认时间方面
```

---

## 五、反馈驱动的学习

### 5.1 用户画像更新

```python
from ev_charging.profile import UserProfileManager

class FeedbackDrivenProfileUpdater:
    """反馈驱动的画像更新器"""

    def __init__(self):
        self.profile_manager = UserProfileManager()
        self.aggregator = FeedbackAggregator()
        self.normalizer = FeedbackNormalizer()

    async def update_from_feedback(self, user_id: str):
        """
        基于反馈更新用户画像
        """
        # 获取聚合反馈信号
        signals = await self.aggregator.aggregate_user_feedback(user_id)

        # 更新动态特征
        profile = await self.profile_manager.get_profile(user_id)

        # 碳敏感度更新
        if signals["carbon"] != 0:
            old_carbon = profile.dynamic_features["carbon_sensitivity"]
            adjustment = signals["carbon"] * 0.1  # 学习率
            profile.dynamic_features["carbon_sensitivity"] = max(0, min(1, old_carbon + adjustment))

        # 成本敏感度更新
        if signals["cost"] != 0:
            old_cost = profile.dynamic_features["cost_sensitivity"]
            adjustment = signals["cost"] * 0.1
            profile.dynamic_features["cost_sensitivity"] = max(0, min(1, old_cost + adjustment))

        # 时间敏感度更新
        if signals["time"] != 0:
            old_time = profile.dynamic_features["time_sensitivity"]
            adjustment = signals["time"] * 0.1
            profile.dynamic_features["time_sensitivity"] = max(0, min(1, old_time + adjustment))

        # 更新偏好权重
        total = sum([
            profile.dynamic_features["carbon_sensitivity"],
            profile.dynamic_features["cost_sensitivity"],
            profile.dynamic_features["time_sensitivity"]
        ])
        profile.preference_weights = {
            "carbon": profile.dynamic_features["carbon_sensitivity"] / total,
            "cost": profile.dynamic_features["cost_sensitivity"] / total,
            "time": profile.dynamic_features["time_sensitivity"] / total
        }

        # 保存更新
        await self.profile_manager.update_profile(
            user_id,
            profile.to_dict(),
            update_type="feedback"
        )
```

### 5.2 RL奖励函数调整

```python
class FeedbackDrivenRewardAdjuster:
    """反馈驱动的奖励函数调整器"""

    def __init__(self):
        self.base_reward_weights = {
            "carbon": 1.0,
            "cost": 1.0,
            "user_satisfaction": 1.0
        }

    def adjust_reward_weights(
        self,
        user_id: str,
        feedback_signals: Dict[str, float]
    ) -> Dict[str, float]:
        """
        根据反馈调整奖励权重

        负面反馈 → 增加对应项的惩罚权重
        正面反馈 → 保持或增加奖励权重
        """
        adjusted = self.base_reward_weights.copy()

        for aspect, signal in feedback_signals.items():
            if aspect == "carbon":
                if signal < 0:  # 负面反馈
                    adjusted["carbon"] *= (1 - signal * 0.5)  # 增加权重
            elif aspect == "cost":
                if signal < 0:
                    adjusted["cost"] *= (1 - signal * 0.5)
            elif aspect == "time":
                if signal < 0:
                    adjusted["user_satisfaction"] *= (1 - signal * 0.5)

        return adjusted
```

### 5.3 LLM提示词优化

```python
class FeedbackDrivenPromptOptimizer:
    """反馈驱动的提示词优化器"""

    def optimize_system_prompt(
        self,
        user_id: str,
        feedback_signals: Dict[str, float]
    ) -> str:
        """
        根据反馈优化系统提示词

        调整说明的侧重点
        """
        base_prompt = "你是一个电动汽车充电策略助手。"

        # 确定需要强调的方面
        emphasized_aspects = []

        if feedback_signals.get("carbon", 0) < -0.3:
            emphasized_aspects.append("碳减排")
        if feedback_signals.get("cost", 0) < -0.3:
            emphasized_aspects.append("成本节省")
        if feedback_signals.get("time", 0) < -0.3:
            emphasized_aspects.append("时间准确性")

        if emphasized_aspects:
            base_prompt += f"""
            根据用户反馈，请特别关注以下方面:
            {', '.join(emphasized_aspects)}

            在解释策略时，请详细说明这些方面的表现。
            """

        return base_prompt
```

---

## 六、反馈闭环监控

### 6.1 反馈质量监控

```python
class FeedbackQualityMonitor:
    """反馈质量监控"""

    async def check_feedback_health(self, time_window: int = 7) -> Dict:
        """
        检查反馈系统健康状态

        指标:
        1. 反馈收集率 (实际反馈/充电会话)
        2. 反馈分布 (正/中/负比例)
        3. 反馈响应时间
        4. 反馈处理率
        """
        stats = {
            "collection_rate": await self._calc_collection_rate(time_window),
            "sentiment_distribution": await self._calc_sentiment_distribution(time_window),
            "avg_response_time": await self._calc_response_time(time_window),
            "processing_rate": await self._calc_processing_rate(time_window)
        }

        # 健康评分
        health_score = self._calc_health_score(stats)

        return {
            "stats": stats,
            "health_score": health_score,
            "issues": self._identify_issues(stats)
        }

    def _calc_health_score(self, stats: Dict) -> float:
        """计算健康评分"""
        score = 100

        # 收集率低于30%扣分
        if stats["collection_rate"] < 0.3:
            score -= (0.3 - stats["collection_rate"]) * 100

        # 负面反馈超过40%扣分
        negative_ratio = stats["sentiment_distribution"].get("negative", 0)
        if negative_ratio > 0.4:
            score -= (negative_ratio - 0.4) * 50

        # 处理率低于80%扣分
        if stats["processing_rate"] < 0.8:
            score -= (0.8 - stats["processing_rate"]) * 50

        return max(0, score)
```

### 6.2 A/B测试框架

```python
class FeedbackDrivenABTester:
    """反馈驱动的A/B测试器"""

    async def run_ab_test(
        self,
        test_name: str,
        variant_a_config: Dict,
        variant_b_config: Dict,
        duration_days: int = 7
    ) -> Dict:
        """
        运行A/B测试

        比较两种策略配置的反馈表现
        """
        results = {
            "test_name": test_name,
            "duration_days": duration_days,
            "variant_a": await self._collect_variant_metrics(
                "variant_a",
                variant_a_config,
                duration_days
            ),
            "variant_b": await self._collect_variant_metrics(
                "variant_b",
                variant_b_config,
                duration_days
            )
        }

        # 统计显著性检验
        results["significance"] = self._statistical_test(
            results["variant_a"],
            results["variant_b"]
        )

        # 推荐胜者
        results["recommendation"] = self._recommend_winner(results)

        return results

    async def _collect_variant_metrics(
        self,
        variant_name: str,
        config: Dict,
        days: int
    ) -> Dict:
        """收集变体指标"""
        feedbacks = await self._get_variant_feedbacks(variant_name, days)

        return {
            "avg_satisfaction": self._calc_avg_satisfaction(feedbacks),
            "avg_carbon_reduction": self._calc_avg_carbon(feedbacks),
            "avg_cost_savings": self._calc_avg_cost(feedbacks),
            "complaint_rate": self._calc_complaint_rate(feedbacks),
            "sample_size": len(feedbacks)
        }
```

---

## 七、反馈数据存储

### 7.1 存储Schema

```sql
-- 反馈主表
CREATE TABLE charging_feedback (
    feedback_id VARCHAR(64) PRIMARY KEY,
    user_id VARCHAR(64) NOT NULL,
    strategy_id VARCHAR(64),
    session_id VARCHAR(64),
    feedback_type VARCHAR(32) NOT NULL,
    feedback_category VARCHAR(32) NOT NULL,
    source VARCHAR(32) NOT NULL,
    value FLOAT,
    content TEXT,
    metadata JSONB,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    feedback_time TIMESTAMP,
    processed BOOLEAN DEFAULT FALSE,
    processing_result JSONB
);

-- 反馈聚合表
CREATE TABLE feedback_aggregation (
    user_id VARCHAR(64) PRIMARY KEY,
    carbon_signal FLOAT DEFAULT 0,
    cost_signal FLOAT DEFAULT 0,
    time_signal FLOAT DEFAULT 0,
    reliability_signal FLOAT DEFAULT 0,
    last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    sample_count INT DEFAULT 0
);

-- 反馈处理日志
CREATE TABLE feedback_processing_log (
    id SERIAL PRIMARY KEY,
    feedback_id VARCHAR(64) REFERENCES charging_feedback(feedback_id),
    processing_type VARCHAR(64),  -- profile_update, reward_adjust, prompt_optimize
    processing_result JSONB,
    processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 创建索引
CREATE INDEX idx_feedback_user ON charging_feedback (user_id, created_at);
CREATE INDEX idx_feedback_strategy ON charging_feedback (strategy_id);
CREATE INDEX idx_feedback_type ON charging_feedback (feedback_type);
CREATE INDEX idx_feedback_processed ON charging_feedback (processed, created_at);
```

---

## 八、反馈UI设计

### 8.1 满意度弹窗

```typescript
// 充电完成后自动弹出
interface SatisfactionModal {
  strategyId: string;
  sessionId: string;
  overallRating: number;      // 1-5星
  aspectRatings: {
    timeAccuracy: number;
    carbonReduction: number;
    costSavings: number;
  };
  textReview?: string;
  wouldRecommend: boolean;
}

// UI组件
<SatisfactionModal
  onSubmit={(feedback) => submitFeedback(feedback)}
  onSkip={() => recordSkip()}
/>
```

### 8.2 策略调整记录

```typescript
// 用户调整策略时记录
interface AdjustmentRecord {
  originalStrategy: ChargingStrategy;
  adjustedStrategy: ChargingStrategy;
  adjustmentType: 'time' | 'power' | 'soc';
  userComment?: string;
}

// 自动捕获调整行为
useEffect(() => {
  if (strategyAdjusted) {
    recordAdjustment({
      originalStrategy,
      adjustedStrategy,
      adjustmentType: detectAdjustmentType()
    });
  }
}, [strategyAdjusted]);
```

### 8.3 反馈查看

```typescript
// 用户历史反馈查看
<FeedbackHistory
  userId={currentUser.id}
  onView={(feedback) => showFeedbackDetail(feedback)}
/>
```

---

## 九、反馈分析工具

### 9.1 反馈仪表板

```python
class FeedbackDashboard:
    """反馈分析仪表板"""

    async def get_dashboard_data(self, time_range: str = "7d") -> Dict:
        """
        获取仪表板数据

        包含:
        1. 整体满意度趋势
        2. 各维度反馈分布
        3. 高频问题识别
        4. 用户分群对比
        """
        return {
            "satisfaction_trend": await self._get_satisfaction_trend(time_range),
            "aspect_distribution": await self._get_aspect_distribution(time_range),
            "top_issues": await self._get_top_issues(time_range),
            "segment_comparison": await self._get_segment_comparison(time_range)
        }
```

---

## 十、最佳实践

### 10.1 反馈采集时机

| 时机 | 采集方式 | 目的 |
|------|----------|------|
| 充电完成后 | 满意度弹窗 | 捕获即时体验 |
| 策略调整时 | 自动记录 | 理解用户偏好 |
| 出现问题时 | 主动询问 | 快速定位问题 |
| 定期调查 | 推送问卷 | 长期满意度追踪 |

### 10.2 反馈处理优先级

| 优先级 | 反馈类型 | 响应时间 |
|--------|----------|----------|
| P0 | 系统故障、安全相关 | 立即 |
| P1 | 充电失败、无法使用 | 1小时内 |
| P2 | 策略错误、体验差 | 24小时内 |
| P3 | 建议、一般评价 | 下个版本 |

### 10.3 隐私考虑

- 反馈数据与用户画像分离存储
- 文本反馈去除PII后再分析
- 提供反馈数据删除功能
- 遵循GDPR等隐私法规
