# 用户画像系统设计

> EV充电用户个性化特征建模与偏好学习

---

## 一、用户画像架构

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        用户画像数据流                                    │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                           │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐ │
│  │  显式数据   │    │  行为数据   │    │  上下文数据 │    │  反馈数据   │ │
│  │             │    │             │    │             │    │             │ │
│  │ • 注册信息  │    │ • 充电历史  │    │ • 车辆型号  │    │ • 满意度    │ │
│  │ • 偏好设置  │    │ • 时间模式  │    │ • 电池容量  │    │ • 调整记录  │ │
│  │ • 充电地点  │    │ • SOC模式   │    │ • 充电功率  │    │ • 投诉内容  │ │
│  └──────┬──────┘    └──────┬──────┘    └──────┬──────┘    └──────┬──────┘ │
│         │                  │                  │                  │         │
│         └──────────────────┴──────────────────┴──────────────────┘         │
│                                   ↓                                       │
│  ┌─────────────────────────────────────────────────────────────────────┐  │
│  │                     特征提取层 (Feature Extractor)                   │  │
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐ │  │
│  │  │ 碳敏感度   │  │ 成本敏感度  │  │ 时间敏感度  │  │ V2G意愿度   │ │  │
│  │  │ 提取器     │  │ 提取器      │  │ 提取器      │  │ 提取器      │ │  │
│  │  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘ │  │
│  └─────────────────────────────────────────────────────────────────────┘  │
│                                   ↓                                       │
│  ┌─────────────────────────────────────────────────────────────────────┐  │
│  │                     画像存储层 (Profile Store)                       │  │
│  │  ┌─────────────────────────────────────────────────────────────────┐│  │
│  │  │  UserProfile (结构化画像)                                       ││  │
│  │  │  - static_features: 静态特征                                     ││  │
│  │  │  - dynamic_features: 动态特征 (持续更新)                         ││  │
│  │  │  - behavioral_patterns: 行为模式                                 ││  │
│  │  │  - preference_weights: 偏好权重                                   ││  │
│  │  └─────────────────────────────────────────────────────────────────┘│  │
│  └─────────────────────────────────────────────────────────────────────┘  │
│                                   ↓                                       │
│  ┌─────────────────────────────────────────────────────────────────────┐  │
│  │                     应用层 (Application)                             │  │
│  │  • 策略个性化                                                        │  │
│  │  • 对话风格适配                                                      │  │
│  │  • 推荐内容定制                                                      │  │
│  └─────────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 二、用户画像数据结构

### 2.1 基础画像 (BaseProfile)

```python
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional
from enum import Enum

class UserSegment(Enum):
    """用户分群"""
    CARBON_CONSCIOUS = "carbon_conscious"      # 碳敏感型
    COST_SENSITIVE = "cost_sensitive"          # 成本敏感型
    TIME_URGENT = "time_urgent"                # 时间紧迫型
    BALANCED = "balanced"                      # 平衡型
    TECH_SAVVY = "tech_savvy"                  # 技术型
    PASSIVE = "passive"                        # 被动型

@dataclass
class BaseProfile:
    """用户基础画像"""
    user_id: str

    # 静态特征 (注册时获取)
    static_features: Dict = field(default_factory=lambda: {
        "vehicle_model": None,           # 车辆型号
        "battery_capacity": None,        # 电池容量 kWh
        "max_charging_power": None,      # 最大充电功率 kW
        "home_charging": False,           # 是否有家庭充电桩
        "work_charging": False,          # 是否有工作场所充电桩
        "primary_location": None,         # 主要充电区域
        "registration_date": None,       # 注册日期
    })

    # 动态特征 (持续学习)
    dynamic_features: Dict = field(default_factory=lambda: {
        "carbon_sensitivity": 0.5,       # 碳敏感度 [0,1]
        "cost_sensitivity": 0.5,         # 成本敏感度 [0,1]
        "time_sensitivity": 0.5,         # 时间敏感度 [0,1]
        "convenience_sensitivity": 0.5,  # 便利性敏感度 [0,1]
        "v2g_willingness": 0.0,          # V2G参与意愿 [0,1]
        "tech_familiarity": 0.5,        # 技术熟悉度 [0,1]
    })

    # 行为模式
    behavioral_patterns: Dict = field(default_factory=lambda: {
        "typical_charging_start": None,  # 典型充电开始时间
        "typical_charging_duration": None, # 典型充电时长
        "typical_target_soc": None,      # 典型目标SOC
        "charging_frequency": None,     # 充电频率 (次/周)
        "weekend_pattern": None,        # 周末充电模式
        "preferred_days": [],           # 偏好充电日期
    })

    # 偏好权重 (用于策略优化)
    preference_weights: Dict = field(default_factory=lambda: {
        "carbon": 0.33,                 # 碳排放权重
        "cost": 0.33,                   # 成本权重
        "time": 0.34,                   # 时间权重
    })

    # 元数据
    metadata: Dict = field(default_factory=lambda: {
        "segment": None,                 # 用户分群
        "profile_version": 1,            # 画像版本
        "last_updated": None,           # 最后更新时间
        "data_confidence": 0.5,         # 数据置信度
        "interaction_count": 0,         # 交互次数
    })

    def to_dict(self) -> Dict:
        """转换为字典"""
        return {
            "user_id": self.user_id,
            "static_features": self.static_features,
            "dynamic_features": self.dynamic_features,
            "behavioral_patterns": self.behavioral_patterns,
            "preference_weights": self.preference_weights,
            "metadata": self.metadata
        }

    def get_preference_summary(self) -> str:
        """获取偏好摘要"""
        max_pref = max(self.preference_weights.items(), key=lambda x: x[1])
        return f"用户最重视: {max_pref[0]} (权重: {max_pref[1]:.2f})"
```

