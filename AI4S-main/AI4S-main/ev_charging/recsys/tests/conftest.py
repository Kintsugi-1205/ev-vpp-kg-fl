"""recsys 测试共享 fixture（P5-1 测试基础设施）。

提供:
- ``tmp_db_path``  : 每测隔离的临时 SQLite 文件路径（文件未创建，由被测代码建表）
- ``fake_llm_client`` : 不触网的确定性 LLMClient 替身，返回可配置 LLMResponse

标记定义见根 ``pytest.ini``（unit / integration 等）。

覆盖率约定：新模块用 ``--cov=recsys.<module> --cov-fail-under=80`` 在各自任务校验，
不放入全局 addopts（遗留 LLM 路径代码无法离线覆盖，全局门槛会误伤）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ev_charging.recsys.serving.llm_client import LLMResponse


class FakeLLMClient:
    """确定性 LLMClient 替身 —— 不发起任何网络请求。

    与 ``recsys.serving.llm_client.LLMClient.chat`` 接口兼容（返回 LLMResponse）。
    通过 ``set_response`` 设默认内容，或 ``queue_responses`` 排队多轮返回；
    ``calls`` 记录每次调用参数供断言。
    """

    def __init__(self, content: str = "（测试响应）", tool_calls: list | None = None) -> None:
        self._default_content = content
        self._default_tool_calls = tool_calls or []
        self._queue: list[LLMResponse] = []
        self.calls: list[dict] = []

    def set_response(self, content: str, tool_calls: list | None = None) -> None:
        self._default_content = content
        self._default_tool_calls = tool_calls or []

    def queue_responses(self, *responses: LLMResponse) -> None:
        self._queue.extend(responses)

    def chat(
        self,
        user_message: str = "",
        system_prompt: str = "",
        messages=None,
        tools=None,
        temperature=None,
        max_tokens=None,
        disable_thinking: bool = True,
    ) -> LLMResponse:
        self.calls.append(
            {
                "user_message": user_message,
                "system_prompt": system_prompt,
                "tools": tools,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )
        if self._queue:
            return self._queue.pop(0)
        return LLMResponse(
            content=self._default_content,
            tool_calls=list(self._default_tool_calls),
        )

    def chat_with_tools(self, *args, **kwargs) -> LLMResponse:
        return self.chat(*args, **kwargs)


@pytest.fixture
def fake_llm_client() -> FakeLLMClient:
    """返回不触网的确定性 LLMClient 替身。"""
    return FakeLLMClient()


@pytest.fixture
def tmp_db_path(tmp_path) -> Path:
    """每测隔离的临时 SQLite 文件路径（文件尚未创建）。"""
    return tmp_path / "recsys_test.db"
