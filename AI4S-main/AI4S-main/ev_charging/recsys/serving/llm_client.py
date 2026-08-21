"""OpenAI-compatible LLM client for sglang backend.

Provides a thin wrapper around sglang's OpenAI-compatible /v1 API,
with retry logic, timeout handling, and structured output parsing.

Usage:
    from ev_charging.recsys.serving.llm_client import LLMClient

    client = LLMClient(base_url="http://localhost:30000")
    response = client.chat("你好，帮我找个充电站")
    print(response.content)

    # With tool calling
    tools = [{"type": "function", "function": {...}}]
    response = client.chat("我要充电", tools=tools)
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

import requests

logger = logging.getLogger(__name__)

# Module-level config path
_CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
_DEFAULT_CONFIG = _CONFIG_DIR / "recsys.yaml"


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ChatMessage:
    """Single message in a conversation."""

    role: str  # "system" | "user" | "assistant" | "tool"
    content: str
    tool_calls: Optional[list[dict]] = None
    tool_call_id: Optional[str] = None

    def to_dict(self) -> dict:
        """Convert to API-compatible dict."""
        d: dict[str, Any] = {"role": self.role, "content": self.content}
        if self.tool_calls:
            d["tool_calls"] = self.tool_calls
        if self.tool_call_id:
            d["tool_call_id"] = self.tool_call_id
        return d


@dataclass(frozen=True)
class ToolCall:
    """Parsed tool call from LLM response."""

    id: str
    name: str
    arguments: dict

    @classmethod
    def from_api(cls, raw: dict) -> ToolCall:
        """Parse from API response dict."""
        fn = raw.get("function", {})
        args_str = fn.get("arguments", "{}")
        try:
            args = json.loads(args_str) if isinstance(args_str, str) else args_str
        except json.JSONDecodeError:
            args = {}
        return cls(id=raw.get("id", ""), name=fn.get("name", ""), arguments=args)


@dataclass(frozen=True)
class LLMResponse:
    """Complete LLM response."""

    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: str = ""
    usage: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)

    @property
    def has_tool_calls(self) -> bool:
        return len(self.tool_calls) > 0


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


def _load_llm_config(config_path: Optional[Path] = None) -> dict:
    """Load LLM configuration from YAML."""
    import yaml

    path = config_path or _DEFAULT_CONFIG
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return data.get("llm", {})


class LLMClient:
    """OpenAI-compatible LLM client targeting sglang backend.

    Features:
    - Chat completion with system/user/assistant messages
    - Tool calling (function calling)
    - Automatic retry with exponential backoff
    - Timeout handling
    - Health check endpoint
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        max_retries: int = 3,
        timeout: float = 30.0,
        temperature: float = 0.1,
        max_tokens: int = 1024,
        config_path: Optional[Path] = None,
    ):
        """Initialize LLM client.

        Args:
            base_url: sglang server base URL (default from config)
            model: Model identifier (default from config)
            max_retries: Max retry attempts on failure
            timeout: Request timeout in seconds
            temperature: Sampling temperature
            max_tokens: Max output tokens
            config_path: Path to recsys.yaml
        """
        config = _load_llm_config(config_path)

        # 优先级：显式参数 > SGLANG_BASE_URL 环境变量 > recsys.yaml > 本地默认。
        # 环境变量用于 macOS 开发机指向远程 sglang 或本地 mock server。
        env_base_url = os.environ.get("SGLANG_BASE_URL", "").strip() or None
        self._base_url = (
            base_url or env_base_url or config.get("sglang_base_url", "http://localhost:30000")
        ).rstrip("/")
        self._model = model or config.get("model", "Qwen/Qwen2.5-7B-Instruct")
        self._max_retries = max_retries
        self._timeout = timeout
        self._temperature = temperature or config.get("temperature", 0.1)
        self._max_tokens = max_tokens or config.get("max_tokens", 1024)

        logger.info(
            "LLMClient: model=%s url=%s timeout=%.1fs",
            self._model, self._base_url, self._timeout,
        )

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def model(self) -> str:
        return self._model

    def health_check(self) -> bool:
        """Check if sglang server is reachable and healthy.

        Returns:
            True if server is healthy, False otherwise
        """
        try:
            url = f"{self._base_url}/health"
            resp = requests.get(url, timeout=5.0)
            return resp.status_code == 200
        except (requests.ConnectionError, requests.Timeout):
            logger.warning("sglang health check failed: %s", self._base_url)
            return False

    def chat(
        self,
        user_message: str,
        system_prompt: str = "",
        messages: Optional[list[ChatMessage]] = None,
        tools: Optional[list[dict]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        disable_thinking: bool = True,
    ) -> LLMResponse:
        """Send a chat completion request.

        Args:
            user_message: User's message text
            system_prompt: System prompt (prepended to messages)
            messages: Pre-built message list (overrides user_message)
            tools: Tool definitions for function calling
            temperature: Override default temperature
            max_tokens: Override default max_tokens
            disable_thinking: If True, disable Qwen3.5 reasoning/thinking mode via
                the sglang request-level `chat_template_kwargs.enable_thinking` flag.

        Returns:
            LLMResponse with content and optional tool calls
        """
        # Build messages
        if messages is None:
            messages = []
            if system_prompt:
                messages.append(ChatMessage(role="system", content=system_prompt))
            messages.append(ChatMessage(role="user", content=user_message))

        # Build request payload
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [m.to_dict() for m in messages],
            "temperature": temperature if temperature is not None else self._temperature,
            "max_tokens": max_tokens or self._max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        # Qwen3.5 thinking-mode toggle: sglang only honors this nested under
        # chat_template_kwargs (a top-level request field). The historically
        # used "/no_think" text prefix does NOT reliably suppress thinking —
        # verified empirically against sglang+Qwen3.5 (reasoning_content stays
        # populated and generation truncates at finish_reason="length").
        payload["chat_template_kwargs"] = {"enable_thinking": not disable_thinking}

        # Send with retry
        url = f"{self._base_url}/v1/chat/completions"
        last_error: Optional[Exception] = None

        for attempt in range(self._max_retries):
            try:
                resp = requests.post(
                    url,
                    json=payload,
                    timeout=self._timeout,
                    headers={"Content-Type": "application/json"},
                )
                resp.raise_for_status()
                data = resp.json()
                return self._parse_response(data)

            except (requests.ConnectionError, requests.Timeout) as e:
                last_error = e
                wait = 2 ** attempt
                logger.warning(
                    "LLM request failed (attempt %d/%d): %s. Retrying in %ds...",
                    attempt + 1, self._max_retries, e, wait,
                )
                time.sleep(wait)

            except requests.HTTPError as e:
                last_error = e
                logger.error("LLM HTTP error: %s — %s", e, getattr(resp, 'text', 'no response')[:200])
                break  # Don't retry HTTP errors

        raise RuntimeError(
            f"LLM request failed after {self._max_retries} attempts: {last_error}"
        )

    def _parse_response(self, data: dict) -> LLMResponse:
        """Parse API response into LLMResponse."""
        choices = data.get("choices", [])
        if not choices:
            return LLMResponse(content="", raw=data)

        message = choices[0].get("message", {})
        content = message.get("content", "") or ""

        # Qwen3 thinking mode: content may be empty, reasoning in separate field
        if not content.strip():
            reasoning = message.get("reasoning", "") or ""
            if reasoning.strip():
                # Thinking model: content is the actual answer after thinking
                # If content is empty, the model put everything in reasoning
                content = reasoning.strip()

        # Strip leading/trailing whitespace from content
        content = content.strip()

        # Parse tool calls
        tool_calls: list[ToolCall] = []
        # `.get(k, [])` 返回 None 当服务端显式给 "tool_calls": null —— 用 `or []` 兜底
        raw_tool_calls = message.get("tool_calls") or []
        for tc in raw_tool_calls:
            tool_calls.append(ToolCall.from_api(tc))

        usage = data.get("usage", {})

        return LLMResponse(
            content=content,
            tool_calls=tool_calls,
            model=data.get("model", self._model),
            usage=usage,
            raw=data,
        )

    def chat_with_tools(
        self,
        user_message: str,
        tools: list[dict],
        system_prompt: str = "",
        max_rounds: int = 5,
        tool_executor: Optional[Any] = None,
    ) -> LLMResponse:
        """Multi-round chat with tool calling.

        Automatically executes tool calls and feeds results back to the LLM
        until it produces a final text response (no more tool calls).

        Args:
            user_message: Initial user message
            tools: Tool definitions
            system_prompt: System prompt
            max_rounds: Maximum conversation rounds
            tool_executor: Callable(tool_name, arguments) -> result_str

        Returns:
            Final LLMResponse (with no tool calls)
        """
        messages: list[ChatMessage] = []
        if system_prompt:
            messages.append(ChatMessage(role="system", content=system_prompt))
        messages.append(ChatMessage(role="user", content=user_message))

        response: Optional[LLMResponse] = None
        for round_num in range(max_rounds):
            response = self.chat(messages=messages, tools=tools)

            # If no tool calls, we're done
            if not response.has_tool_calls:
                return response

            # Add assistant's response with tool calls to history
            assistant_msg = ChatMessage(
                role="assistant",
                content=response.content,
                tool_calls=[
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                        },
                    }
                    for tc in response.tool_calls
                ],
            )
            messages.append(assistant_msg)

            # Execute each tool call and add results
            for tc in response.tool_calls:
                if tool_executor:
                    try:
                        result = tool_executor(tc.name, tc.arguments)
                        result_str = json.dumps(result, ensure_ascii=False) if not isinstance(result, str) else result
                    except Exception as e:
                        result_str = json.dumps({"error": str(e)})
                else:
                    result_str = json.dumps({"error": "No tool executor provided"})

                messages.append(ChatMessage(
                    role="tool",
                    content=result_str,
                    tool_call_id=tc.id,
                ))

        # Max rounds reached — return last response (or empty if max_rounds=0)
        if response is None:
            logger.warning("chat_with_tools called with max_rounds=0, returning empty response")
            return LLMResponse(content="", raw={})
        logger.warning("chat_with_tools reached max_rounds=%d", max_rounds)
        return response
