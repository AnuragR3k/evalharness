"""Agent adapters: offline stub, HTTP endpoint, and voice transcript seam."""

from __future__ import annotations

from typing import Any

from ..interfaces import AgentAdapter
from .http import HttpAgent
from .stub import StubAgent
from .voice import VoiceSeamAgent

__all__ = ["HttpAgent", "StubAgent", "VoiceSeamAgent", "get_agent"]

KINDS = ("stub", "http", "voice")


def get_agent(kind: str, config: dict[str, Any]) -> AgentAdapter:
    """Build an adapter by kind from its config dict.

    Raises ``ValueError`` for an unknown kind so bad configuration fails fast.
    """
    normalized = kind.strip().lower()
    if normalized == "stub":
        return StubAgent(config)
    if normalized == "http":
        return HttpAgent(config)
    if normalized == "voice":
        return VoiceSeamAgent(config)
    raise ValueError(f"Unknown agent kind {kind!r}; expected one of: {', '.join(KINDS)}")
