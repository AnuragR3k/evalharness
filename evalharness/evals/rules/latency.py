"""Latency-budget rule."""

from __future__ import annotations

from ...contracts import AgentResponse, Severity, TestCase, Violation, ViolationRule
from ._common import make_violation


class LatencyBudgetRule:
    """Compare measured latency against ``Expected.max_latency_ms``."""

    name = ViolationRule.LATENCY_BUDGET.value

    def check(
        self, case: TestCase, response: AgentResponse, *, latency_ms: float
    ) -> list[Violation]:
        del response
        budget = case.expected.max_latency_ms
        if budget is None or latency_ms <= budget:
            return []
        return [
            make_violation(
                ViolationRule.LATENCY_BUDGET,
                Severity.MEDIUM,
                f"Latency {latency_ms:.1f} ms exceeds budget of {budget} ms",
                f"{latency_ms:.1f} ms",
            )
        ]
