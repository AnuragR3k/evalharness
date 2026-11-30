"""Extension points. All implementations must satisfy these protocols."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from .contracts import AgentResponse, JudgeResult, TestCase, Violation


@runtime_checkable
class AgentAdapter(Protocol):
    """Something under test: transcript replay, HTTP endpoint, or future voice agent."""

    name: str
    kind: str  # stub | http | voice

    async def run(self, case: TestCase, *, timeout_ms: int) -> AgentResponse: ...


@runtime_checkable
class Judge(Protocol):
    """Scores (case, response) against a rubric. `model_name` is recorded on results."""

    model_name: str

    async def score(self, case: TestCase, response: AgentResponse) -> JudgeResult: ...


@runtime_checkable
class Rule(Protocol):
    """Deterministic compliance/quality check. `name` appears in violation reports."""

    name: str

    def check(
        self, case: TestCase, response: AgentResponse, *, latency_ms: float
    ) -> list[Violation]: ...
