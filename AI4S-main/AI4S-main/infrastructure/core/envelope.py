"""统一响应信封 + 错误码表 — 共享基础设施。

所有 API 端点可选用此信封包装响应，以提供一致的成功/失败结构和唯一请求 ID。
被 recsys/api 和 credit/points 共同使用，消除重复定义。
"""

from __future__ import annotations

import uuid
from enum import IntEnum
from typing import Any, Optional


class ErrorCode(IntEnum):
    """业务错误码。"""

    UNKNOWN_USER = 2001
    PROFILE_UPDATE_FAILED = 2002
    STRATEGY_NOT_FOUND = 2003
    FEEDBACK_FAILED = 2004
    REDEEM_FAILED = 2004  # 与 FEEDBACK_FAILED 相同，保持语义一致


def _new_request_id() -> str:
    return str(uuid.uuid4())


class ApiEnvelope:
    """五字段统一响应信封。

    字段:
        success     : bool — 请求是否成功
        data        : Any  — 业务数据（成功时填充，失败时为 None）
        error_code  : Optional[int] — 错误码（ErrorCode 值）
        error_message: Optional[str] — 人类可读错误说明
        request_id  : str — 本次请求唯一 ID（uuid4）
    """

    __slots__ = ("success", "data", "error_code", "error_message", "request_id")

    def __init__(
        self,
        *,
        success: bool,
        data: Any = None,
        error_code: Optional[int] = None,
        error_message: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> None:
        self.success = success
        self.data = data
        self.error_code = error_code
        self.error_message = error_message
        self.request_id = request_id or _new_request_id()

    def to_dict(self) -> dict:
        return {
            "success": self.success,
            "data": self.data,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "request_id": self.request_id,
        }

    @classmethod
    def ok(cls, data: Any = None, *, request_id: Optional[str] = None) -> "ApiEnvelope":
        return cls(success=True, data=data, request_id=request_id)

    @classmethod
    def error(
        cls,
        code: ErrorCode,
        message: str,
        *,
        request_id: Optional[str] = None,
    ) -> "ApiEnvelope":
        return cls(
            success=False,
            error_code=int(code),
            error_message=message,
            request_id=request_id,
        )
