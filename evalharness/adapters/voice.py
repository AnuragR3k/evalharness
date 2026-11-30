"""Voice seam: replay a transcript fixture from ``case.meta`` (no telephony in v1).

This is the seam the JD calls for. ``run`` has the same signature as every
other ``AgentAdapter``, so the harness needs no changes when a real streaming
agent replaces this replay: keep ``AgentResponse.text`` as the final,
TTS-ready utterance; accumulate incremental STT partials and recognized tool
calls in ``AgentResponse.meta`` (e.g. ``meta["partials"]`` and
``meta["tool_calls"]``); and map audio-level events (barge-in, DTMF, latency of
first token) into extra meta fields. A streaming implementation would drive the
same ``run`` coroutine from an STT async iterator and emit TTS chunks as they
are produced, rather than adding a second, incompatible interface.
"""

from __future__ import annotations

from typing import Any

from ..contracts import AgentResponse, TestCase

DEFAULT_TRANSCRIPT_KEY = "transcript"
DEFAULT_TOOL_CALLS_KEY = "tool_calls"


class VoiceSeamAgent:
    """Replay a transcript fixture stored on the test case.

    Config keys:
        transcript_key: ``case.meta`` key holding the fixture (default
            ``transcript``). Accepted values: a string, a dict with a ``text``
            key, or a list of turn dicts with ``text``/``content`` and an
            optional ``speaker``/``role``.
        tool_calls_key: ``case.meta`` key holding a list of tool names
            (default ``tool_calls``).
        name: optional adapter name (defaults to ``voice``).
    """

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        config = config or {}
        self.transcript_key: str = str(config.get("transcript_key", DEFAULT_TRANSCRIPT_KEY))
        self.tool_calls_key: str = str(config.get("tool_calls_key", DEFAULT_TOOL_CALLS_KEY))
        self.name: str = str(config.get("name", "voice"))
        self.kind: str = "voice"

    async def run(self, case: TestCase, *, timeout_ms: int) -> AgentResponse:
        """Turn the case's transcript fixture into an ``AgentResponse``."""
        if self.transcript_key not in case.meta:
            raise ValueError(
                f"Case {case.case_key!r} has no {self.transcript_key!r} in meta "
                "(voice adapter replays transcript fixtures)"
            )

        text = self._extract_text(case.meta[self.transcript_key])
        tool_calls = self._extract_tool_calls(case.meta.get(self.tool_calls_key, []))
        return AgentResponse(
            text=text,
            tool_calls=tool_calls,
            meta={
                "source": "case.meta",
                "transcript_key": self.transcript_key,
                "timeout_ms": timeout_ms,
            },
        )

    @staticmethod
    def _extract_text(fixture: Any) -> str:
        if isinstance(fixture, str):
            return fixture
        if isinstance(fixture, dict):
            value = fixture.get("text", fixture.get("content"))
            if isinstance(value, str):
                return value
        if isinstance(fixture, list):
            turns: list[str] = []
            for turn in fixture:
                if isinstance(turn, str):
                    turns.append(turn)
                    continue
                if not isinstance(turn, dict):
                    raise ValueError(f"Unsupported transcript turn: {turn!r}")  # noqa: TRY004
                value = turn.get("text", turn.get("content"))
                if not isinstance(value, str):
                    raise ValueError(f"Transcript turn has no string text: {turn!r}")  # noqa: TRY004
                speaker = turn.get("speaker", turn.get("role"))
                turns.append(f"{speaker}: {value}" if speaker else value)
            return "\n".join(turns)
        raise ValueError(f"Unsupported transcript fixture type: {type(fixture).__name__}")

    @staticmethod
    def _extract_tool_calls(fixture: Any) -> list[str]:
        if fixture is None:
            return []
        if not isinstance(fixture, list) or not all(isinstance(tool, str) for tool in fixture):
            raise ValueError("Voice tool_calls fixture must be a list of strings")
        return list(fixture)
