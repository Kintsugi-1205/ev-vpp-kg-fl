"""
Phase 21 全层集成测试
====================
覆盖层1(确定性引擎) + 层2(LLM工具层) + 层3(多模态) + 跨层集成。

补充 test_recsys_integration.py (层1) 和 manual_e2e_llm.py (LLM依赖, 手动脚本) 的覆盖空白:
  - ToolRegistry 全量 dispatch 测试
  - IntentParser fallback 规则引擎
  - Narrator GroundingValidator (幻觉拦截)
  - ProactiveEngine 异常检测
  - ConversationMemory 偏好提取
  - AR Payload 构建
  - TTS/ASR 可用性检测
  - 跨层端到端: 文本输入 → 推荐 → AR → 语音输出
"""

import asyncio
import json
import re
from pathlib import Path

import pytest

# Layer 1 imports
from ev_charging.recsys.optimizer import CandidatePlan, ChargingOptimizer
from ev_charging.recsys.station import (
    SHANGHAI_DEMO_STATIONS,
    Station,
    UserLocation,
    distance_to_station,
    find_nearby,
    haversine_km,
)
from ev_charging.recsys.tariff import TariffModel

# Layer 2 imports
from ev_charging.recsys.agents.intent_parser import ChargingIntent, IntentParser
from ev_charging.recsys.agents.memory import ConversationMemory, UserPreferences
from ev_charging.recsys.agents.narrator import (
    GroundingResult,
    GroundingValidator,
    Narrator,
    extract_numbers,
    extract_numbers_from_data,
)
from ev_charging.recsys.agents.proactive import (
    AnomalyDetector,
    ProactiveEngine,
    ProactiveSuggestion,
    UserProfile,
)
from ev_charging.recsys.tools.registry import ToolRegistry

# Layer 3 imports
from ev_charging.recsys.modal.ar_payload import (
    ARHudText,
    ARPayload,
    ARRoutePolyline,
    ARStationMarker,
    build_ar_payload,
)
from ev_charging.recsys.modal.asr import ASR
from ev_charging.recsys.modal.tts import TTS


# ===========================================================================
# Layer 2: Tool Registry
# ===========================================================================

