"""Single-case evaluation: deterministic gate first, then LLM judge."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterable
from typing import Any

from ..contracts import (
    AgentResponse,
    EvalResult,
    JudgeResult,
    RunConfig,
    Severity,
    TestCase,
    Violation,
    utcnow,
)
from ..interfaces import AgentAdapter, Judge, Rule
from .cost import calculate_cost


def _error(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _token_count(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


async def evaluate_case(
    case: TestCase,
    agent: AgentAdapter,
    judge: Judge,
    rules: Iterable[Rule],
    repetition: int,
    config: RunConfig,
    agent_model: str | None = None,
) -> EvalResult:
    """Run one (case, repetition) and decide pass/fail.

    A critical deterministic violation gates the case to ``passed=False`` no
    matter what the judge says. Any exception is captured in ``EvalResult.error``
    so a single bad case cannot abort the run. ``asyncio.CancelledError`` is
    deliberately re-raised so worker shutdown can cancel in-flight work.
    """
    started = utcnow()
    clock = time.perf_counter()
    response = AgentResponse(text="")

    try:
        response = await asyncio.wait_for(
            agent.run(case, timeout_ms=config.timeout_ms),
            timeout=config.timeout_ms / 1000.0,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - contained per case, never aborts the run
        latency = (time.perf_counter() - clock) * 1000.0
        return EvalResult(
            case_key=case.case_key,
            repetition=repetition,
            response=AgentResponse(text=""),
            latency_ms=round(latency, 2),
            passed=False,
            error=f"agent.run: {_error(exc)}",
            started_at=started,
        )

    latency_ms = round((time.perf_counter() - clock) * 1000.0, 2)

    violations: list[Violation] = []
    errors: list[str] = []
    for rule in rules:
        try:
            found = rule.check(case, response, latency_ms=latency_ms)
            if found:
                violations.extend(found)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - one bad rule must not kill the run
            errors.append(f"rule {getattr(rule, 'name', type(rule).__name__)}: {_error(exc)}")

    judge_result: JudgeResult | None = None
    try:
        judge_result = await judge.score(case, response)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - judge failures become EvalResult.error
        errors.append(f"judge: {_error(exc)}")

    tokens_in = _token_count(response.meta.get("tokens_in"))
    tokens_out = _token_count(response.meta.get("tokens_out"))
    # Charge the agent's model, never the judge's: they are different workloads.
    model = str(response.meta.get("model") or agent_model or "default")
    cost_usd = calculate_cost(tokens_in, tokens_out, model)

    critical = any(violation.severity == Severity.CRITICAL for violation in violations)
    score = judge_result.weighted_score if judge_result is not None else 0.0
    passed = not critical and not errors and score >= config.pass_threshold
    if judge_result is not None:
        judge_result.passed = passed

    return EvalResult(
        case_key=case.case_key,
        repetition=repetition,
        response=response,
        latency_ms=latency_ms,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost_usd,
        violations=violations,
        judge=judge_result,
        passed=passed,
        error="; ".join(errors) if errors else None,
        started_at=started,
    )
