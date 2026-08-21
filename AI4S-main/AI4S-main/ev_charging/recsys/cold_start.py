"""冷启动用户画像初始化（P1-6）。

新用户无历史行为数据时的画像构造策略（决策 D3）：
- 无问卷 → 全维敏感度中性 0.5、data_confidence=0.3、is_cold_start=True；
- 完成三题问卷 → 命中维度置目标值（如 0.7），其余仍为中性。

三题问卷 ``COLD_START_QUESTIONNAIRE`` 以最小交互成本采集最关键偏好：
最关心维度（碳/费用/时间/均衡）、充电时间灵活度、V2G 意愿。

recsys 自包含：仅依赖 ``recsys.profile``，不引入 credit/trust。KISS。
"""

from __future__ import annotations

from typing import Dict, Optional

from ev_charging.recsys.profile import BaseProfile

# 冷启动统一元数据（决策 D3）
_COLD_START_CONFIDENCE = 0.3

# registration 中允许映射进 static_features 的键（白名单）
_REGISTRATION_KEYS = ("vehicle_model", "battery_capacity", "max_charging_power")

# 三题问卷：每题含中文问题、选项列表（value/text）、选项→特征映射。
# mapping 中空 dict 表示该选项不改动任何默认敏感度（保持中性）。
COLD_START_QUESTIONNAIRE: Dict[str, dict] = {
    "primary_concern": {
        "question": "充电时您最关心什么？",
        "options": [
            {"value": "carbon", "text": "低碳环保，多用绿电"},
            {"value": "cost", "text": "省钱，电费越低越好"},
            {"value": "time", "text": "省时，充电越快越好"},
            {"value": "balanced", "text": "都差不多，综合最优"},
        ],
        "mapping": {
            "carbon": {"carbon_sensitivity": 0.7},
            "cost": {"cost_sensitivity": 0.7},
            "time": {"time_sensitivity": 0.7},
            "balanced": {},
        },
    },
    "flexibility": {
        "question": "为了更低碳或更便宜，您能接受延迟充电吗？",
        "options": [
            {"value": "always", "text": "完全可以，随时都行"},
            {"value": "sometimes", "text": "有时可以"},
            {"value": "rarely", "text": "很少，尽量别等"},
            {"value": "never", "text": "不行，要尽快充满"},
        ],
        "mapping": {
            "always": {"time_sensitivity": 0.2},
            "sometimes": {"time_sensitivity": 0.5},
            "rarely": {"time_sensitivity": 0.7},
            "never": {"time_sensitivity": 0.9},
        },
    },
    "v2g_interest": {
        "question": "是否愿意参与 V2G（车辆向电网放电）？",
        "options": [
            {"value": "very", "text": "非常愿意"},
            {"value": "interested", "text": "有兴趣"},
            {"value": "uncertain", "text": "不确定"},
            {"value": "no", "text": "不愿意"},
        ],
        "mapping": {
            "very": {"v2g_willingness": 0.9},
            "interested": {"v2g_willingness": 0.6},
            "uncertain": {"v2g_willingness": 0.3},
            "no": {"v2g_willingness": 0.0},
        },
    },
}


class ColdStartProfileInitializer:
    """为新用户构造初始 ``BaseProfile``（决策 D3）。

    无任何历史行为，依据可选的注册信息与三题问卷答案生成画像；
    所有动态敏感度默认中性 0.5，命中问卷选项的维度覆写为目标值。
    """

    def initialize(
        self,
        user_id: str,
        registration: Optional[dict] = None,
        answers: Optional[dict] = None,
    ) -> BaseProfile:
        """构造冷启动画像。

        :param user_id: 用户唯一标识。
        :param registration: 可选注册信息，仅白名单键映射进 static_features
            （vehicle_model/battery_capacity/max_charging_power）。
        :param answers: 可选三题问卷答案，形如
            ``{"primary_concern": "carbon", "flexibility": "always", "v2g_interest": "no"}``；
            按 ``COLD_START_QUESTIONNAIRE`` 的 mapping 覆写对应敏感度。
        :return: 经 ``BaseProfile.__post_init__`` 裁剪归一后的画像。
        """
        static_features = self._build_static_features(registration)
        dynamic_features = self._build_dynamic_features(answers)

        return BaseProfile(
            user_id=user_id,
            static_features=static_features,
            dynamic_features=dynamic_features,
            metadata={
                "is_cold_start": True,
                "data_confidence": _COLD_START_CONFIDENCE,
            },
        )

    @staticmethod
    def _build_static_features(registration: Optional[dict]) -> dict:
        """从注册信息提取白名单字段（BaseProfile 会补全其余默认键）。"""
        if not registration:
            return {}
        return {
            key: registration[key]
            for key in _REGISTRATION_KEYS
            if key in registration
        }

    @staticmethod
    def _build_dynamic_features(answers: Optional[dict]) -> dict:
        """全维中性 0.5，再按问卷答案覆写命中维度。"""
        # 显式给出三个核心敏感度为中性，确保无问卷时即为 0.5（不依赖默认值语义）
        dynamic: Dict[str, float] = {
            "carbon_sensitivity": 0.5,
            "cost_sensitivity": 0.5,
            "time_sensitivity": 0.5,
            "convenience_sensitivity": 0.5,
        }
        if not answers:
            return dynamic

        for question_key, choice in answers.items():
            question = COLD_START_QUESTIONNAIRE.get(question_key)
            if question is None:
                continue  # 未知问题键，忽略
            overrides = question["mapping"].get(choice)
            if not overrides:
                continue  # 未知选项或 balanced（空映射）：保持中性
            dynamic.update(overrides)

        return dynamic
