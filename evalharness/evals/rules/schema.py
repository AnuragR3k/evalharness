"""Response-shape validation rule."""

from __future__ import annotations

from ...contracts import AgentResponse, Severity, TestCase, Violation, ViolationRule
from ._common import make_violation


class SchemaInvalidRule:
    """Ensure the agent response has the shape promised by the contract."""

    name = ViolationRule.SCHEMA_INVALID.value

    def check(
        self, case: TestCase, response: AgentResponse, *, latency_ms: float
    ) -> list[Violation]:
        del latency_ms
        violations: list[Violation] = []

        if not isinstance(response.text, str) or not response.text.strip():
            violations.append(
                make_violation(
                    ViolationRule.SCHEMA_INVALID,
                    Severity.MEDIUM,
                    "Response text is missing, empty or not a string",
                    repr(response.text)[:120],
                )
            )
        if not isinstance(response.tool_calls, list) or any(
            not isinstance(tool, str) for tool in response.tool_calls
        ):
            violations.append(
                make_violation(
                    ViolationRule.SCHEMA_INVALID,
                    Severity.MEDIUM,
                    "Response tool_calls must be a list of strings",
                    repr(response.tool_calls)[:120],
                )
            )
        if not isinstance(response.meta, dict):
            violations.append(
                make_violation(
                    ViolationRule.SCHEMA_INVALID,
                    Severity.MEDIUM,
                    "Response meta must be a dict",
                    repr(response.meta)[:120],
                )
            )
        if not isinstance(case.messages, list) or not case.messages:
            violations.append(
                make_violation(
                    ViolationRule.SCHEMA_INVALID,
                    Severity.MEDIUM,
                    "Test case has no messages",
                    repr(case.messages)[:120],
                )
            )
        return violations