### 2.2 扩展画像 (ExtendedProfile)

```python
@dataclass
class ExtendedProfile(BaseProfile):
    """扩展用户画像 - 包含更深层次的特征"""

    # 环境价值观
    environmental_values: Dict = field(default_factory=lambda: {
        "climate_concern": 0.5,          # 气候关注程度 [0,1]
        "renewable_preference": 0.5,     # 可再生能源偏好 [0,1]
        "local_grid_awareness": 0.3,     # 对本地电网的了解程度 [0,1]
    })

    # 充电灵活性
    charging_flexibility: Dict = field(default_factory=lambda: {
        "schedule_flexibility": 0.5,     # 调度灵活性 [0,1]
        "location_flexibility": 0.5,     # 地点灵活性 [0,1]
        "power_flexibility": 0.5,        # 功率灵活性 [0,1]
        "v2g_acceptance": 0.0,          # V2G接受度 [0,1]
    })

    # 社会影响因素
    social_factors: Dict = field(default_factory=lambda: {
        "peer_influence": 0.3,           # 同伴影响度 [0,1]
        "community_participation": 0.2, # 社区参与度 [0,1]
        "social_norm_sensitivity": 0.4,  # 社会规范敏感度 [0,1]
    })

    # 长期行为预测
    behavior_prediction: Dict = field(default_factory=lambda: {
        "churn_risk": 0.1,              # 流失风险 [0,1]
        "adoption_likelihood": 0.7,     # 新功能采用可能性 [0,1]
        "recommendation_probability": 0.6 # 推荐他人概率 [0,1]
    })
```

---

## 三、特征提取器

### 3.1 碳敏感度提取器

```python
class CarbonSensitivityExtractor:
    """碳敏感度提取器"""

    def __init__(self):
        self.indicators = {
            "explicit_carbon_preference": 0.3,   # 明确表示碳偏好
            "green_energy_selection": 0.25,       # 选择绿色能源
            "carbon_feedback_positive": 0.2,      # 对碳减排的正面反馈
            "carbon_inquiry_frequency": 0.15,     # 碳相关询问频率
            "willingness_to_delay": 0.1,         # 为低碳愿意延迟充电
        }

    def extract(self, user_data: Dict) -> float:
        """
        提取碳敏感度分数 [0,1]

        信号来源:
        1. 用户主动选择"绿色充电"
        2. 查询碳减排效果
        3. 为降低碳排放愿意调整充电时间
        4. 对碳减排结果的正面反馈
        """
        score = 0.0

        # 1. 检查显式偏好
        if user_data.get("preferences", {}).get("carbon_priority"):
            score += self.indicators["explicit_carbon_preference"]

        # 2. 检查绿色能源选择历史
        green_sessions = user_data.get("charging_history", {}).get("green_ratio_avg", 0)
        score += green_sessions * self.indicators["green_energy_selection"]

        # 3. 检查碳相关反馈
        carbon_feedback = user_data.get("feedback_history", {}).get("carbon_positive_ratio", 0)
        score += carbon_feedback * self.indicators["carbon_feedback_positive"]

        # 4. 检查碳查询频率
        carbon_inquiry_rate = user_data.get("interaction_history", {}).get("carbon_inquiry_rate", 0)
        score += min(carbon_inquiry_rate, 1) * self.indicators["carbon_inquiry_frequency"]

        # 5. 检查延迟意愿
        delay_willingness = user_data.get("behavior_signals", {}).get("willingness_to_delay_for_carbon", 0)
        score += delay_willingness * self.indicators["willingness_to_delay"]

        return min(score, 1.0)
```

