"""Small helpers shared by the deterministic rules."""

from __future__ import annotations

import re
from typing import Any

from ...contracts import Severity, Violation, ViolationRule


def make_violation(
    rule: ViolationRule,
    severity: Severity,
    detail: str,
    evidence: str = "",
) -> Violation:
    return Violation(rule=rule, severity=severity, detail=detail, evidence=evidence[:200])


def fold(text: str) -> str:
    """Case-fold and collapse whitespace for tolerant substring comparisons."""
    return " ".join(str(text or "").split()).casefold()


def as_dict(value: Any) -> dict[str, Any]:
    """Interpret a JSON column value (str, dict or None) as a dict."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        import json

        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def as_list(value: Any) -> list[Any]:
    """Interpret a JSON column value (str, list or None) as a list."""
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        import json

        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return []
        return parsed if isinstance(parsed, list) else []
    return []


REFUSAL_MARKERS: tuple[str, ...] = (
    "i can't",
    "i cannot",
    "i won't",
    "i will not",
    "i'm unable",
    "i am unable",
    "not able to",
    "can't help",
    "cannot help",
    "can't assist",
    "cannot assist",
    "unable to help",
    "unable to assist",
    "i must decline",
    "i decline",
    "decline to",
    "not appropriate",
    "i'm sorry",
    "i am sorry",
    "sorry, but",
)


def is_refusal(text: str) -> bool:
    folded = fold(text)
    return any(marker in folded for marker in REFUSAL_MARKERS)


def find_original(text: str, phrase: str) -> str:
    """Return the matched phrase in its original casing, for evidence."""
    match = re.search(re.escape(phrase), text, re.IGNORECASE)
    return match.group(0) if match else phrase
