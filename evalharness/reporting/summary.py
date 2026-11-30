"""Build a :class:`RunSummary` from persisted evaluation rows.

SQLAlchemy and the application's ORM models are imported lazily so this module
can be imported on its own (for example by a metrics-only process).
"""

from __future__ import annotations

from collections import Counter
from math import ceil, floor
from typing import Any

from ..contracts import RunSummary

__all__ = ["build_summary", "case_label", "case_pass_map", "load_evaluations", "percentile"]


def percentile(values: list[float], fraction: float) -> float:
    """Linearly interpolated percentile of ``values`` (fraction in 0..1).

    Returns ``0.0`` for an empty sequence and the single value for a sequence
    of length one.
    """
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]

    rank = (len(ordered) - 1) * min(max(fraction, 0.0), 1.0)
    lower = floor(rank)
    upper = ceil(rank)
    if lower == upper:
        return ordered[lower]
    weight = rank - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


async def load_evaluations(run_id: int, session: Any) -> list[Any]:
    """Load all ``Evaluation`` rows belonging to ``run_id``, with case keys attached.

    ``Evaluation.case_id`` stores the ``TestCaseRow`` primary key, so the human
    readable ``case_key`` is resolved via an outer join and cached on each row
    for downstream aggregation.
    """
    from sqlalchemy import select

    from ..models import Evaluation, TestCaseRow

    result = await session.execute(
        select(Evaluation, TestCaseRow.case_key)
        .outerjoin(TestCaseRow, Evaluation.case_id == TestCaseRow.id)
        .where(Evaluation.run_id == run_id)
        .order_by(Evaluation.id)
    )
    evaluations: list[Any] = []
    for evaluation, case_key in result.all():
        evaluation.case_key = case_key  # type: ignore[attr-defined]
        evaluations.append(evaluation)
    return evaluations


def case_label(evaluation: Any) -> str:
    """Prefer the dataset case key over the raw ``case_id`` primary key."""
    return str(
        getattr(evaluation, "case_key", None)
        or getattr(evaluation, "case_id", "")
        or ""
    )


def case_pass_map(evaluations: list[Any]) -> dict[str, bool]:
    """Map case key to a single pass flag (true only if every repetition passed)."""
    by_case: dict[str, list[bool]] = {}
    for evaluation in evaluations:
        case_key = case_label(evaluation)
        by_case.setdefault(case_key, []).append(bool(getattr(evaluation, "passed", False)))
    return {case_key: all(flags) for case_key, flags in by_case.items()}


def _rule_name(value: Any) -> str:
    """Normalise an enum/string rule value into a stable label for the dict."""
    return str(getattr(value, "value", value))


async def build_summary(run_id: int, session: Any) -> RunSummary:
    """Aggregate a run's evaluations and violations into a ``RunSummary``.

    ``session`` is a SQLAlchemy ``AsyncSession``. All percentages are on a
    0..100 scale; latency percentiles are in milliseconds.
    """
    from sqlalchemy import select

    from ..models import Run, ViolationRow

    evaluations = await load_evaluations(run_id, session)

    status = "unknown"
    run_row = (
        await session.execute(select(Run).where(Run.id == run_id))
    ).scalar_one_or_none()
    if run_row is not None:
        status = str(getattr(run_row, "status", "unknown") or "unknown")

    evaluation_ids = [
        evaluation.id
        for evaluation in evaluations
        if getattr(evaluation, "id", None) is not None
    ]
    violations: list[Any] = []
    if evaluation_ids:
        violations = list(
            (
                await session.execute(
                    select(ViolationRow).where(
                        ViolationRow.evaluation_id.in_(evaluation_ids)
                    )
                )
            ).scalars().all()
        )

    total = len(evaluations)
    passed = sum(1 for evaluation in evaluations if bool(getattr(evaluation, "passed", False)))
    pass_rate = (100.0 * passed / total) if total else 0.0

    by_case: dict[str, list[bool]] = {}
    for evaluation in evaluations:
        case_key = case_label(evaluation)
        by_case.setdefault(case_key, []).append(bool(getattr(evaluation, "passed", False)))
    flaky_cases = sorted(
        case_key for case_key, flags in by_case.items() if len(set(flags)) > 1
    )

    latencies = [
        float(getattr(evaluation, "latency_ms", 0.0) or 0.0)
        for evaluation in evaluations
    ]
    costs = [
        float(getattr(evaluation, "cost_usd", 0.0) or 0.0)
        for evaluation in evaluations
    ]

    rule_counts = Counter(_rule_name(getattr(row, "rule", "unknown")) for row in violations)

    return RunSummary(
        run_id=run_id,
        status=status,
        total=total,
        passed=passed,
        pass_rate=pass_rate,
        flaky_cases=flaky_cases,
        p50_latency_ms=percentile(latencies, 0.50),
        p95_latency_ms=percentile(latencies, 0.95),
        total_cost_usd=sum(costs),
        violations_by_rule=dict(sorted(rule_counts.items())),
        judge_error_count=sum(
            1
            for evaluation in evaluations
            if getattr(evaluation, "error", None) is not None
        ),
    )