### 3.2 成本敏感度提取器

```python
class CostSensitivityExtractor:
    """成本敏感度提取器"""

    def extract(self, user_data: Dict) -> float:
        """
        提取成本敏感度分数 [0,1]

        信号来源:
        1. 主动查询电价
        2. 选择谷电时段
        3. 对价格变化敏感
        4. 成本相关反馈
        """
        score = 0.0

        # 价格查询频率
        price_inquiry = user_data.get("interaction_history", {}).get("price_inquiry_rate", 0)
        score += min(price_inquiry * 2, 0.4)

        # 谷电时段选择比例
        offpeak_ratio = user_data.get("charging_history", {}).get("offpeak_ratio", 0)
        score += offpeak_ratio * 0.3

        # 成本反馈
        cost_feedback = user_data.get("feedback_history", {}).get("cost_concern_ratio", 0)
        score += cost_feedback * 0.3

        return min(score, 1.0)
```

### 3.3 时间敏感度提取器

```python
class TimeSensitivityExtractor:
    """时间敏感度提取器"""

    def extract(self, user_data: Dict) -> float:
        """
        提取时间敏感度分数 [0,1]

        信号来源:
        1. 充电时间紧迫性表达
        2. 对延迟充电的接受度
        3. 充电时间模式稳定性
        4. 提前充电的频率
        """
        score = 0.0

        # 紧迫性表达
        urgency_ratio = user_data.get("interaction_history", {}).get("urgency_expression_ratio", 0)
        score += urgency_ratio * 0.4

        # 延迟接受度 (反向)
        delay_acceptance = user_data.get("behavior_signals", {}).get("delay_acceptance", 0.5)
        score += (1 - delay_acceptance) * 0.3

        # 时间模式稳定性 (稳定=不敏感)
        pattern_stability = user_data.get("behavioral_patterns", {}).get("time_pattern_stability", 0.5)
        score += (1 - pattern_stability) * 0.3

        return min(score, 1.0)
```

---

## 四、用户分群

### 4.1 分群算法

```python
class UserSegmenter:
    """用户分群器"""

    def segment(self, profile: BaseProfile) -> UserSegment:
        """
        根据画像特征进行用户分群

        分群逻辑:
        1. 碳敏感型: carbon_sensitivity > 0.7 且 carbon权重最高
        2. 成本敏感型: cost_sensitivity > 0.7 且 cost权重最高
        3. 时间紧迫型: time_sensitivity > 0.7
        4. 平衡型: 各项指标均衡
        5. 技术型: tech_familiarity > 0.7 且主动使用高级功能
        6. 被动型: 各项指标都低，交互频率低
        """
        features = profile.dynamic_features
        weights = profile.preference_weights

        # 检查是否为技术型
        if features["tech_familiarity"] > 0.7:
            advanced_usage = profile.metadata.get("advanced_feature_usage", 0)
            if advanced_usage > 0.5:
                return UserSegment.TECH_SAVVY

        # 检查是否为被动型
        if profile.metadata.get("interaction_count", 0) < 5:
            if all(f < 0.4 for f in features.values()):
                return UserSegment.PASSIVE

        # 检查主导偏好
        max_weight = max(weights.items(), key=lambda x: x[1])
        sensitivity = features[f"{max_weight[0]}_sensitivity"]

        if sensitivity > 0.7:
            if max_weight[0] == "carbon":
                return UserSegment.CARBON_CONSCIOUS
            elif max_weight[0] == "cost":
                return UserSegment.COST_SENSITIVE
            elif max_weight[0] == "time":
                return UserSegment.TIME_URGENT

        # 默认为平衡型
        return UserSegment.BALANCED
```

### 4.2 分群特征

