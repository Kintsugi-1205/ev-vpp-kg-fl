"""统一响应信封 + 错误码表 — re-export from core.envelope。

所有 API 端点可选用此信封包装响应，以提供一致的成功/失败结构和唯一请求 ID。
实际定义在 core/envelope.py，此处仅 re-export 以保持向后兼容。
"""

from infrastructure.core.envelope import ApiEnvelope, ErrorCode, _new_request_id

__all__ = ["ApiEnvelope", "ErrorCode"]