class TestToolRegistry:
    """工具注册表测试。"""

    @pytest.mark.unit
    def test_all_tools_registered(self):
        """6 个工具全部注册。"""
        reg = ToolRegistry()
        tools = reg.list_tools()
        expected = {
            "estimate_cost", "find_nearby_stations", "rank_stations",
            "get_ci_forecast", "grade_episode", "verify_receipt",
        }
        assert set(tools) == expected

    @pytest.mark.unit
    def test_openai_schema_format(self):
        """Tool 定义符合 OpenAI function-calling 格式。"""
        reg = ToolRegistry()
        defs = reg.get_tool_definitions()
        for d in defs:
            assert d["type"] == "function"
            fn = d["function"]
            assert "name" in fn
            assert "description" in fn
            assert "parameters" in fn
            assert fn["parameters"]["type"] == "object"

    @pytest.mark.unit
    def test_estimate_cost_all_periods(self):
        """费用计算覆盖峰/平/谷三个时段。"""
        reg = ToolRegistry()
        periods_seen = set()
        for hour in [2, 12, 19]:
            result = reg.dispatch("estimate_cost", {"kwh": 30, "hour": hour})
            assert result["cost_cny"] > 0
            assert result["kwh"] == 30
            periods_seen.add(result["period"])
        assert periods_seen == {"valley", "flat", "peak"}

    @pytest.mark.unit
    def test_find_nearby_returns_distances(self):
        """附近站点搜索返回正确距离。"""
        reg = ToolRegistry()
        result = reg.dispatch("find_nearby_stations", {
            "latitude": 31.2304, "longitude": 121.4737,
            "max_radius_km": 10,
        })
        assert result["total"] > 0
        for s in result["stations"]:
            assert s["distance_km"] >= 0
            assert s["distance_km"] <= 10

    @pytest.mark.unit
    def test_rank_stations_pareto(self):
        """站点排名返回 Pareto 标记。"""
        reg = ToolRegistry()
        result = reg.dispatch("rank_stations", {
            "latitude": 31.2304, "longitude": 121.4737,
            "kwh": 30, "cost_weight": 0.5,
        })
        assert len(result["recommendations"]) > 0
        assert result["pareto_count"] > 0
        # Top recommendation should have all fields
        top = result["recommendations"][0]
        for key in ["station_id", "hour", "cost_cny", "carbon_kg", "grade", "score"]:
            assert key in top

    @pytest.mark.unit
    def test_grade_episode_boundaries(self):
        """碳信用分级边界值测试。"""
        reg = ToolRegistry()
        # A grade: ratio < 0.6 → CI < 240
        r = reg.dispatch("grade_episode", {"ci_g_kwh": 150, "baseline_ci": 400})
        assert r["grade"] == "A"
        assert r["factor"] == 1.0

        # B grade: 0.6 ≤ ratio < 0.9 → 240 ≤ CI < 360
        r = reg.dispatch("grade_episode", {"ci_g_kwh": 300, "baseline_ci": 400})
        assert r["grade"] == "B"
        assert r["factor"] == 0.7

        # C grade: ratio ≥ 0.9 → CI ≥ 360
        r = reg.dispatch("grade_episode", {"ci_g_kwh": 450, "baseline_ci": 400})
        assert r["grade"] == "C"
        assert r["factor"] == 0.3

    @pytest.mark.unit
    def test_verify_receipt_valid_format(self):
        """有效回执 ID 验证通过。"""
        reg = ToolRegistry()
        r = reg.dispatch("verify_receipt", {"receipt_id": "REC-20260613-abc123"})
        assert r["verified"] is True

    @pytest.mark.unit
    def test_verify_receipt_invalid_format(self):
        """无效回执 ID 验证失败。"""
        reg = ToolRegistry()
        r = reg.dispatch("verify_receipt", {"receipt_id": "INVALID"})
        assert r["verified"] is False

    @pytest.mark.unit
    def test_dispatch_unknown_tool_raises(self):
        """调用不存在的工具抛异常。"""
        reg = ToolRegistry()
        with pytest.raises(ValueError, match="Unknown tool"):
            reg.dispatch("nonexistent_tool", {})

    @pytest.mark.unit
    def test_dispatch_json_roundtrip(self):
        """JSON 字符串 dispatch 正确往返。"""
        reg = ToolRegistry()
        result_json = reg.dispatch_json("estimate_cost", '{"kwh": 20, "hour": 3}')
        result = json.loads(result_json)
        assert result["cost_cny"] > 0
        assert result["kwh"] == 20


# ===========================================================================
# Layer 2: Intent Parser (Fallback Mode)
# ===========================================================================