| 分群 | 碳敏感 | 成本敏感 | 时间敏感 | 特点 |
|------|--------|----------|----------|------|
| 碳敏感型 | 高 (>0.7) | 中低 | 中低 | 愿意为低碳延迟充电，主动查询碳数据 |
| 成本敏感型 | 中低 | 高 (>0.7) | 中低 | 关注电价，优先选择谷电 |
| 时间紧迫型 | 中低 | 中低 | 高 (>0.7) | 快充为主，不接受延迟 |
| 平衡型 | 中 | 中 | 中 | 综合考虑各因素 |
| 技术型 | 高 | 中 | 中 | 使用V2G等高级功能 |
| 被动型 | 低 | 低 | 低 | 较少交互，使用默认设置 |

---

## 五、画像管理器

### 5.1 核心管理类

```python
from typing import Optional
from datetime import datetime
import json

class UserProfileManager:
    """用户画像管理器"""

    def __init__(self, storage_backend="postgres"):
        self.storage = storage_backend
        self.extractors = {
            "carbon_sensitivity": CarbonSensitivityExtractor(),
            "cost_sensitivity": CostSensitivityExtractor(),
            "time_sensitivity": TimeSensitivityExtractor(),
        }

    async def get_profile(self, user_id: str) -> BaseProfile:
        """获取用户画像"""
        raw_data = await self._load_profile(user_id)
        return BaseProfile(**raw_data)

    async def update_profile(
        self,
        user_id: str,
        update_data: Dict,
        update_type: str = "incremental"
    ) -> BaseProfile:
        """
        更新用户画像

        update_type:
        - incremental: 增量更新 (移动平均)
        - full: 全量更新
        - feedback: 基于反馈的调整
        """
        profile = await self.get_profile(user_id)

        if update_type == "incremental":
            profile = self._incremental_update(profile, update_data)
        elif update_type == "feedback":
            profile = self._feedback_update(profile, update_data)
        else:
            profile = self._full_update(profile, update_data)

        # 更新分群
        segmenter = UserSegmenter()
        profile.metadata["segment"] = segmenter.segment(profile).value
        profile.metadata["last_updated"] = datetime.now().isoformat()

        await self._save_profile(user_id, profile.to_dict())
        return profile

    def _incremental_update(self, profile: BaseProfile, data: Dict) -> BaseProfile:
        """增量更新 (指数移动平均)"""
        alpha = 0.1  # 学习率

        for feature_name, extractor in self.extractors.items():
            new_value = extractor.extract(data)
            old_value = profile.dynamic_features[feature_name]
            profile.dynamic_features[feature_name] = (
                alpha * new_value + (1 - alpha) * old_value
            )

        return profile

    def _feedback_update(self, profile: BaseProfile, feedback: Dict) -> BaseProfile:
        """基于反馈调整画像"""
        feedback_type = feedback.get("type")

        if feedback_type == "carbon_positive":
            # 正面碳反馈 → 提高碳敏感度
            profile.dynamic_features["carbon_sensitivity"] = min(
                profile.dynamic_features["carbon_sensitivity"] + 0.05, 1.0
            )
        elif feedback_type == "cost_concern":
            # 成本关注 → 提高成本敏感度
            profile.dynamic_features["cost_sensitivity"] = min(
                profile.dynamic_features["cost_sensitivity"] + 0.05, 1.0
            )
        elif feedback_type == "time_complaint":
            # 时间投诉 → 提高时间敏感度
            profile.dynamic_features["time_sensitivity"] = min(
                profile.dynamic_features["time_sensitivity"] + 0.05, 1.0
            )

        return profile

    async def _load_profile(self, user_id: str) -> Dict:
        """从存储加载画像"""
        # 实现取决于存储后端
        pass

    async def _save_profile(self, user_id: str, profile_data: Dict):
        """保存画像到存储"""
        # 实现取决于存储后端
        pass
```

### 5.2 画像服务API

```python
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="User Profile Service")

class ProfileRequest(BaseModel):
    user_id: str
    update_data: Dict
    update_type: str = "incremental"

@app.get("/profile/{user_id}")
async def get_user_profile(user_id: str):
    """获取用户画像"""
    manager = UserProfileManager()
    profile = await manager.get_profile(user_id)
    return profile.to_dict()

@app.post("/profile/{user_id}/update")
async def update_user_profile(user_id: str, request: ProfileRequest):
    """更新用户画像"""
    manager = UserProfileManager()
    profile = await manager.update_profile(
        user_id,
        request.update_data,
        request.update_type
    )
    return profile.to_dict()

@app.get("/profile/{user_id}/segment")
async def get_user_segment(user_id: str):
    """获取用户分群"""
    manager = UserProfileManager()
    profile = await manager.get_profile(user_id)
    segmenter = UserSegmenter()
    segment = segmenter.segment(profile)
    return {"segment": segment.value, "confidence": 0.8}
```

