"""P4-3: 统一响应信封 + 错误码表测试。"""

from __future__ import annotations

import pytest

from ev_charging.recsys.api.envelope import ApiEnvelope, ErrorCode


class TestErrorCode:
    def test_unknown_user_value(self):
        assert ErrorCode.UNKNOWN_USER == 2001

    def test_feedback_failed_value(self):
        assert ErrorCode.FEEDBACK_FAILED == 2004


class TestApiEnvelopeFields:
    """信封包含五个字段。"""

    def test_ok_envelope_has_five_fields(self):
        env = ApiEnvelope.ok(data={"x": 1})
        d = env.to_dict()
        assert set(d.keys()) == {"success", "data", "error_code", "error_message", "request_id"}

    def test_error_envelope_has_five_fields(self):
        env = ApiEnvelope.error(ErrorCode.UNKNOWN_USER, "user not found")
        d = env.to_dict()
        assert set(d.keys()) == {"success", "data", "error_code", "error_message", "request_id"}


class TestApiEnvelopeOk:
    def test_success_true(self):
        assert ApiEnvelope.ok().success is True

    def test_data_populated(self):
        env = ApiEnvelope.ok(data={"key": "val"})
        assert env.to_dict()["data"] == {"key": "val"}

    def test_error_fields_none(self):
        env = ApiEnvelope.ok()
        d = env.to_dict()
        assert d["error_code"] is None
        assert d["error_message"] is None

    def test_request_id_nonempty(self):
        env = ApiEnvelope.ok()
        assert env.request_id and len(env.request_id) > 0


class TestApiEnvelopeError:
    def test_unknown_user_code(self):
        env = ApiEnvelope.error(ErrorCode.UNKNOWN_USER, "not found")
        assert env.to_dict()["error_code"] == 2001

    def test_feedback_failed_code(self):
        env = ApiEnvelope.error(ErrorCode.FEEDBACK_FAILED, "write error")
        assert env.to_dict()["error_code"] == 2004

    def test_success_false(self):
        env = ApiEnvelope.error(ErrorCode.UNKNOWN_USER, "x")
        assert env.success is False

    def test_error_message_populated(self):
        env = ApiEnvelope.error(ErrorCode.UNKNOWN_USER, "user 42 not found")
        assert env.to_dict()["error_message"] == "user 42 not found"


class TestRequestIdUniqueness:
    def test_two_envelopes_different_request_ids(self):
        e1 = ApiEnvelope.ok()
        e2 = ApiEnvelope.ok()
        assert e1.request_id != e2.request_id

    def test_explicit_request_id_preserved(self):
        env = ApiEnvelope.ok(request_id="fixed-id-123")
        assert env.request_id == "fixed-id-123"