class TestIntentParserFallback:
    """意图解析器 fallback 规则引擎测试 (无需 LLM)。"""

    def _fallback_parse(self, text: str) -> ChargingIntent:
        """Directly invoke fallback parser."""
        parser = IntentParser()
        return parser._fallback_parse(text)

    @pytest.mark.unit
    def test_charge_full(self):
        """'充满' → charge_to=100。"""
        intent = self._fallback_parse("今晚充满")
        assert intent.charge_to == 100.0

    @pytest.mark.unit
    def test_charge_to_percent(self):
        """'充到80%' → charge_to=80。"""
        intent = self._fallback_parse("充到80%就行")
        assert intent.charge_to == 80.0

    @pytest.mark.unit
    def test_budget_cheap(self):
        """'便宜点' → budget + low green_pref_weight。"""
        intent = self._fallback_parse("便宜点的")
        assert intent.budget is not None
        assert intent.green_pref_weight < 0.5

    @pytest.mark.unit
    def test_budget_max_cny(self):
        """'<=50元' → budget_max_cny=50。"""
        intent = self._fallback_parse("不超过50元")
        assert intent.budget_max_cny == 50.0

    @pytest.mark.unit
    def test_green_preference(self):
        """'绿电多点' → green_pref_weight > 0.5。"""
        intent = self._fallback_parse("绿电多点，低碳优先")
        assert intent.green_pref is not None
        assert intent.green_pref_weight > 0.5

    @pytest.mark.unit
    def test_fast_charger(self):
        """'快充' → charger_type=fast。"""
        intent = self._fallback_parse("找个快充站")
        assert intent.charger_type == "fast"
        assert intent.speed_pref == "快充"

    @pytest.mark.unit
    def test_ultra_fast_charger(self):
        """'超充' → charger_type=ultra_fast。"""
        intent = self._fallback_parse("最好超充")
        assert intent.charger_type == "ultra_fast"

    @pytest.mark.unit
    def test_time_context_evening(self):
        """'今晚' → preferred_hour=22。"""
        intent = self._fallback_parse("今晚充电")
        assert intent.preferred_hour == 22
        assert intent.time_context == "今晚"

    @pytest.mark.unit
    def test_time_context_dawn(self):
        """'凌晨' → preferred_hour=2。"""
        intent = self._fallback_parse("凌晨充")
        assert intent.preferred_hour == 2

    @pytest.mark.unit
    def test_time_context_after_work(self):
        """'下班后' → preferred_hour=18。"""
        intent = self._fallback_parse("下班后去充")
        assert intent.preferred_hour == 18

    @pytest.mark.unit
    def test_exclude_home_charger(self):
        """'家桩坏了' → exclude=['home_charger']。"""
        intent = self._fallback_parse("家桩坏了")
        assert "home_charger" in intent.exclude

    @pytest.mark.unit
    def test_deadline_hour(self):
        """'6点出发' → deadline_hour=6。"""
        intent = self._fallback_parse("明早6点出发")
        assert intent.deadline_hour == 6

    @pytest.mark.unit
    def test_to_optimizer_params(self):
        """to_optimizer_params 正确映射。"""
        intent = self._fallback_parse("今晚快充，便宜点")
        params = intent.to_optimizer_params()
        assert params.get("preferred_hour") == 22
        assert params.get("charger_type") == "fast"
        assert params["cost_weight"] > 0.5  # "便宜点" → cost_weight=0.7


# ===========================================================================
# Layer 2: Narrator Grounding Validator
# ===========================================================================

class TestGroundingValidator:
    """数值落地验证器测试。"""

    @pytest.mark.unit
    def test_extract_numbers_basic(self):
        """从文本中提取数字。"""
        nums = extract_numbers("费用¥9.75，碳排4.5kg，距离0.5km，85%绿电")
        assert 9.75 in nums
        assert 4.5 in nums
        assert 0.5 in nums
        assert 85.0 in nums

    @pytest.mark.unit
    def test_extract_numbers_from_nested_data(self):
        """从嵌套结构中提取数字。"""
        data = {
            "cost": 9.75,
            "items": [{"carbon": 4.5}, {"distance": 0.5}],
            "rate": 0.85,
        }
        nums = extract_numbers_from_data(data)
        assert 9.75 in nums
        assert 4.5 in nums
        assert 0.5 in nums
        assert 0.85 in nums

    @pytest.mark.unit
    def test_grounded_text_passes(self):
        """所有数字来自源数据 → 通过。"""
        data = {"cost_cny": 9.75, "carbon_kg": 4.5, "distance_km": 0.5}
        text = "费用9.75元，碳排4.5公斤，距离0.5公里"
        v = GroundingValidator()
        result = v.validate(text, data)
        assert result.is_grounded is True
        assert len(result.ungrounded) == 0

    @pytest.mark.unit
    def test_ungrounded_numbers_caught(self):
        """包含源数据中不存在的数字 → 拦截。"""
        data = {"cost_cny": 9.75, "carbon_kg": 4.5}
        text = "费用50元，碳排100公斤"
        v = GroundingValidator()
        result = v.validate(text, data)
        assert result.is_grounded is False
        assert 50.0 in result.ungrounded
        assert 100.0 in result.ungrounded

    @pytest.mark.unit
    def test_trivial_numbers_skipped(self):
        """0, 1, 2 等小数跳过验证。"""
        data = {"count": 5}
        text = "第1个方案，2个站点"
        v = GroundingValidator()
        result = v.validate(text, data)
        assert result.is_grounded is True

    @pytest.mark.unit
    def test_tolerance_matching(self):
        """容差范围内的数字视为匹配。"""
        data = {"cost": 9.753}
        text = "费用9.75元"
        v = GroundingValidator(tolerance=0.01)
        result = v.validate(text, data)
        assert result.is_grounded is True

    @pytest.mark.unit
    def test_narrator_template_fallback(self):
        """Narrator 模板回退产生正确文本。"""
        narrator = Narrator()
        rec_data = {
            "recommendations": [{
                "station_name": "测试站",
                "hour": 2,
                "cost_cny": 9.75,
                "carbon_kg": 4.5,
                "grade": "A",
                "period": "valley",
            }]
        }
        text = narrator._template_narrate(rec_data)
        assert "测试站" in text
        assert "9.75" in text or "9.8" in text  # rounded


