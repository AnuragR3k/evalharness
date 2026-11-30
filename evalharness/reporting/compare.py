"""Compare two evaluation runs.

Deltas are ``right - left``: positive pass-rate delta and negative
latency/cost deltas mean the right run is better. A case is considered
passing in a run only when all of its repetitions passed.
"""

from __future__ import annotations

from typing import Any

from ..contracts import RunComparison
from .summary import build_summary, case_pass_map, load_evaluations

__all__ = ["compare_runs"]


async def compare_runs(left: int, right: int, session: Any) -> RunComparison:
    """Compare ``right`` against the baseline ``left`` run."""
    left_summary = await build_summary(left, session)
    right_summary = await build_summary(right, session)

    left_cases = case_pass_map(await load_evaluations(left, session))
    right_cases = case_pass_map(await load_evaluations(right, session))

    shared_cases = sorted(set(left_cases) & set(right_cases))
    regressions = [
        case_key
        for case_key in shared_cases
        if left_cases[case_key] and not right_cases[case_key]
    ]
    improvements = [
        case_key
        for case_key in shared_cases
        if not left_cases[case_key] and right_cases[case_key]
    ]

    return RunComparison(
        left_run_id=left,
        right_run_id=right,
        pass_rate_delta=right_summary.pass_rate - left_summary.pass_rate,
        latency_p95_delta_ms=(
            right_summary.p95_latency_ms - left_summary.p95_latency_ms
        ),
        cost_delta_usd=right_summary.total_cost_usd - left_summary.total_cost_usd,
        regressions=regressions,
        improvements=improvements,
    )
