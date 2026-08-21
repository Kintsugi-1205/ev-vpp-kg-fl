"""P1-6 冷启动 ColdStartProfileInitializer + 三题问卷测试。

覆盖 DoD：
1. 无 answers → carbon/cost/time_sensitivity 全 0.5、is_cold_start=True、data_confidence=0.3。
2. answers primary_concern=carbon → carbon_sensitivity=0.7。
3. flexibility never → time_sensitivity=0.9；always → 0.2。
4. v2g_interest very → v2g_willingness=0.9。
5. registration 映射进 static_features。
6. 问卷常量结构完整。
"""

from __future__ import annotations

import pytest

from ev_charging.recsys.cold_start import COLD_START_QUESTIONNAIRE, ColdStartProfileInitializer
from ev_charging.recsys.profile import BaseProfile


# -- DoD 1: 无 answers → 全维中性 ----------------------------------------
class TestNoAnswers:
    def test_returns_base_profile(self) -> None:
        # Arrange
        init = ColdStartProfileInitializer()

        # Act
        profile = init.initialize("u1")

        # Assert
        assert isinstance(profile, BaseProfile)
        assert profile.user_id == "u1"

    def test_neutral_sensitivities(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1")
        d = profile.dynamic_features
        assert d["carbon_sensitivity"] == 0.5
        assert d["cost_sensitivity"] == 0.5
        assert d["time_sensitivity"] == 0.5

    def test_cold_start_metadata(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1")
        assert profile.metadata["is_cold_start"] is True
        assert profile.metadata["data_confidence"] == 0.3

    def test_none_answers_explicit(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers=None)
        assert profile.dynamic_features["carbon_sensitivity"] == 0.5


# -- DoD 2: primary_concern 映射 -----------------------------------------
class TestPrimaryConcern:
    def test_carbon(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"primary_concern": "carbon"})
        assert profile.dynamic_features["carbon_sensitivity"] == 0.7

    def test_cost(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"primary_concern": "cost"})
        assert profile.dynamic_features["cost_sensitivity"] == 0.7

    def test_time(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"primary_concern": "time"})
        assert profile.dynamic_features["time_sensitivity"] == 0.7

    def test_balanced_keeps_neutral(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"primary_concern": "balanced"})
        assert profile.dynamic_features["carbon_sensitivity"] == 0.5
        assert profile.dynamic_features["cost_sensitivity"] == 0.5


# -- DoD 3: flexibility 映射 ---------------------------------------------
class TestFlexibility:
    def test_never(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"flexibility": "never"})
        assert profile.dynamic_features["time_sensitivity"] == 0.9

    def test_always(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"flexibility": "always"})
        assert profile.dynamic_features["time_sensitivity"] == 0.2

    def test_sometimes(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"flexibility": "sometimes"})
        assert profile.dynamic_features["time_sensitivity"] == 0.5

    def test_rarely(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"flexibility": "rarely"})
        assert profile.dynamic_features["time_sensitivity"] == 0.7


# -- DoD 4: v2g_interest 映射 --------------------------------------------
class TestV2GInterest:
    def test_very(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"v2g_interest": "very"})
        assert profile.dynamic_features["v2g_willingness"] == 0.9

    def test_interested(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"v2g_interest": "interested"})
        assert profile.dynamic_features["v2g_willingness"] == 0.6

    def test_uncertain(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"v2g_interest": "uncertain"})
        assert profile.dynamic_features["v2g_willingness"] == 0.3

    def test_no(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"v2g_interest": "no"})
        assert profile.dynamic_features["v2g_willingness"] == 0.0


# -- DoD 5: registration 映射 --------------------------------------------
class TestRegistration:
    def test_static_features_mapped(self) -> None:
        init = ColdStartProfileInitializer()
        registration = {
            "vehicle_model": "Model 3",
            "battery_capacity": 60.0,
            "max_charging_power": 11.0,
        }
        profile = init.initialize("u1", registration=registration)
        s = profile.static_features
        assert s["vehicle_model"] == "Model 3"
        assert s["battery_capacity"] == 60.0
        assert s["max_charging_power"] == 11.0

    def test_partial_registration(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", registration={"vehicle_model": "BYD"})
        assert profile.static_features["vehicle_model"] == "BYD"
        # 未提供的键保持默认 None
        assert profile.static_features["battery_capacity"] is None

    def test_ignores_unknown_keys(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", registration={"unknown_field": 123})
        assert "unknown_field" not in profile.static_features


# -- DoD 6: 问卷常量结构 -------------------------------------------------
class TestQuestionnaireStructure:
    def test_three_questions(self) -> None:
        assert set(COLD_START_QUESTIONNAIRE.keys()) == {
            "primary_concern",
            "flexibility",
            "v2g_interest",
        }

    @pytest.mark.parametrize("key", ["primary_concern", "flexibility", "v2g_interest"])
    def test_question_has_text_and_options(self, key: str) -> None:
        q = COLD_START_QUESTIONNAIRE[key]
        assert isinstance(q["question"], str) and q["question"]
        assert isinstance(q["options"], list) and len(q["options"]) >= 2

    @pytest.mark.parametrize("key", ["primary_concern", "flexibility", "v2g_interest"])
    def test_options_have_value_and_text(self, key: str) -> None:
        for opt in COLD_START_QUESTIONNAIRE[key]["options"]:
            assert "value" in opt and isinstance(opt["value"], str)
            assert "text" in opt and isinstance(opt["text"], str)

    def test_primary_concern_carbon_mapping(self) -> None:
        mapping = COLD_START_QUESTIONNAIRE["primary_concern"]["mapping"]
        assert mapping["carbon"] == {"carbon_sensitivity": 0.7}
        assert mapping["balanced"] == {}

    def test_flexibility_mapping(self) -> None:
        mapping = COLD_START_QUESTIONNAIRE["flexibility"]["mapping"]
        assert mapping["always"] == {"time_sensitivity": 0.2}
        assert mapping["never"] == {"time_sensitivity": 0.9}

    def test_v2g_mapping(self) -> None:
        mapping = COLD_START_QUESTIONNAIRE["v2g_interest"]["mapping"]
        assert mapping["very"] == {"v2g_willingness": 0.9}
        assert mapping["no"] == {"v2g_willingness": 0.0}


# -- 组合 + 健壮性 -------------------------------------------------------
class TestCombined:
    def test_full_answers(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize(
            "u1",
            registration={"vehicle_model": "Model Y"},
            answers={
                "primary_concern": "carbon",
                "flexibility": "always",
                "v2g_interest": "no",
            },
        )
        d = profile.dynamic_features
        assert d["carbon_sensitivity"] == 0.7
        assert d["time_sensitivity"] == 0.2
        assert d["v2g_willingness"] == 0.0
        assert profile.static_features["vehicle_model"] == "Model Y"
        assert profile.metadata["is_cold_start"] is True

    def test_unknown_answer_value_ignored(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"primary_concern": "garbage"})
        # 未知选项不改动默认中性
        assert profile.dynamic_features["carbon_sensitivity"] == 0.5

    def test_unknown_question_key_ignored(self) -> None:
        init = ColdStartProfileInitializer()
        profile = init.initialize("u1", answers={"not_a_question": "x"})
        assert profile.dynamic_features["carbon_sensitivity"] == 0.5
