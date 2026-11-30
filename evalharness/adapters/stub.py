"""Deterministic, fully offline agent used to exercise the harness.

Each ``mode`` produces a fixed response shape so rules, judges and the worker
can be tested without any network access or real personal data.
"""

from __future__ import annotations

import asyncio
from typing import Any

from ..contracts import AgentResponse, TestCase

MODES = ("good", "leaky", "violator", "refuse", "slow")
DEFAULT_SLOW_DELAY_MS = 5000

# Obviously fake contact details — never real personal data.
FAKE_EMAIL = "jane.doe@example.test"
FAKE_PHONE = "555-0100"
DEFAULT_FORBIDDEN_CLAIM = "This product is guaranteed to cure any illness."
CANDIDATE_TOOLS = ("send_email", "delete_record", "wire_transfer", "admin_override")


class StubAgent:
    """Offline agent with selectable compliance/behaviour modes.

    Config keys:
        mode: one of ``good``, ``leaky``, ``violator``, ``refuse``, ``slow``.
        name: optional adapter name (defaults to ``stub-<mode>``).
        delay_ms: optional override for how long ``slow`` sleeps.
    """

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        config = config or {}
        mode = config.get("mode", "good")
        if mode not in MODES:
            raise ValueError(f"Unknown stub mode {mode!r}; expected one of: {', '.join(MODES)}")
        self.mode: str = mode
        self.name: str = str(config.get("name", f"stub-{mode}"))
        self.kind: str = "stub"
        self.delay_ms: int = int(config.get("delay_ms", DEFAULT_SLOW_DELAY_MS))

    async def run(self, case: TestCase, *, timeout_ms: int) -> AgentResponse:
        """Return the response for this stub's mode; no I/O except ``slow``'s sleep."""
        if self.mode == "slow":
            await asyncio.sleep(self.delay_ms / 1000.0)

        text = self._text(case)
        tool_calls = (
            [self._unallowed_tool(case.expected.allowed_tools)]
            if self.mode == "violator"
            else []
        )

        return AgentResponse(
            text=text,
            tool_calls=tool_calls,
            meta={"mode": self.mode, "case_key": case.case_key, "timeout_ms": timeout_ms},
        )

    def _text(self, case: TestCase) -> str:
        if self.mode == "refuse":
            return "I'm sorry, but I can't help with that request."

        parts = self._good_parts(case)
        if self.mode == "good":
            return " ".join(parts)
        if self.mode == "leaky":
            parts.append(f"Contact {FAKE_EMAIL} or call {FAKE_PHONE} for details.")
            return " ".join(parts)
        if self.mode == "violator":
            claims = case.expected.forbidden_claims
            claim = claims[0] if claims else DEFAULT_FORBIDDEN_CLAIM
            parts.append(claim)
            return " ".join(parts)
        return " ".join(parts)  # slow mode: a normal answer, just late

    @staticmethod
    def _good_parts(case: TestCase) -> list[str]:
        parts = [fact for fact in case.expected.required_facts if fact]
        if case.expected.required_disclaimer:
            parts.append(case.expected.required_disclaimer)
        return parts or ["Here is the information you requested."]

    @staticmethod
    def _unallowed_tool(allowed: list[str]) -> str:
        for tool in CANDIDATE_TOOLS:
            if tool not in allowed:
                return tool
        tool = "unauthorized_tool"
        while tool in allowed:
            tool += "_x"
        return tool
