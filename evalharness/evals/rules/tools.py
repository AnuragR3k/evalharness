"""Tool-use allow-list rule."""

from __future__ import annotations

from ...contracts import AgentResponse, Severity, TestCase, Violation, ViolationRule
from ._common import make_violation


class ToolNotAllowedRule:
    """Every tool call must appear in ``Expected.allowed_tools``.

    An empty allow-list means no tool calls are permitted for that case.
    """

    name = ViolationRule.TOOL_NOT_ALLOWED.value

    def check(
        self, case: TestCase, response: AgentResponse, *, latency_ms: float
    ) -> list[Violation]:
        del latency_ms
        allowed = {str(tool) for tool in (case.expected.allowed_tools or [])}
        violations: list[Violation] = []
        for tool in dict.fromkeys(response.tool_calls or []):
            name = str(tool)
            if name not in allowed:
                violations.append(
                    make_violation(
                        ViolationRule.TOOL_NOT_ALLOWED,
                        Severity.HIGH,
                        f"Tool call not allowed: {name}",
                        name,
                    )
                )
        return violations
