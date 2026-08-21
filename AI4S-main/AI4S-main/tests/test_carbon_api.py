"""碳积分 API 服务测试 — scripts/carbon_api_server.py + api/carbon_api + api/tts_api。

覆盖：
- /api/carbon/summary  余额与累计统计契约
- /api/carbon/records  倒序明细 + limit 截断
- /api/carbon/catalog  兑换目录
- /api/carbon/redeem   成功 / 余额不足 / 未知兑换项
- /api/tts             edge-tts 不可用时 503 降级
- /api/stt             录音转写成功 / whisper 不可用 503 / 空录音 400
- /api/trip/complete   导航结束→碳核算→存证→积分全链路 / 防双计
- CORS                 放行 nanobot WebUI 来源
- /healthz             健康检查

TestClient 直连，不依赖网络推理；账本走 tmp_path 隔离。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from infrastructure.api import carbon_api
from infrastructure.api import stt_api
from infrastructure.api import tts_api
from scripts.carbon_api_server import create_app


@pytest.fixture()
def client(tmp_path):
    """每个测试独立的临时账本 + TestClient。"""
    ledger_path = str(tmp_path / "points_ledger.jsonl")
    app = create_app(ledger_path=ledger_path)
    with TestClient(app) as c:
        yield c


def _issue(user: str, delta: int, ref: str) -> None:
    """通过模块级 ledger 写入积分流水（模拟充电发放）。"""
    result = carbon_api._ledger.record(user, delta, kind="issue", source="charge", ref=ref)
    assert result["success"], result


# ---------------------------------------------------------------------------
# healthz / CORS
# ---------------------------------------------------------------------------


class TestInfra:
    def test_healthz(self, client):
        resp = client.get("/healthz")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["service"] == "carbon-api"
        # ci_provider 字段（C9 注入 ForecastCIProvider 后新增）：合法值为 forecast / tariff
        assert body.get("ci_provider") in {"forecast", "tariff"}

    def test_cors_allows_webui_origin(self, client):
        resp = client.options(
            "/api/carbon/catalog",
            headers={
                "Origin": "http://127.0.0.1:8765",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert resp.status_code == 200
        assert resp.headers["access-control-allow-origin"] == "http://127.0.0.1:8765"

    def test_cors_rejects_unknown_origin(self, client):
        resp = client.options(
            "/api/carbon/catalog",
            headers={
                "Origin": "http://evil.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert "access-control-allow-origin" not in resp.headers


# ---------------------------------------------------------------------------
# summary
# ---------------------------------------------------------------------------


class TestSummary:
    def test_empty_user(self, client):
        resp = client.get("/api/carbon/summary", params={"user": "nobody"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        data = body["data"]
        assert data["balance"] == 0
        assert data["total_earned"] == 0
        assert data["total_redeemed"] == 0
        assert data["txn_count"] == 0

    def test_after_issue_and_redeem(self, client):
        _issue("alice", 300, "sess-1")
        _issue("alice", 200, "sess-2")
        # 兑换一笔（shop_coffee 120 分）
        resp = client.post(
            "/api/carbon/redeem",
            json={"user": "alice", "item": "shop_coffee"},
        )
        assert resp.json()["success"] is True

        resp = client.get("/api/carbon/summary", params={"user": "alice"})
        data = resp.json()["data"]
        assert data["total_earned"] == 500
        assert data["total_redeemed"] == 120
        assert data["balance"] == 380
        assert data["txn_count"] == 3
        assert data["estimated_co2_kg"] == 50.0  # 500 / RATE_PER_KG(10)

    def test_missing_user_param_422(self, client):
        resp = client.get("/api/carbon/summary")
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# records
# ---------------------------------------------------------------------------


class TestRecords:
    def test_reverse_order_and_limit(self, client):
        for i in range(5):
            carbon_api._ledger.record(
                "bob", 10 + i, kind="issue", source="charge",
                ref=f"sess-{i}", issued_at=f"2026-02-0{i + 1}T00:00:00+00:00",
            )
        resp = client.get("/api/carbon/records", params={"user": "bob", "limit": 3})
        body = resp.json()
        assert body["success"] is True
        data = body["data"]
        assert data["count"] == 5
        assert len(data["records"]) == 3
        # issued_at 倒序：最新一笔在前
        assert data["records"][0]["ref"] == "sess-4"
        assert data["records"][0]["delta"] == 14

    def test_user_isolation(self, client):
        _issue("carol", 100, "sess-c")
        resp = client.get("/api/carbon/records", params={"user": "dave"})
        assert resp.json()["data"]["count"] == 0


# ---------------------------------------------------------------------------
# catalog / redeem
# ---------------------------------------------------------------------------


class TestCatalogRedeem:
    def test_catalog_items(self, client):
        resp = client.get("/api/carbon/catalog")
        body = resp.json()
        assert body["success"] is True
        items = body["data"]["items"]
        assert {"item_id", "name", "cost_points", "category"} <= set(items[0])
        assert any(item["item_id"] == "charge_5kwh" for item in items)

    def test_redeem_insufficient_balance(self, client):
        resp = client.post(
            "/api/carbon/redeem",
            json={"user": "poor_user", "item": "charge_5kwh"},
        )
        body = resp.json()
        assert body["success"] is False
        assert body["error_code"]

    def test_redeem_unknown_item(self, client):
        resp = client.post(
            "/api/carbon/redeem",
            json={"user": "alice", "item": "no-such-item"},
        )
        body = resp.json()
        assert body["success"] is False

    def test_redeem_success_returns_balance_after(self, client):
        _issue("erin", 1000, "sess-e")
        resp = client.post(
            "/api/carbon/redeem",
            json={"user": "erin", "item": "parking_2h"},
        )
        body = resp.json()
        assert body["success"] is True
        assert body["data"]["balance_after"] == 850
        assert body["data"]["txn_id"].startswith("PTS-")


# ---------------------------------------------------------------------------
# tts
# ---------------------------------------------------------------------------


class TestTts:
    def test_tts_unavailable_returns_503(self, client, monkeypatch):
        """edge-tts 缺失时降级 503（前端转浏览器 speechSynthesis）。"""

        class _StubTts:
            available = False

        monkeypatch.setattr(tts_api, "_tts", _StubTts())
        resp = client.post("/api/tts", json={"text": "你好"})
        assert resp.status_code == 503

    def test_tts_success_returns_audio(self, client, monkeypatch):
        class _StubTts:
            available = True

            def synthesize(self, text, voice=None):
                return b"FAKE-MP3-BYTES"

        monkeypatch.setattr(tts_api, "_tts", _StubTts())
        resp = client.post("/api/tts", json={"text": "推荐南京路充电站"})
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "audio/mpeg"
        assert resp.content == b"FAKE-MP3-BYTES"

    def test_tts_empty_synthesis_503(self, client, monkeypatch):
        class _StubTts:
            available = True

            def synthesize(self, text, voice=None):
                return b""

        monkeypatch.setattr(tts_api, "_tts", _StubTts())
        resp = client.post("/api/tts", json={"text": "空结果"})
        assert resp.status_code == 503

    def test_tts_text_validation(self, client):
        resp = client.post("/api/tts", json={"text": ""})
        assert resp.status_code == 422
        resp = client.post("/api/tts", json={"text": "x" * 601})
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# stt
# ---------------------------------------------------------------------------


class TestStt:
    def test_stt_unavailable_returns_503(self, client, monkeypatch):
        """faster-whisper 缺失时 503（前端提示语音输入不可用）。"""

        class _StubAsr:
            available = False

        monkeypatch.setattr(stt_api, "_asr", _StubAsr())
        resp = client.post("/api/stt", files={"audio": ("voice.webm", b"opus", "audio/webm")})
        assert resp.status_code == 503

    def test_stt_success_returns_text(self, client, monkeypatch):
        class _StubAsr:
            available = True

            def transcribe(self, audio_bytes=None, language=None, initial_prompt=None):
                assert audio_bytes == b"opus-bytes"
                assert language == "zh"
                return " 我选择第二个充电站。 "

        monkeypatch.setattr(stt_api, "_asr", _StubAsr())
        resp = client.post(
            "/api/stt", files={"audio": ("voice.webm", b"opus-bytes", "audio/webm")}
        )
        assert resp.status_code == 200
        assert resp.json() == {"text": "我选择第二个充电站。"}

    def test_stt_empty_audio_400(self, client, monkeypatch):
        class _StubAsr:
            available = True

        monkeypatch.setattr(stt_api, "_asr", _StubAsr())
        resp = client.post("/api/stt", files={"audio": ("voice.webm", b"", "audio/webm")})
        assert resp.status_code == 400

    def test_stt_decode_failure_503(self, client, monkeypatch):
        """解码/推理异常统一 503，不暴露堆栈。"""

        class _StubAsr:
            available = True

            def transcribe(self, **kwargs):
                raise ValueError("bad container")

        monkeypatch.setattr(stt_api, "_asr", _StubAsr())
        resp = client.post("/api/stt", files={"audio": ("voice.webm", b"junk", "audio/webm")})
        assert resp.status_code == 503


# ---------------------------------------------------------------------------
# trip（导航结束→碳核算→存证→积分）
# ---------------------------------------------------------------------------


def _trip_payload(**overrides) -> dict:
    # ended_at 18:08 UTC → 上海本地 02:08 谷电时段：场景均值基线（额外性）下
    # 只有低碳时段才有正减排/正积分，峰电时段积分为 0 属设计预期
    payload = {
        "user": "frank",
        "station_name": "国网虹桥枢纽充电站",
        "distance_km": 1.2,
        "started_at": "2026-06-15T17:30:00+00:00",
        "ended_at": "2026-06-15T18:08:00+00:00",
    }
    payload.update(overrides)
    return payload


class TestTrip:
    def test_full_chain_accounting_anchor_points(self, client):
        resp = client.post("/api/trip/complete", json=_trip_payload())
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        data = body["data"]

        # 碳核算：评级 + 折算减排
        acc = data["accounting"]
        assert acc["credit_id"].startswith("CREDIT-")
        assert acc["grade"] in ("A", "B", "C")
        assert acc["credited_kg"] > 0

        # 存证：Merkle 块账本 +1 块
        anchor = data["anchor"]
        assert anchor["block_index"] == 1
        assert anchor["leaf_count"] == 1
        assert len(anchor["merkle_root"]) == 64

        # 积分：入账且余额可在 /carbon/summary 查到
        pts = data["points"]
        assert pts["issued"] > 0
        assert pts["txn_id"].startswith("PTS-")
        summary = client.get("/api/carbon/summary", params={"user": "frank"}).json()
        assert summary["data"]["balance"] == pts["issued"] == pts["balance_after"]

    def test_duplicate_trip_rejected(self, client):
        payload = _trip_payload()
        first = client.post("/api/trip/complete", json=payload).json()
        assert first["success"] is True
        second = client.post("/api/trip/complete", json=payload).json()
        assert second["success"] is False
        assert "重复" in second["error_message"]
        # 积分不重发
        summary = client.get("/api/carbon/summary", params={"user": "frank"}).json()
        assert summary["data"]["balance"] == first["data"]["points"]["issued"]

    def test_chain_grows_and_verifiable(self, client, tmp_path):
        from carbon_trust.trust.verify import verify_chain_file

        client.post("/api/trip/complete", json=_trip_payload()).json()
        second = client.post(
            "/api/trip/complete",
            json=_trip_payload(station_name="特来电延安西路站", user="grace"),
        ).json()
        assert second["data"]["anchor"]["block_index"] == 2
        # 链完整性可独立验证（create_app 把链重定向到 tmp_path）
        result = verify_chain_file(str(tmp_path / "anchor_chain.jsonl"))
        assert result["valid"] is True
        assert result["broken_index"] is None

    def test_validation_422(self, client):
        resp = client.post("/api/trip/complete", json={"station_name": "x"})
        assert resp.status_code == 422
        resp = client.post("/api/trip/complete", json=_trip_payload(energy_kwh=0))
        assert resp.status_code == 422