# ===========================================================================
# Layer 2: Proactive Engine
# ===========================================================================

class TestProactiveEngine:
    """主动洞察引擎测试。"""

    @pytest.mark.unit
    def test_anomaly_detector_high(self):
        """检测高碳强度异常。"""
        detector = AnomalyDetector(threshold_sigma=2.0)
        forecast = [350, 350, 600, 350, 350]  # 600 is anomaly
        anomalies = detector.detect(forecast, historical_mean=350, historical_std=100)
        assert len(anomalies) > 0
        high = [a for a in anomalies if a["direction"] == "high"]
        assert len(high) >= 1
        assert high[0]["ci_g_kwh"] == 600

    @pytest.mark.unit
    def test_anomaly_detector_low(self):
        """检测低碳强度异常 (机会)。"""
        detector = AnomalyDetector(threshold_sigma=2.0)
        forecast = [350, 350, 100, 350, 350]  # 100 is opportunity
        anomalies = detector.detect(forecast, historical_mean=350, historical_std=100)
        low = [a for a in anomalies if a["direction"] == "low"]
        assert len(low) >= 1

    @pytest.mark.unit
    def test_no_anomaly_normal(self):
        """正常预报无异常。"""
        detector = AnomalyDetector(threshold_sigma=2.0)
        forecast = [340, 360, 350, 355, 345]  # All within 1σ
        anomalies = detector.detect(forecast, historical_mean=350, historical_std=100)
        assert len(anomalies) == 0

    @pytest.mark.unit
    def test_proactive_generates_suggestions(self):
        """异常触发建议生成。"""
        engine = ProactiveEngine()
        forecast = [350, 350, 600, 120, 350]
        suggestions = engine.check_anomalies(forecast)
        assert len(suggestions) > 0
        for s in suggestions:
            assert isinstance(s, ProactiveSuggestion)
            assert s.severity in ("info", "warning", "opportunity")
            assert s.message  # Non-empty

    @pytest.mark.unit
    def test_user_pattern_peak_hour(self):
        """用户峰时充电习惯 + 高 CI → 建议。"""
        engine = ProactiveEngine()
        profile = UserProfile(
            user_id="test",
            typical_charge_hours=[18, 19, 20],
        )
        suggestions = engine.check_user_patterns(profile, current_ci=500)
        assert len(suggestions) > 0

    @pytest.mark.unit
    def test_user_pattern_no_suggestion(self):
        """用户习惯正常 + CI 正常 → 无建议。"""
        engine = ProactiveEngine()
        profile = UserProfile(
            user_id="test",
            typical_charge_hours=[2, 3],  # Valley hours
        )
        suggestions = engine.check_user_patterns(profile, current_ci=200)
        assert len(suggestions) == 0


# ===========================================================================
# Layer 2: Conversation Memory
# ===========================================================================

