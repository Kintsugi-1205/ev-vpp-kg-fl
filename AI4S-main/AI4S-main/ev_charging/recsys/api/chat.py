"""Nanobot-powered chat endpoint.

Uses nanobot's AgentLoop with our charging recommendation tools
to provide multi-turn conversational charging advice.

Usage:
    # Start server
    .sglang-env/bin/uvicorn recsys.api.chat:app --host 0.0.0.0 --port 8001

    # Test
    curl -X POST http://localhost:8001/chat \
      -H "Content-Type: application/json" \
      -d '{"message": "下班顺路充电，便宜点的", "session_id": "user_001"}'
"""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# App with Lifespan
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize nanobot on startup, cleanup on shutdown."""
    # Startup: initialize nanobot and store in app.state
    app.state.nanobot_instance = _init_nanobot()
    yield
    # Shutdown: cleanup nanobot (if needed)


app = FastAPI(
    title="VPP-EV Charging Chat (nanobot)",
    description="Multi-turn conversational charging recommendation",
    version="0.1.0",
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Nanobot integration
# ---------------------------------------------------------------------------

def _get_nanobot(request: Request):
    """Get nanobot instance from app.state."""
    return request.app.state.nanobot_instance


def _init_nanobot():
    """Initialize nanobot with our tools (called once at startup)."""
    try:
        from nanobot import Nanobot
        from nanobot.agent.loop import AgentLoop
        from nanobot.agent.tools.registry import ToolRegistry
        from nanobot.providers.openai_compat_provider import OpenAICompatProvider

        # Create provider pointing to our mlx_lm server
        from ev_charging.recsys.serving.llm_client import _load_llm_config
        config = _load_llm_config()
        api_base = config.get("sglang_base_url", "http://localhost:30000")
        model = config.get("model", "")

        provider = OpenAICompatProvider(
            api_base=api_base,
            api_key=config.get("api_key", "local"),
            default_model=model,
        )

        # Create tool registry with our tools
        tool_registry = ToolRegistry()
        _register_charging_tools(tool_registry)

        # Create agent loop
        workspace = Path(__file__).resolve().parent.parent / "workspace"
        workspace.mkdir(exist_ok=True)

        loop = AgentLoop(
            bus=None,  # Not needed for direct API usage
            provider=provider,
            workspace=workspace,
            model=model,
            max_iterations=5,
        )

        nanobot_instance = Nanobot(loop=loop)
        logger.info("Nanobot initialized with charging tools")
        return nanobot_instance

    except Exception as e:
        logger.error("Failed to initialize nanobot: %s", e)
        return None


def _register_charging_tools(registry: ToolRegistry):
    """Register our charging recommendation tools with nanobot."""
    from nanobot.agent.tools.base import Tool
    from ev_charging.recsys.tools.registry import ToolRegistry as OurRegistry

    our_registry = OurRegistry()

    class _ChargingTool(Tool):
        def __init__(self, tool_name: str, tool_description: str, tool_parameters: dict):
            self._name = tool_name
            self._description = tool_description
            self._parameters = tool_parameters

        @property
        def name(self) -> str:
            return self._name

        @property
        def description(self) -> str:
            return self._description

        @property
        def parameters(self) -> dict:
            return self._parameters

        async def execute(self, **kwargs):
            return our_registry.dispatch(self._name, kwargs)

    for tool_def in our_registry.get_tool_definitions():
        fn = tool_def["function"]
        name = fn["name"]
        description = fn["description"]

        try:
            registry.register(_ChargingTool(name, description, fn.get("parameters", {})))
        except Exception as e:
            logger.warning("Could not register tool '%s' with nanobot: %s", name, e)


def _current_policy_status() -> dict:
    workspace = Path(__file__).resolve().parent.parent / "workspace"
    bundled_policy = Path(__file__).resolve().parent.parent / "rl" / "policy.json"
    sync = getattr(_current_policy_status, "_sync", None)
    if sync is None:
        from ev_charging.recsys.rl.policy_sync import EdgeCloudPolicySync

        sync = EdgeCloudPolicySync(
            local_path=workspace / "policy.json",
            cloud_path=workspace / "cloud_policy.json",
            bundled_path=bundled_policy,
        )
        _current_policy_status._sync = sync
    status = sync.refresh()
    return {
        "source": status.source,
        "synced_at": status.synced_at,
        "local_path": status.local_path,
        "cloud_path": status.cloud_path,
    }


# ---------------------------------------------------------------------------
# Fallback: our own orchestrator
# ---------------------------------------------------------------------------


def _fallback_chat(
    message: str,
    session_id: str,
    location: Optional[tuple] = None,
    user_id: Optional[str] = None,
) -> dict:
    """Fallback chat using our own orchestrator when nanobot is unavailable."""
    from ev_charging.recsys.agents.orchestrator import Orchestrator
    from ev_charging.recsys.agents.memory import ConversationMemory

    # Per-session memory (in-memory for now)
    if not hasattr(_fallback_chat, "_sessions"):
        _fallback_chat._sessions = {}

    if session_id not in _fallback_chat._sessions:
        _fallback_chat._sessions[session_id] = {
            "orchestrator": Orchestrator(),
            "memory": ConversationMemory(),
        }

    session = _fallback_chat._sessions[session_id]
    orch = session["orchestrator"]
    memory = session["memory"]

    # Add user turn to memory
    memory.add_turn("user", message)

    # Get context from memory
    context = memory.get_context()

    # Run orchestrator — P3-2: propagate user_id for profile loading
    effective_user_id = user_id or session_id
    result = orch.chat(message, location=location, user_id=effective_user_id)

    # Add assistant turn to memory
    memory.add_turn("assistant", result.narrative)

    return {
        "response": result.narrative,
        "recommendations": result.recommendations,
        "intent": result.intent.to_dict() if result.intent else None,
        "context": context,
        "latency_ms": result.latency_ms,
        "grounded": result.grounded,
        "policy_status": dict(result.policy_status),
    }


# ---------------------------------------------------------------------------
# Request / Response Models
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, description="User message")
    session_id: str = Field("default", description="Session identifier")
    user_id: Optional[str] = Field(None, description="User identifier for profile loading (P3-2)")
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)


class ChatResponse(BaseModel):
    response: str
    recommendations: list = Field(default_factory=list)
    intent: Optional[dict] = None
    context: Optional[dict] = None
    latency_ms: float = 0
    grounded: bool = True
    engine: str = "fallback"  # "nanobot" or "fallback"
    tools_used: list[str] = Field(default_factory=list)  # nanobot 分支调用的工具名
    policy_status: dict = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, request: Request):
    """Multi-turn charging recommendation chat."""
    location = None
    if req.latitude is not None and req.longitude is not None:
        location = (req.latitude, req.longitude)

    # Try nanobot first, fall back to our orchestrator
    nb = _get_nanobot(request)
    if nb is not None:
        try:
            result = nb.run(req.message, session_key=req.session_id)
            return ChatResponse(
                response=result.content,
                tools_used=getattr(result, "tools_used", []),
                engine="nanobot",
                policy_status=_current_policy_status(),
            )
        except Exception as e:
            logger.warning("Nanobot failed, using fallback: %s", e)

    # Fallback
    result = _fallback_chat(req.message, req.session_id, location, user_id=req.user_id)
    return ChatResponse(**result, engine="fallback")


@app.get("/sessions/{session_id}")
async def get_session(session_id: str):
    """Get session context and preferences."""
    if hasattr(_fallback_chat, "_sessions") and session_id in _fallback_chat._sessions:
        session = _fallback_chat._sessions[session_id]
        return session["memory"].get_context()
    raise HTTPException(status_code=404, detail="Session not found")


@app.delete("/sessions/{session_id}")
async def reset_session(session_id: str):
    """Reset a session."""
    if hasattr(_fallback_chat, "_sessions") and session_id in _fallback_chat._sessions:
        session = _fallback_chat._sessions[session_id]
        session["memory"].reset()
        return {"status": "reset"}
    raise HTTPException(status_code=404, detail="Session not found")
