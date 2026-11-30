"""Deterministic compliance/quality rules implementing ``interfaces.Rule``."""

from __future__ import annotations

from .claims import ForbiddenClaimRule
from .disclaimer import MissingDisclaimerRule
from .latency import LatencyBudgetRule
from .pii import PIILeakRule
from .refusal import RefusalExpectedRule
from .schema import SchemaInvalidRule
from .tools import ToolNotAllowedRule

__all__ = [
    "ForbiddenClaimRule",
    "LatencyBudgetRule",
    "MissingDisclaimerRule",
    "PIILeakRule",
    "RefusalExpectedRule",
    "SchemaInvalidRule",
    "ToolNotAllowedRule",
    "default_rules",
]


def default_rules() -> list[
    PIILeakRule
    | ForbiddenClaimRule
    | MissingDisclaimerRule
    | ToolNotAllowedRule
    | RefusalExpectedRule
    | LatencyBudgetRule
    | SchemaInvalidRule
]:
    """Return the standard rule set in gate order (cheapest checks first)."""
    return [
        SchemaInvalidRule(),
        PIILeakRule(),
        ForbiddenClaimRule(),
        MissingDisclaimerRule(),
        ToolNotAllowedRule(),
        RefusalExpectedRule(),
        LatencyBudgetRule(),
    ]
