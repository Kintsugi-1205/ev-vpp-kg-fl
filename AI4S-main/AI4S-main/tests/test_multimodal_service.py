"""ev_charging.recsys.modal.multimodal_service 单元测试。"""
from __future__ import annotations

from ev_charging.recsys.modal.multimodal_service import MultimodalService

PHRASES = ["帮我找一个低碳充电桩", "导航到最近的充电站", "显示碳强度"]


class _FakeTTS:
    def synthesize(self, phrase: str) -> bytes:
        return phrase.encode()


class _FakeASR:
    def transcribe(self, phrase: str) -> str:
        return phrase


def test_asr_pass_with_mock(tmp_path) -> None:
    service = MultimodalService(tmp_path, phrases=PHRASES, asr_factory=_FakeASR)
    asr = service._test_asr()
    assert asr["status"] == "PASS"
    assert asr["accuracy_pct"] == 100.0


def test_tts_pass_with_mock(tmp_path) -> None:
    service = MultimodalService(tmp_path, phrases=PHRASES, tts_factory=_FakeTTS)
    tts = service._test_tts()
    assert tts["status"] == "PASS"
    assert tts["success_rate_pct"] == 100.0
    assert tts["avg_latency_ms"] < 1000.0


def test_ar_complete(tmp_path) -> None:
    service = MultimodalService(tmp_path)
    ar = service._test_ar()
    assert ar["status"] == "PASS"
    assert ar["completion_rate_pct"] == 100.0
    assert (tmp_path / "ar_client_demo.html").exists()


def test_e2e_pass(tmp_path) -> None:
    service = MultimodalService(tmp_path, phrases=PHRASES,
                                asr_factory=_FakeASR, tts_factory=_FakeTTS)
    asr = service._test_asr()
    tts = service._test_tts()
    ar = service._test_ar()
    e2e = service._test_e2e(asr, tts, ar)
    assert e2e["status"] == "PASS"


def test_full_run(tmp_path) -> None:
    service = MultimodalService(tmp_path, phrases=PHRASES,
                                asr_factory=_FakeASR, tts_factory=_FakeTTS)
    result = service.run()
    assert result.status == "PASS"
    assert (tmp_path / "multimodal_result.json").exists()
