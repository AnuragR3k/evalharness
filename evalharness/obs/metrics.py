"""Prometheus metrics for evaluation runs.

The module owns a private :class:`CollectorRegistry` so it can be imported
standalone (it does not touch the default Prometheus registry). FastAPI's
response class is imported lazily in :func:`metrics_response` to keep the
module usable without FastAPI installed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

from ..contracts import EvalResult

if TYPE_CHECKING:
    from fastapi.responses import PlainTextResponse

__all__ = [
    "eval_cost_usd",
    "eval_latency_ms",
    "evaluations_passed_total",
    "evaluations_total",
    "judge_errors_total",
    "metrics_response",
    "observe_eval",
    "refresh_from_db",
    "registry",
    "violations_total",
]

registry = CollectorRegistry()

evaluations_total = Counter(
    "evaluations_total",
    "Total number of evaluations observed.",
    registry=registry,
)

evaluations_passed_total = Counter(
    "evaluations_passed_total",
    "Total number of evaluations that passed.",
    registry=registry,
)

violations_total = Counter(
    "violations_total",
    "Total number of rule violations observed, by rule.",
    ["rule"],
    registry=registry,
)

eval_latency_ms = Histogram(
    "eval_latency_ms",
    "Evaluation latency in milliseconds.",
    buckets=(1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000, 30000),
    registry=registry,
)

eval_cost_usd = Histogram(
    "eval_cost_usd",
    "Estimated evaluation cost in US dollars.",
    buckets=(0, 0.0001, 0.0005, 0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1.0, 5.0),
    registry=registry,
)

judge_errors_total = Counter(
    "judge_errors_total",
    "Total number of evaluations that ended with an error.",
    registry=registry,
)


def observe_eval(result: EvalResult) -> None:
    """Record one evaluation result in all metrics.

    ``EvalResult.error`` is the only error field on the shared contract, so
    judge/agent failures both surface there; this mirrors the definition of
    ``RunSummary.judge_error_count``.
    """
    evaluations_total.inc()
    if result.passed:
        evaluations_passed_total.inc()

    for violation in result.violations:
        rule = getattr(violation.rule, "value", violation.rule)
        violations_total.labels(rule=str(rule)).inc()

    eval_latency_ms.observe(float(result.latency_ms))
    eval_cost_usd.observe(float(result.cost_usd))

    if result.error is not None:
        judge_errors_total.inc()


# Gauges refreshed from the shared database on each /metrics request. The API
# and worker are separate processes, so in-memory Counters alone would not
# reflect evaluations persisted by the worker (e.g. under Docker Compose).
db_evaluations = Gauge(
    "db_evaluations", "Evaluations persisted in the database.", registry=registry
)
db_evaluations_passed = Gauge(
    "db_evaluations_passed", "Persisted evaluations that passed.", registry=registry
)
db_violations = Gauge(
    "db_violations", "Rule violations persisted in the database.", registry=registry
)
db_judge_errors = Gauge(
    "db_judge_errors", "Persisted evaluations with an error.", registry=registry
)
db_cost_usd = Gauge(
    "db_cost_usd", "Total estimated agent cost in USD.", registry=registry
)
db_latency_p95_ms = Gauge(
    "db_latency_p95_ms", "p95 evaluation latency in milliseconds.", registry=registry
)


async def refresh_from_db(session: Any) -> None:
    """Re-read shared-store aggregates so /metrics is correct cross-process."""
    from sqlalchemy import func, select

    from ..models import Evaluation, ViolationRow
    from ..reporting.summary import percentile

    async def scalar(statement: Any) -> float:
        value = (await session.execute(statement)).scalar_one()
        return float(value or 0)

    db_evaluations.set(await scalar(select(func.count()).select_from(Evaluation)))
    db_evaluations_passed.set(
        await scalar(select(func.count()).select_from(Evaluation).where(Evaluation.passed.is_(True)))
    )
    db_violations.set(await scalar(select(func.count()).select_from(ViolationRow)))
    db_judge_errors.set(
        await scalar(select(func.count()).select_from(Evaluation).where(Evaluation.error.is_not(None)))
    )
    db_cost_usd.set(await scalar(select(func.coalesce(func.sum(Evaluation.cost_usd), 0.0))))
    latencies = (await session.execute(select(Evaluation.latency_ms))).scalars().all()
    db_latency_p95_ms.set(percentile([float(value or 0) for value in latencies], 0.95))


def metrics_response() -> PlainTextResponse:
    """Return the current metrics in Prometheus text exposition format."""
    from fastapi.responses import PlainTextResponse

    body = generate_latest(registry).decode("utf-8")
    return PlainTextResponse(content=body, media_type=CONTENT_TYPE_LATEST)