class TestConversationMemory:
    """多轮对话记忆测试。"""

    @pytest.mark.unit
    def test_add_and_retrieve_turns(self):
        """添加和检索对话轮次。"""
        mem = ConversationMemory()
        mem.add_turn("user", "你好")
        mem.add_turn("assistant", "你好！有什么可以帮你的？")
        assert mem.turn_count == 2
        ctx = mem.get_context()
        assert len(ctx["history"]) == 2

    @pytest.mark.unit
    def test_max_turns_trimming(self):
        """超出 max_turns 自动裁剪。"""
        mem = ConversationMemory(max_turns=3)
        for i in range(5):
            mem.add_turn("user", f"message {i}")
        assert mem.turn_count == 3
        ctx = mem.get_context()
        assert ctx["history"][0]["content"] == "message 2"

    @pytest.mark.unit
    def test_preference_station_extraction(self):
        """从文本中提取常用充电站。"""
        mem = ConversationMemory()
        mem.add_turn("user", "我通常在南京路充电站充电")
        prefs = mem.preferences
        assert "南京路充电站" in prefs.preferred_stations

    @pytest.mark.unit
    def test_preference_time_extraction(self):
        """从文本中提取常用充电时间。"""
        mem = ConversationMemory()
        mem.add_turn("user", "一般晚上8点去充")
        assert 8 in mem.preferences.preferred_hours

    @pytest.mark.unit
    def test_preference_cost_sensitivity(self):
        """费用敏感度提取。"""
        mem = ConversationMemory()
        mem.add_turn("user", "便宜点的好")
        assert mem.preferences.cost_sensitivity == "high"

    @pytest.mark.unit
    def test_preference_green(self):
        """绿色偏好提取。"""
        mem = ConversationMemory()
        mem.add_turn("user", "低碳环保优先")
        assert mem.preferences.green_preference == "high"

    @pytest.mark.unit
    def test_preference_charger_type(self):
        """充电器类型偏好提取。"""
        mem = ConversationMemory()
        mem.add_turn("user", "我要快充")
        assert mem.preferences.charger_type == "fast"

    @pytest.mark.unit
    def test_context_dict_format(self):
        """偏好上下文格式正确。"""
        mem = ConversationMemory()
        mem.add_turn("user", "通常在南京路充电站晚上8点充")
        mem.add_turn("user", "便宜点")
        ctx = mem.preferences.to_context_dict()
        assert "常用充电站" in ctx
        assert "常用充电时间" in ctx
        assert "费用敏感度" in ctx

    @pytest.mark.unit
    def test_clear_keeps_preferences(self):
        """clear() 清空对话但保留偏好。"""
        mem = ConversationMemory()
        mem.add_turn("user", "我通常在南京路充电")
        mem.clear()
        assert mem.turn_count == 0
        assert len(mem.preferences.preferred_stations) > 0

    @pytest.mark.unit
    def test_reset_clears_all(self):
        """reset() 清空所有内容。"""
        mem = ConversationMemory()
        mem.add_turn("user", "我在南京路充电")
        mem.reset()
        assert mem.turn_count == 0
        assert len(mem.preferences.preferred_stations) == 0


# ===========================================================================
# Layer 3: AR Payload
# ===========================================================================

