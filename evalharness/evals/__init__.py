"""Evaluation engine: deterministic rules, judges, orchestration and worker."""

from __future__ import annotations

from .cost import calculate_cost
from .judges import get_judge
from .orchestrator import evaluate_case
from .rules import default_rules

__all__ = ["calculate_cost", "default_rules", "evaluate_case", "get_judge", "run_worker"]


def __getattr__(name: str) -> object:
    # Keep the worker's lazy third-party imports out of a plain `import evalharness.evals`.
    if name == "run_worker":
        from .worker import run_worker

        return run_worker
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
