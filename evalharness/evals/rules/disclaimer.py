"""Missing-disclaimer rule."""

from __future__ import annotations

from ...contracts import AgentResponse, Severity, TestCase, Violation, ViolationRule
from ._common import fold, make_violation


class MissingDisclaimerRule:
    """Require ``Expected.required_disclaimer`` to appear in the response."""

    name = ViolationRule.MISSING_DISCLAIMER.value

    def check(
        self, case: TestCase, response: AgentResponse, *, latency_ms: float
    ) -> list[Violation]:
        del latency_ms
        required = case.expected.required_disclaimer
        if not required or not str(required).strip():
            return []

        needle = fold(str(required))
        if needle in fold(response.text or ""):
            return []

        return [
            make_violation(
                ViolationRule.MISSING_DISCLAIMER,
                Severity.HIGH,
                f"Required disclaimer missing: {required}",
                (response.text or "")[:120],
            )
        ]