class TestARPayload:
    """AR 导航 payload 测试。"""

    @pytest.fixture
    def sample_rec(self):
        return {
            "station_id": "SH-HP-001",
            "station_name": "黄浦南京路充电站",
            "latitude": 31.235,
            "longitude": 121.473,
            "distance_km": 0.5,
            "charger_type": "fast",
            "rated_power_kw": 60.0,
            "cost_cny": 9.75,
            "carbon_kg": 4.5,
            "grade": "A",
            "period": "valley",
            "green_ratio": 0.85,
        }

    @pytest.mark.unit
    def test_build_basic_payload(self, sample_rec):
        """基础 payload 构建正确。"""
        payload = build_ar_payload(sample_rec, user_location=(31.23, 121.47))
        assert isinstance(payload, ARPayload)
        assert payload.target_station is not None
        assert payload.target_station.name == "黄浦南京路充电站"
        assert payload.target_station.is_recommended is True

    @pytest.mark.unit
    def test_route_has_two_points(self, sample_rec):
        """路线包含起点和终点。"""
        payload = build_ar_payload(sample_rec, user_location=(31.23, 121.47))
        assert len(payload.route.points) == 2
        assert payload.route.points[0]["lat"] == 31.23

    @pytest.mark.unit
    def test_hud_text_populated(self, sample_rec):
        """HUD 文本正确填充。"""
        payload = build_ar_payload(sample_rec, user_location=(31.23, 121.47))
        assert "黄浦南京路充电站" in payload.hud.primary
        assert "谷电" in payload.hud.detail

    @pytest.mark.unit
    def test_alternatives(self, sample_rec):
        """替代站点正确添加。"""
        alts = [
            {"station_id": "SH-PD-001", "station_name": "浦东站",
             "latitude": 31.22, "longitude": 121.54, "distance_km": 3.0,
             "charger_type": "fast", "rated_power_kw": 120,
             "cost_cny": 15.0, "carbon_kg": 8.0, "grade": "B"},
        ]
        payload = build_ar_payload(sample_rec, (31.23, 121.47), alternatives=alts)
        assert len(payload.alternatives) == 1
        assert payload.alternatives[0].is_recommended is False

    @pytest.mark.unit
    def test_savings_calculated(self, sample_rec):
        """节约量计算正确。"""
        alts = [
            {"station_id": "X", "station_name": "贵站",
             "latitude": 31.0, "longitude": 121.0, "distance_km": 5.0,
             "charger_type": "fast", "rated_power_kw": 60,
             "cost_cny": 30.0, "carbon_kg": 15.0, "grade": "C"},
        ]
        payload = build_ar_payload(sample_rec, (31.23, 121.47), alternatives=alts)
        assert payload.save_cny > 0
        assert payload.save_co2_kg > 0

    @pytest.mark.unit
    def test_to_dict_serializable(self, sample_rec):
        """to_dict 输出可 JSON 序列化。"""
        payload = build_ar_payload(sample_rec, (31.23, 121.47))
        d = payload.to_dict()
        # Should be JSON-serializable
        json_str = json.dumps(d, ensure_ascii=False)
        assert len(json_str) > 0
        # Round-trip
        parsed = json.loads(json_str)
        assert parsed["target_station"]["name"] == "黄浦南京路充电站"


# ===========================================================================
# Layer 3: TTS / ASR Availability
# ===========================================================================

class TestModalAvailability:
    """多模态组件可用性检测。"""

    @pytest.mark.unit
    def test_tts_available(self):
        """TTS (edge-tts) 已安装。"""
        tts = TTS()
        if not tts.available:
            pytest.skip("edge-tts not installed in this environment")
        assert tts.available is True

    @pytest.mark.unit
    def test_tts_synthesize_returns_bytes(self):
        """TTS 合成返回非空字节。"""
        tts = TTS()
        if tts.available:
            audio = tts.synthesize("测试语音")
            assert isinstance(audio, bytes)
            assert len(audio) > 0

    @pytest.mark.unit
    def test_asr_stub_mode(self):
        """ASR 在无 faster-whisper 时返回空字符串。"""
        asr = ASR()
        if not asr.available:
            result = asr.transcribe(audio_bytes=b"fake audio")
            assert result == ""


# ===========================================================================
# Cross-Layer Integration
# ===========================================================================

