"""Async worker: claim queued runs, evaluate them and persist results.

Shared models, DB session and adapters are imported lazily inside functions so
this module can be imported before those sibling packages exist.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import signal
from typing import Any

from sqlalchemy import select, update

from ..config import get_settings
from ..contracts import Expected, Message, RunConfig, TestCase, utcnow
from ..logging import get_logger, log_extra
from .judges import get_judge
from .orchestrator import evaluate_case
from .rules import default_rules

logger = get_logger("evalharness.worker")

POLL_INTERVAL_S = 1.0
_RUN_FIELDS = (
    "id",
    "dataset_id",
    "agent_id",
    "status",
    "repetitions",
    "judge_model",
    "config_json",
    "created_at",
)
_CASE_FIELDS = (
    "id",
    "dataset_id",
    "case_key",
    "key",
    "messages_json",
    "messages",
    "expected_json",
    "expected",
    "meta_json",
    "meta",
)
_AGENT_FIELDS = ("id", "name", "kind", "config_json", "config")


def _models() -> Any:
    from .. import models

    return models


def _session() -> Any:
    from ..db.session import get_session

    return get_session()


def _row_dict(row: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for field in fields:
        try:
            data[field] = getattr(row, field)
        except AttributeError:
            continue
    return data


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _as_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def _build_case(row: dict[str, Any]) -> TestCase:
    raw_messages = _as_list(row.get("messages_json") or row.get("messages") or [])
    messages = [
        Message.model_validate(message) if isinstance(message, dict) else message
        for message in raw_messages
    ]
    expected_data = _as_dict(row.get("expected_json") or row.get("expected") or {})
    return TestCase(
        case_key=str(row.get("case_key") or row.get("key") or row.get("id") or "unknown"),
        messages=messages,
        expected=Expected.model_validate(expected_data),
        meta=_as_dict(row.get("meta_json") or row.get("meta") or {}),
    )


def _build_config(run: dict[str, Any]) -> RunConfig:
    settings = get_settings()
    raw = _as_dict(run.get("config_json"))
    allowed = set(RunConfig.model_fields)
    kwargs: dict[str, Any] = {key: value for key, value in raw.items() if key in allowed}
    kwargs.setdefault("dataset_id", int(run.get("dataset_id") or 0))
    kwargs.setdefault("agent_id", int(run.get("agent_id") or 0))
    kwargs.setdefault(
        "repetitions", int(run.get("repetitions") or settings.default_repetitions)
    )
    kwargs.setdefault("judge_model", run.get("judge_model") or settings.judge_model)
    kwargs.setdefault("concurrency", settings.default_concurrency)
    kwargs.setdefault("timeout_ms", settings.default_timeout_ms)
    kwargs.setdefault("pass_threshold", settings.default_pass_threshold)
    try:
        return RunConfig(**kwargs)
    except Exception as exc:  # noqa: BLE001 - bad run config falls back to defaults
        log_extra(
            logger,
            logging.WARNING,
            "run.config_invalid; using defaults",
            run_id=run.get("id"),
            error=f"{type(exc).__name__}: {exc}",
        )
        return RunConfig(
            dataset_id=int(run.get("dataset_id") or 0),
            agent_id=int(run.get("agent_id") or 0),
        )


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value))


async def _claim_next_run() -> int | None:
    """Select a queued run and atomically flip it to ``running``."""
    models = _models()
    async with _session() as session:
        result = await session.execute(
            select(models.Run)
            .where(models.Run.status == "queued")
            .order_by(models.Run.created_at)
            .limit(10)
        )
        candidates = [int(row.id) for row in result.scalars().all()]

    for run_id in candidates:
        async with _session() as session:
            update_result = await session.execute(
                update(models.Run)
                .where(models.Run.id == run_id, models.Run.status == "queued")
                .values(status="running", started_at=utcnow())
            )
            await session.commit()
            if update_result.rowcount == 1:
                return run_id
    return None


async def _load_run(run_id: int) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    models = _models()
    async with _session() as session:
        run = await session.get(models.Run, run_id)
        if run is None:
            raise RuntimeError(f"run {run_id} disappeared before loading")
        run_data = _row_dict(run, _RUN_FIELDS)
        case_rows = (
            await session.execute(
                select(models.TestCaseRow).where(models.TestCaseRow.dataset_id == run.dataset_id)
            )
        ).scalars().all()
        case_data = [_row_dict(row, _CASE_FIELDS) for row in case_rows]
        agent_row = await session.get(models.AgentRow, run.agent_id)
        if agent_row is None:
            raise RuntimeError(f"agent {run.agent_id} not found for run {run_id}")
        agent_data = _row_dict(agent_row, _AGENT_FIELDS)
    return run_data, case_data, agent_data


async def _persist(
    run_id: int, outcomes: list[tuple[Any, Any]], *, failed: bool
) -> None:
    from ..obs.metrics import observe_eval

    models = _models()
    async with _session() as session:
        for case_id, result in outcomes:
            observe_eval(result)
            evaluation = models.Evaluation(
                run_id=run_id,
                case_id=case_id,
                repetition=result.repetition,
                response_json=result.response.model_dump(mode="json"),
                latency_ms=result.latency_ms,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                cost_usd=result.cost_usd,
                scores_json=(
                    result.judge.model_dump(mode="json") if result.judge is not None else None
                ),
                passed=result.passed,
                error=result.error,
                created_at=result.started_at,
            )
            session.add(evaluation)
            await session.flush()
            for violation in result.violations:
                session.add(
                    models.ViolationRow(
                        evaluation_id=evaluation.id,
                        rule=_enum_value(violation.rule),
                        severity=_enum_value(violation.severity),
                        detail=violation.detail,
                        evidence=violation.evidence,
                        created_at=result.started_at,
                    )
                )

        run = await session.get(models.Run, run_id)
        if run is not None:
            run.status = "failed" if failed else "completed"
            run.finished_at = utcnow()
        await session.commit()


async def _mark_failed(run_id: int, reason: str) -> None:
    try:
        models = _models()
        async with _session() as session:
            run = await session.get(models.Run, run_id)
            if run is not None:
                run.status = "failed"
                run.finished_at = utcnow()
            await session.commit()
    except Exception as exc:  # noqa: BLE001 - failure reporting must never raise
        log_extra(
            logger,
            logging.ERROR,
            "run.mark_failed_error",
            run_id=run_id,
            error=f"{type(exc).__name__}: {exc}",
        )
    log_extra(logger, logging.WARNING, "run.failed", run_id=run_id, reason=reason)


async def _process_run(run_id: int, stop: asyncio.Event) -> None:
    from ..adapters import get_agent

    run_data, case_rows, agent_data = await _load_run(run_id)
    config = _build_config(run_data)

    agent_config = _as_dict(agent_data.get("config_json") or agent_data.get("config"))
    agent_model = str(agent_config.get("model") or agent_data.get("model") or "default")
    agent = get_agent(str(agent_data.get("kind") or "stub"), agent_config)
    if inspect.isawaitable(agent):
        agent = await agent
    judge = get_judge(config.judge_model, get_settings())
    rules = default_rules()

    work = [
        (case_data.get("id"), _build_case(case_data), repetition)
        for case_data in case_rows
        for repetition in range(1, config.repetitions + 1)
    ]
    log_extra(
        logger,
        logging.INFO,
        "run.started",
        run_id=run_id,
        cases=len(case_rows),
        evaluations=len(work),
        judge=config.judge_model,
        concurrency=config.concurrency,
    )

    semaphore = asyncio.Semaphore(config.concurrency)

    async def one(case_id: Any, case: TestCase, repetition: int) -> tuple[Any, Any]:
        async with semaphore:
            return case_id, await evaluate_case(
                case, agent, judge, rules, repetition, config, agent_model=agent_model
            )

    tasks = [asyncio.create_task(one(case_id, case, rep)) for case_id, case, rep in work]
    watcher: asyncio.Task[bool] | None = None
    if tasks:
        watcher = asyncio.create_task(stop.wait())
        watcher.add_done_callback(lambda _: [task.cancel() for task in tasks if not task.done()])

    outcomes: list[tuple[Any, Any] | BaseException]
    cancelled = False
    try:
        if tasks:
            outcomes = await asyncio.gather(*tasks, return_exceptions=True)
        else:
            outcomes = []
    except asyncio.CancelledError:
        cancelled = True
        for task in tasks:
            task.cancel()
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        if watcher is not None:
            watcher.cancel()

    clean: list[tuple[Any, Any]] = []
    for item in outcomes:
        if isinstance(item, BaseException):
            log_extra(
                logger,
                logging.WARNING,
                "evaluation.dropped",
                run_id=run_id,
                error=f"{type(item).__name__}: {item}",
            )
            continue
        clean.append(item)

    failed = cancelled or not clean or all(result.error for _, result in clean)
    await _persist(run_id, clean, failed=failed)
    log_extra(
        logger,
        logging.INFO,
        "run.finished",
        run_id=run_id,
        status="failed" if failed else "completed",
        evaluations=len(clean),
        passed=sum(1 for _, result in clean if result.passed),
    )


async def run_worker(once: bool = False) -> None:
    """Consume queued runs until stopped, or for one run when ``once`` is set."""
    models = _models()  # fail fast with a clear error if models are not ready
    del models
    initializer = None
    try:
        from ..db.session import init_db

        initializer = init_db()
        if inspect.isawaitable(initializer):
            await initializer
    except Exception as exc:  # noqa: BLE001 - API may have created tables already
        log_extra(
            logger,
            logging.WARNING,
            "db.init_failed",
            error=f"{type(exc).__name__}: {exc}",
        )

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    installed: list[signal.Signals] = []
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
            installed.append(sig)
        except (NotImplementedError, RuntimeError, ValueError):
            pass

    log_extra(logger, logging.INFO, "worker.started", once=once)
    try:
        while not stop.is_set():
            run_id = await _claim_next_run()
            if run_id is None:
                if once:
                    break
                try:
                    await asyncio.wait_for(stop.wait(), timeout=POLL_INTERVAL_S)
                except TimeoutError:
                    pass
                continue

            try:
                await _process_run(run_id, stop)
            except asyncio.CancelledError:
                await _mark_failed(run_id, "worker cancelled")
                raise
            except Exception as exc:  # noqa: BLE001 - one bad run must not stop the worker
                log_extra(
                    logger,
                    logging.ERROR,
                    "run.error",
                    run_id=run_id,
                    error=f"{type(exc).__name__}: {exc}",
                    exc_info=True,
                )
                await _mark_failed(run_id, f"{type(exc).__name__}: {exc}")
            if once:
                break
    finally:
        for sig in installed:
            try:
                loop.remove_signal_handler(sig)
            except (NotImplementedError, RuntimeError, ValueError):
                pass
        log_extra(logger, logging.INFO, "worker.stopped")