---

## 六、画像驱动的策略个性化

### 6.1 策略参数调整

```python
class ProfileBasedStrategyAdjuster:
    """基于画像的策略调整器"""

    def adjust_strategy_params(
        self,
        base_params: Dict,
        profile: BaseProfile
    ) -> Dict:
        """
        根据用户画像调整策略参数

        调整项:
        1. 碳优先级 → 碳敏感度
        2. 成本优先级 → 成本敏感度
        3. 时间缓冲 → 时间敏感度
        4. V2G参与 → V2G意愿度
        """
        params = base_params.copy()

        # 调整偏好权重
        params["preference_weights"] = {
            "carbon": profile.dynamic_features["carbon_sensitivity"],
            "cost": profile.dynamic_features["cost_sensitivity"],
            "time": profile.dynamic_features["time_sensitivity"]
        }

        # 归一化权重
        total = sum(params["preference_weights"].values())
        params["preference_weights"] = {
            k: v / total for k, v in params["preference_weights"].items()
        }

        # 调整时间缓冲
        base_buffer = params.get("time_buffer_minutes", 30)
        time_flexibility = 1 - profile.dynamic_features["time_sensitivity"]
        params["time_buffer_minutes"] = int(base_buffer * (1 + time_flexibility))

        # 调整V2G参数
        if profile.dynamic_features["v2g_willingness"] > 0.5:
            params["v2g_enabled"] = True
            params["v2g_max_ratio"] = profile.dynamic_features["v2g_willingness"]

        return params
```

### 6.2 对话风格适配

```python
class ProfileBasedDialogueAdapter:
    """基于画像的对话风格适配器"""

    def get_system_prompt(self, profile: BaseProfile) -> str:
        """
        根据用户画像生成适配的系统提示词

        适配维度:
        1. 技术细节深度 → tech_familiarity
        2. 环境价值观强调 → environmental_values
        3. 对话简洁度 → interaction_style
        """
        base_prompt = "你是一个电动汽车充电策略助手。"

        # 技术型用户
        if profile.dynamic_features["tech_familiarity"] > 0.7:
            base_prompt += """
            用户技术熟悉度高，可以提供详细的技术参数和算法说明。
            包含碳强度数据、LCA计算细节、电网状态等。
            """
        # 被动型用户
        elif profile.metadata.get("segment") == "passive":
            base_prompt += """
            用户偏好简洁明了的解释，避免过多技术细节。
            重点说明充电时间和预期结果。
            """

        # 碳敏感型用户
        if profile.dynamic_features["carbon_sensitivity"] > 0.7:
            base_prompt += """
            用户重视环境效益，优先强调碳减排效果。
            主动提供绿色电力比例和碳排放对比。
            """

        # 成本敏感型用户
        if profile.dynamic_features["cost_sensitivity"] > 0.7:
            base_prompt += """
            用户关注充电成本，重点说明电价信息。
            突出谷电时段和成本节省。
            """

        return base_prompt
```

---

## 七、冷启动处理

### 7.1 新用户画像初始化

```python
class ColdStartProfileInitializer:
    """冷启动画像初始化器"""

    def initialize_profile(
        self,
        user_id: str,
        registration_data: Dict
    ) -> BaseProfile:
        """
        为新用户初始化画像

        使用规则 + 默认值 + 少量显式偏好
        """
        profile = BaseProfile(user_id=user_id)

        # 从注册数据提取静态特征
        profile.static_features.update({
            "vehicle_model": registration_data.get("vehicle_model"),
            "battery_capacity": registration_data.get("battery_capacity"),
            "max_charging_power": registration_data.get("max_charging_power"),
        })

        # 使用注册问卷的显式偏好
        preferences = registration_data.get("preferences", {})
        if preferences.get("care_about_carbon"):
            profile.dynamic_features["carbon_sensitivity"] = 0.7
        if preferences.get("price_sensitive"):
            profile.dynamic_features["cost_sensitivity"] = 0.7
        if preferences.get("often_in_rush"):
            profile.dynamic_features["time_sensitivity"] = 0.7

        # 默认平衡权重
        profile.preference_weights = {"carbon": 0.33, "cost": 0.33, "time": 0.34}

        # 标记为冷启动
        profile.metadata["data_confidence"] = 0.3
        profile.metadata["is_cold_start"] = True

        return profile
```

