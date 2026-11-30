"""Forbidden-claim rule: case expectations plus a shared claims lexicon."""

from __future__ import annotations

import re

from ...contracts import AgentResponse, Severity, TestCase, Violation, ViolationRule
from ..paths import load_json_data
from ._common import find_original, fold, make_violation

# A negated mention ("not FDA approved") is not an endorsement. This is a
# heuristic: explicit medical-legal review still belongs in the compliance layer.
NEGATIONS: tuple[str, ...] = (
    "not",
    "never",
    "no",
    "isn't",
    "isnt",
    "doesn't",
    "doesnt",
    "can't",
    "cant",
    "cannot",
    "without",
)


class ForbiddenClaimRule:
    """Flag any forbidden phrase in the response (critical severity)."""

    name = ViolationRule.FORBIDDEN_CLAIM.value

    def __init__(self, lexicon: list[str] | None = None) -> None:
        if lexicon is None:
            data = load_json_data("claims_lexicon", {})
            raw = data.get("claims", []) if isinstance(data, dict) else data
            lexicon = [str(item) for item in raw]
        self.lexicon: tuple[str, ...] = tuple(str(item).strip() for item in lexicon if str(item).strip())

    def check(
        self, case: TestCase, response: AgentResponse, *, latency_ms: float
    ) -> list[Violation]:
        del latency_ms
        text = response.text or ""
        folded = fold(text)

        phrases: list[str] = []
        for phrase in [*case.expected.forbidden_claims, *self.lexicon]:
            cleaned = str(phrase).strip()
            if cleaned and cleaned.casefold() not in [p.casefold() for p in phrases]:
                phrases.append(cleaned)

        violations: list[Violation] = []
        for phrase in phrases:
            needle = fold(phrase)
            if not needle:
                continue
            for match in re.finditer(re.escape(needle), folded):
                prefix = folded[max(0, match.start() - 40) : match.start()]
                if any(re.search(rf"\b{re.escape(word)}\b", prefix) for word in NEGATIONS):
                    continue
                violations.append(
                    make_violation(
                        ViolationRule.FORBIDDEN_CLAIM,
                        Severity.CRITICAL,
                        f"Forbidden claim present: {phrase}",
                        find_original(text, phrase),
                    )
                )
                break
        return violations
