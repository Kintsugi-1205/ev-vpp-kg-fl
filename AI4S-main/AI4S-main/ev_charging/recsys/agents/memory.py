"""Conversation context management for multi-turn dialogue.

Maintains per-session conversation history and extracts persistent
user preferences across turns.

Usage:
    from ev_charging.recsys.agents.memory import ConversationMemory

    mem = ConversationMemory()
    mem.add_turn("user", "我通常在南京路充电")
    mem.add_turn("assistant", "了解，你偏好南京路充电站")
    context = mem.get_context()  # Returns recent turns + extracted preferences
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class UserPreferences:
    """会话级"显式信号"载体（非权威画像）。

    P1-2 收敛后：权威画像是 recsys/profile.py 的 BaseProfile（数值化、可持久化）。
    本结构仅承载单次会话正则抽取的显式信号（字符串档位），经
    ``BaseProfile.from_user_preferences`` 投影进权威画像，不再独立维护画像状态。
    """

    preferred_stations: list[str] = field(default_factory=list)
    preferred_hours: list[int] = field(default_factory=list)
    cost_sensitivity: str = "medium"  # "low" / "medium" / "high"
    green_preference: str = "medium"  # "low" / "medium" / "high"
    charger_type: Optional[str] = None
    typical_soc_at_charge: Optional[float] = None
    home_location: Optional[dict] = None
    notes: list[str] = field(default_factory=list)

    def to_context_dict(self) -> dict:
        """Convert to context dict for LLM."""
        ctx: dict = {}
        if self.preferred_stations:
            ctx["常用充电站"] = self.preferred_stations
        if self.preferred_hours:
            ctx["常用充电时间"] = [f"{h}:00" for h in self.preferred_hours]
        if self.cost_sensitivity != "medium":
            ctx["费用敏感度"] = self.cost_sensitivity
        if self.green_preference != "medium":
            ctx["绿色偏好"] = self.green_preference
        if self.charger_type:
            ctx["充电类型偏好"] = self.charger_type
        if self.notes:
            ctx["备注"] = self.notes
        return ctx


@dataclass
class ConversationTurn:
    """Single turn in a conversation."""

    role: str  # "user" / "assistant" / "system"
    content: str
    metadata: dict = field(default_factory=dict)


class ConversationMemory:
    """Multi-turn conversation memory with preference extraction.

    Features:
    - Rolling window of recent turns (configurable)
    - Automatic preference extraction from user messages
    - Cross-session preference accumulation
    - Context summary for LLM prompts
    """

    def __init__(self, max_turns: int = 20):
        """Initialize memory.

        Args:
            max_turns: Maximum turns to keep in history
        """
        self._turns: list[ConversationTurn] = []
        self._max_turns = max_turns
        self._prefs = UserPreferences()

    @property
    def preferences(self) -> UserPreferences:
        return self._prefs

    @property
    def turn_count(self) -> int:
        return len(self._turns)

    def add_turn(self, role: str, content: str, metadata: Optional[dict] = None):
        """Add a conversation turn.

        Args:
            role: "user", "assistant", or "system"
            content: Message content
            metadata: Optional metadata (intent, tools used, etc.)
        """
        turn = ConversationTurn(role=role, content=content, metadata=metadata or {})
        self._turns.append(turn)

        # Trim to max turns
        if len(self._turns) > self._max_turns:
            self._turns = self._turns[-self._max_turns:]

        # Extract preferences from user messages
        if role == "user":
            self._extract_preferences(content)

    def _extract_preferences(self, text: str):
        """Extract user preferences from message text."""
        text_lower = text.lower()

        # Station preferences
        station_patterns = [
            r'(?:在|去|到)(\S{2,6}(?:充电站|充电桩|站))',
            r'(?:常用|通常|一般).{0,4}(?:在|去)(\S{2,6})',
        ]
        for pattern in station_patterns:
            matches = re.findall(pattern, text)
            for m in matches:
                if m not in self._prefs.preferred_stations:
                    self._prefs.preferred_stations.append(m)

        # Time preferences
        time_patterns = [
            r'(\d{1,2})\s*[点时:]\s*(?:充|去)',
            r'(?:通常|一般|习惯).{0,4}(\d{1,2})\s*[点时]',
        ]
        for pattern in time_patterns:
            matches = re.findall(pattern, text)
            for m in matches:
                hour = int(m) % 24
                if hour not in self._prefs.preferred_hours:
                    self._prefs.preferred_hours.append(hour)

        # Cost sensitivity
        if any(k in text for k in ["便宜", "省钱", "实惠", "划算", "别太贵"]):
            self._prefs.cost_sensitivity = "high"
        elif any(k in text for k in ["不在乎钱", "钱不是问题", "贵没关系"]):
            self._prefs.cost_sensitivity = "low"

        # Green preference
        if any(k in text for k in ["绿电", "低碳", "环保", "清洁", "绿色"]):
            self._prefs.green_preference = "high"

        # Charger type
        if "快充" in text:
            self._prefs.charger_type = "fast"
        elif "超充" in text:
            self._prefs.charger_type = "ultra_fast"
        elif "慢充" in text:
            self._prefs.charger_type = "slow"

    def get_context(self, max_recent: int = 5) -> dict:
        """Get conversation context for LLM.

        Args:
            max_recent: Maximum recent turns to include

        Returns:
            Dict with "history" and "preferences" keys
        """
        recent = self._turns[-max_recent:] if self._turns else []
        history = [{"role": t.role, "content": t.content} for t in recent]

        return {
            "history": history,
            "preferences": self._prefs.to_context_dict(),
            "turn_count": len(self._turns),
        }

    def get_messages_for_llm(self, max_recent: int = 5) -> list[dict]:
        """Get conversation history formatted for LLM messages.

        Returns:
            List of {"role": ..., "content": ...} dicts
        """
        recent = self._turns[-max_recent:] if self._turns else []
        return [{"role": t.role, "content": t.content} for t in recent]

    def clear(self):
        """Clear conversation history (keeps preferences)."""
        self._turns.clear()

    def reset(self):
        """Full reset (clears history and preferences)."""
        self._turns.clear()
        self._prefs = UserPreferences()