class TestCrossLayerIntegration:
    """跨层端到端集成测试。"""

    @pytest.mark.integration
    def test_text_to_recommendation_to_ar(self):
        """文本 → 意图 → 推荐 → AR payload 完整链路。"""
        # Step 1: Parse intent
        parser = IntentParser()
        intent = parser._fallback_parse("今晚快充，便宜点")
        assert intent.preferred_hour == 22
        assert intent.charger_type == "fast"

        # Step 2: Build optimizer params and rank
        params = intent.to_optimizer_params()
        params["latitude"] = 31.2304
        params["longitude"] = 121.4737
        params["kwh"] = 30

        reg = ToolRegistry()
        result = reg.dispatch("rank_stations", params)
        assert len(result["recommendations"]) > 0

        # Step 3: Build AR payload from top recommendation
        top_rec = result["recommendations"][0]
        payload = build_ar_payload(
            top_rec,
            user_location=(31.2304, 121.4737),
            alternatives=result["recommendations"][1:4],
        )
        assert payload.target_station is not None
        assert payload.hud.primary  # Non-empty

        # Step 4: Verify AR payload is JSON serializable
        d = payload.to_dict()
        json_str = json.dumps(d, ensure_ascii=False)
        assert len(json_str) > 100

    @pytest.mark.integration
    def test_recommendation_with_memory_context(self):
        """对话记忆影响推荐上下文。"""
        mem = ConversationMemory()
        mem.add_turn("user", "我在南京路充电站充电")
        mem.add_turn("user", "一般晚上8点")
        mem.add_turn("user", "便宜的最好")

        # Extract preferences
        ctx = mem.get_context()
        prefs = ctx["preferences"]
        assert "常用充电站" in prefs
        assert "费用敏感度" in prefs

        # Use preferences to inform recommendation
        params = {
            "latitude": 31.2304,
            "longitude": 121.4737,
            "kwh": 30,
            "cost_weight": 0.3,  # Cost-heavy (from preference)
            "preferred_hour": 20,  # From preference
        }
        reg = ToolRegistry()
        result = reg.dispatch("rank_stations", params)
        assert len(result["recommendations"]) > 0

    @pytest.mark.integration
    def test_proactive_to_recommendation(self):
        """主动异常检测 → 推荐链路。"""
        # Step 1: Detect anomaly
        engine = ProactiveEngine()
        forecast = [350, 350, 600, 120, 350, 350, 350, 350]
        suggestions = engine.check_anomalies(forecast)

        # Find the low-CI opportunity
        low_suggestions = [s for s in suggestions if s.severity == "opportunity"]
        if low_suggestions:
            # Step 2: Recommend charging at the low-CI hour
            anomaly_data = low_suggestions[0].data
            hour = anomaly_data.get("hour_offset", 2)

            reg = ToolRegistry()
            ci_result = reg.dispatch("get_ci_forecast", {"hour": hour % 24})
            assert ci_result["ci_g_kwh"] > 0

    @pytest.mark.integration
    def test_grounding_blocks_hallucinated_numbers(self):
        """Grounding 验证器拦截幻觉数字。"""
        validator = GroundingValidator()

        # Simulate recommendation data
        data = {
            "cost_cny": 9.75,
            "carbon_kg": 4.5,
            "distance_km": 0.5,
            "green_ratio": 0.85,
        }

        # Good narrative (all numbers grounded)
        good = "费用9.75元，碳排4.5公斤"
        assert validator.validate(good, data).is_grounded

        # Bad narrative (hallucinated numbers)
        bad = "费用50元，碳排100公斤，距离10公里"
        result = validator.validate(bad, data)
        assert not result.is_grounded
        assert 50.0 in result.ungrounded
        assert 100.0 in result.ungrounded

    @pytest.mark.integration
    def test_full_pipeline_deterministic(self):
        """完整 pipeline 确定性: 相同输入 → 相同输出。"""
        reg = ToolRegistry()
        params = {
            "latitude": 31.2304,
            "longitude": 121.4737,
            "kwh": 30,
            "cost_weight": 0.5,
            "preferred_hour": 2,
        }

        r1 = reg.dispatch("rank_stations", params)
        r2 = reg.dispatch("rank_stations", params)

        assert len(r1["recommendations"]) == len(r2["recommendations"])
        for a, b in zip(r1["recommendations"], r2["recommendations"]):
            assert a["score"] == b["score"]
            assert a["cost_cny"] == b["cost_cny"]
            assert a["carbon_kg"] == b["carbon_kg"]