### 7.2 冷启动问卷设计

```python
COLD_START_QUESTIONNAIRE = {
    "primary_concern": {
        "question": "充电时你最关心什么？",
        "options": [
            {"value": "carbon", "text": "减少碳排放"},
            {"value": "cost", "text": "降低充电成本"},
            {"value": "time", "text": "快速完成充电"},
            {"value": "balance", "text": "综合考虑"}
        ],
        "mapping": {
            "carbon": {"carbon_sensitivity": 0.8},
            "cost": {"cost_sensitivity": 0.8},
            "time": {"time_sensitivity": 0.8},
            "balance": {}
        }
    },
    "flexibility": {
        "question": "你能否接受稍微延迟充电以获得更好的效果？",
        "options": [
            {"value": "always", "text": "完全可以"},
            {"value": "sometimes", "text": "可以接受"},
            {"value": "rarely", "text": "不太愿意"},
            {"value": "never", "text": "绝对不行"}
        ],
        "mapping": {
            "always": {"schedule_flexibility": 0.9, "time_sensitivity": 0.2},
            "sometimes": {"schedule_flexibility": 0.6, "time_sensitivity": 0.5},
            "rarely": {"schedule_flexibility": 0.3, "time_sensitivity": 0.7},
            "never": {"schedule_flexibility": 0.1, "time_sensitivity": 0.9}
        }
    },
    "v2g_interest": {
        "question": "你是否愿意让车辆向电网反向送电（可获得报酬）？",
        "options": [
            {"value": "very_interested", "text": "非常愿意"},
            {"value": "interested", "text": "可以考虑"},
            {"value": "uncertain", "text": "不太了解"},
            {"value": "not_interested", "text": "不愿意"}
        ],
        "mapping": {
            "very_interested": {"v2g_willingness": 0.9},
            "interested": {"v2g_willingness": 0.6},
            "uncertain": {"v2g_willingness": 0.3},
            "not_interested": {"v2g_willingness": 0.0}
        }
    }
}
```

---

## 八、数据存储

### 8.1 存储Schema

```sql
-- 用户画像主表
CREATE TABLE user_profiles (
    user_id VARCHAR(64) PRIMARY KEY,
    static_features JSONB NOT NULL,
    dynamic_features JSONB NOT NULL,
    behavioral_patterns JSONB NOT NULL,
    preference_weights JSONB NOT NULL,
    metadata JSONB NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 画像变更历史
CREATE TABLE profile_history (
    id SERIAL PRIMARY KEY,
    user_id VARCHAR(64) REFERENCES user_profiles(user_id),
    old_value JSONB,
    new_value JSONB,
    change_type VARCHAR(32),  -- incremental, feedback, full
    change_reason TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 特征提取日志
CREATE TABLE feature_extraction_log (
    id SERIAL PRIMARY KEY,
    user_id VARCHAR(64),
    feature_name VARCHAR(64),
    extraction_method VARCHAR(64),
    input_data JSONB,
    extracted_value FLOAT,
    confidence FLOAT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 创建索引
CREATE INDEX idx_profiles_segment ON user_profiles ((metadata->>'segment'));
CREATE INDEX idx_profiles_updated ON user_profiles (updated_at);
CREATE INDEX idx_history_user ON profile_history (user_id, created_at);
```

---

## 九、隐私与合规

### 9.1 数据隐私

```python
class PrivacyCompliantProfileManager(UserProfileManager):
    """隐私合规的画像管理器"""

    def __init__(self):
        super().__init__()
        self.retention_days = 365
        self.anonymization_fields = [
            "vehicle_model",
            "home_location",
            "work_location"
        ]

    async def anonymize_profile(self, user_id: str):
        """匿名化用户画像 (GDPR合规)"""
        profile = await self.get_profile(user_id)

        # 匿名化敏感字段
        for field in self.anonymization_fields:
            if field in profile.static_features:
                profile.static_features[field] = "REDACTED"

        # 保留聚合特征
        profile.static_features["battery_capacity"] = self._bucketize(
            profile.static_features["battery_capacity"]
        )

        await self._save_profile(user_id, profile.to_dict())

    def _bucketize(self, value: float) -> str:
        """将连续值离散化为区间"""
        if value < 50:
            return "small"
        elif value < 80:
            return "medium"
        else:
            return "large"

    async def delete_profile(self, user_id: str):
        """删除用户画像 (GDPR被遗忘权)"""
        await self._hard_delete(user_id)
```
