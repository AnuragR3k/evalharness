"""FastAPI application for the evaluation harness.

Reporting / observability modules are owned by another agent and may not exist
yet.  They are imported lazily inside the handlers and a clear 503 JSON body is
returned when they are missing, so this module can always be imported.
"""

from __future__ import annotations

import hmac
import importlib
import inspect
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .. import __version__
from ..config import get_settings
from ..contracts import TestCase
from ..db.session import close_engine, ensure_db, get_session
from ..models import AgentRow, AuditLog, Dataset, Evaluation, Run, TestCaseRow, ViolationRow
from ..schemas import AgentCreate, DatasetCreate, RunCreate

router = APIRouter()
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


# --------------------------------------------------------------------------- #
# cross-cutting helpers
# --------------------------------------------------------------------------- #
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    await ensure_db()
    yield
    await close_engine()


def require_auth(request: Request) -> None:
    """Require ``Authorization: Bearer <settings.api_token>`` on mutations."""
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    expected = get_settings().api_token
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        token.strip().encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _jsonable(value: Any) -> Any:
    """Normalize Pydantic models / containers into JSON-serializable values."""
    if isinstance(value, BaseModel):
        return _jsonable(value.model_dump(mode="json"))
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    return value


async def _audit(session: AsyncSession, action: str, payload: dict[str, Any]) -> None:
    session.add(AuditLog(actor="api", action=action, payload_json=payload))


def _lazy(module_name: str, attribute: str) -> tuple[Any | None, JSONResponse | None]:
    """Import an optional collaborator, returning a 503 response when absent."""
    try:
        module = importlib.import_module(module_name)
        return getattr(module, attribute), None
    except (ImportError, AttributeError):
        return None, JSONResponse(
            status_code=503,
            content={"detail": f"{module_name}.{attribute} is not available"},
        )


async def _invoke(func: Any, values: dict[str, Any]) -> Any:
    """Call a collaborator with whichever of ``values`` its signature accepts.

    This keeps the API compatible with reporting implementations that take a
    session first, last, or not at all, and that name run identifiers slightly
    differently.  Sync and async functions are both supported.
    """
    signature = inspect.signature(func)
    positional: list[Any] = []
    kwargs: dict[str, Any] = {}
    accepts_kwargs = False
    for name, parameter in signature.parameters.items():
        if parameter.kind is inspect.Parameter.VAR_KEYWORD:
            accepts_kwargs = True
        elif parameter.kind is inspect.Parameter.POSITIONAL_ONLY:
            positional.append(values.get(name))
        elif parameter.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        ) and name in values:
            kwargs[name] = values[name]
    if accepts_kwargs:
        for name, value in values.items():
            kwargs.setdefault(name, value)
    result = func(*positional, **kwargs)
    if inspect.isawaitable(result):
        result = await result
    return result


def _run_dict(run: Run) -> dict[str, Any]:
    return {
        "id": run.id,
        "dataset_id": run.dataset_id,
        "agent_id": run.agent_id,
        "status": run.status,
        "repetitions": run.repetitions,
        "judge_model": run.judge_model,
        "config": run.config_json,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
    }


def _eval_dict(
    evaluation: Evaluation,
    case_key: str | None,
    violations: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "id": evaluation.id,
        "run_id": evaluation.run_id,
        "case_id": evaluation.case_id,
        "case_key": case_key,
        "repetition": evaluation.repetition,
        "response": evaluation.response_json,
        "latency_ms": evaluation.latency_ms,
        "tokens_in": evaluation.tokens_in,
        "tokens_out": evaluation.tokens_out,
        "cost_usd": evaluation.cost_usd,
        "scores": evaluation.scores_json,
        "passed": evaluation.passed,
        "error": evaluation.error,
        "created_at": evaluation.created_at,
        "violations": violations,
    }


# --------------------------------------------------------------------------- #
# health
# --------------------------------------------------------------------------- #
@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "evalharness", "version": __version__}


# --------------------------------------------------------------------------- #
# datasets
# --------------------------------------------------------------------------- #
@router.post("/datasets")
async def create_dataset(request: Request, _auth: None = Depends(require_auth)) -> JSONResponse:
    """Create a dataset from a JSON body or a multipart JSONL upload."""
    content_type = request.headers.get("content-type", "").lower()
    try:
        if "multipart/form-data" in content_type:
            form = await request.form()
            upload = next((value for value in form.values() if hasattr(value, "read")), None)
            if upload is None:
                raise HTTPException(status_code=400, detail="multipart body needs a JSONL file")
            raw = await upload.read(MAX_UPLOAD_BYTES + 1)
            if len(raw) > MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail="dataset upload too large")
            text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
            cases: list[TestCase] = []
            for line_number, line in enumerate(text.splitlines(), start=1):
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                try:
                    cases.append(TestCase.model_validate_json(stripped))
                except Exception as exc:
                    raise HTTPException(
                        status_code=400,
                        detail=f"invalid JSONL on line {line_number}: {exc}",
                    ) from exc
            payload = DatasetCreate(
                name=str(form.get("name") or "dataset"),
                version=str(form.get("version") or "1"),
                cases=cases,
            )
        else:
            body = await request.json()
            if isinstance(body, list):
                body = {"name": "dataset", "cases": body}
            payload = DatasetCreate.model_validate(body)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"invalid dataset payload: {exc}") from exc

    async with get_session() as session:
        dataset = Dataset(name=payload.name, version=payload.version)
        session.add(dataset)
        await session.flush()
        dataset_id = dataset.id
        for case in payload.cases:
            session.add(
                TestCaseRow(
                    dataset_id=dataset_id,
                    case_key=case.case_key,
                    messages_json=[message.model_dump(mode="json") for message in case.messages],
                    expected_json=case.expected.model_dump(mode="json"),
                    meta_json=case.meta,
                )
            )
        await _audit(
            session,
            "dataset.create",
            {"dataset_id": dataset_id, "case_count": len(payload.cases)},
        )
        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise HTTPException(
                status_code=409, detail="duplicate case_key for this dataset"
            ) from exc

    return JSONResponse(
        content={
            "id": dataset_id,
            "name": payload.name,
            "version": payload.version,
            "case_count": len(payload.cases),
        }
    )


@router.get("/datasets")
async def list_datasets() -> list[dict[str, Any]]:
    async with get_session() as session:
        datasets = (await session.execute(select(Dataset).order_by(Dataset.id))).scalars().all()
        counts = dict(
            (
                await session.execute(
                    select(TestCaseRow.dataset_id, func.count()).group_by(TestCaseRow.dataset_id)
                )
            ).all()
        )
        return [
            {
                "id": ds.id,
                "name": ds.name,
                "version": ds.version,
                "created_at": ds.created_at,
                "case_count": counts.get(ds.id, 0),
            }
            for ds in datasets
        ]


# --------------------------------------------------------------------------- #
# agents
# --------------------------------------------------------------------------- #
@router.post("/agents")
async def create_agent(request: Request, _auth: None = Depends(require_auth)) -> JSONResponse:
    try:
        body = await request.json()
        payload = AgentCreate.model_validate(body)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"invalid agent payload: {exc}") from exc

    async with get_session() as session:
        agent = AgentRow(name=payload.name, kind=payload.kind, config_json=payload.config)
        session.add(agent)
        await session.flush()
        agent_id = agent.id
        await _audit(session, "agent.create", {"agent_id": agent_id, "kind": payload.kind})
        await session.commit()
    return JSONResponse(
        content={"id": agent_id, "name": payload.name, "kind": payload.kind}
    )


@router.get("/agents")
async def list_agents() -> list[dict[str, Any]]:
    async with get_session() as session:
        agents = (await session.execute(select(AgentRow).order_by(AgentRow.id))).scalars().all()
        return [
            {
                "id": agent.id,
                "name": agent.name,
                "kind": agent.kind,
                "config": agent.config_json,
                "created_at": agent.created_at,
            }
            for agent in agents
        ]


# --------------------------------------------------------------------------- #
# runs
# --------------------------------------------------------------------------- #
@router.post("/runs")
async def create_run(request: Request, _auth: None = Depends(require_auth)) -> JSONResponse:
    """Queue a run.  The worker picks it up asynchronously."""
    try:
        body = await request.json()
        payload = RunCreate.model_validate(body)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"invalid run payload: {exc}") from exc

    from ..evals.judges import resolve_judge

    try:
        resolve_judge(payload.judge_model, get_settings())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    config = payload.model_dump(mode="json")
    async with get_session() as session:
        run = Run(
            dataset_id=payload.dataset_id,
            agent_id=payload.agent_id,
            status="queued",
            repetitions=payload.repetitions,
            judge_model=payload.judge_model,
            config_json=config,
        )
        session.add(run)
        await session.flush()
        run_id = run.id
        await _audit(
            session,
            "run.create",
            {"run_id": run_id, "dataset_id": payload.dataset_id, "agent_id": payload.agent_id},
        )
        await session.commit()
    return JSONResponse(status_code=202, content={"run_id": run_id, "status": "queued"})


@router.get("/runs")
async def list_runs() -> list[dict[str, Any]]:
    async with get_session() as session:
        runs = (await session.execute(select(Run).order_by(Run.id))).scalars().all()
        return [_run_dict(run) for run in runs]


@router.get("/runs/compare")
async def compare(
    request: Request,
    left: int = Query(...),
    right: int = Query(...),
) -> Any:
    func, error = _lazy("evalharness.reporting.compare", "compare_runs")
    if error is not None:
        return error
    async with get_session() as session:
        for run_id in (left, right):
            if await session.get(Run, run_id) is None:
                raise HTTPException(status_code=404, detail=f"run {run_id} not found")
        values = {
            "left": left,
            "right": right,
            "left_id": left,
            "right_id": right,
            "left_run_id": left,
            "right_run_id": right,
            "request": request,
            "session": session,
            "db": session,
        }
        return _jsonable(await _invoke(func, values))


@router.get("/runs/{run_id}")
async def get_run(run_id: int) -> dict[str, Any]:
    async with get_session() as session:
        run = await session.get(Run, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="run not found")
        return _run_dict(run)


@router.get("/runs/{run_id}/results")
async def get_results(
    run_id: int,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    passed: bool | None = None,
    rule: str | None = None,
) -> dict[str, Any]:
    conditions: list[Any] = [Evaluation.run_id == run_id]
    if passed is not None:
        conditions.append(Evaluation.passed == passed)
    if rule is not None:
        conditions.append(
            Evaluation.id.in_(
                select(ViolationRow.evaluation_id).where(ViolationRow.rule == rule)
            )
        )

    async with get_session() as session:
        total = (
            await session.execute(
                select(func.count()).select_from(Evaluation).where(*conditions)
            )
        ).scalar_one()
        rows = (
            await session.execute(
                select(Evaluation, TestCaseRow.case_key)
                .join(TestCaseRow, Evaluation.case_id == TestCaseRow.id)
                .where(*conditions)
                .order_by(Evaluation.id)
                .limit(limit)
                .offset(offset)
            )
        ).all()
        evaluations = [row[0] for row in rows]
        case_keys = {row[0].id: row[1] for row in rows}
        violations: dict[int, list[dict[str, Any]]] = {}
        if evaluations:
            found = (
                await session.execute(
                    select(ViolationRow).where(
                        ViolationRow.evaluation_id.in_([item.id for item in evaluations])
                    )
                )
            ).scalars().all()
            for violation in found:
                violations.setdefault(violation.evaluation_id, []).append(
                    {
                        "rule": violation.rule,
                        "severity": violation.severity,
                        "detail": violation.detail,
                        "evidence": violation.evidence,
                    }
                )
        results = [
            _eval_dict(item, case_keys.get(item.id), violations.get(item.id, []))
            for item in evaluations
        ]
    return {"total": total, "limit": limit, "offset": offset, "results": results}


@router.get("/runs/{run_id}/summary")
async def get_summary(run_id: int) -> Any:
    func, error = _lazy("evalharness.reporting.summary", "build_summary")
    if error is not None:
        return error
    async with get_session() as session:
        if await session.get(Run, run_id) is None:
            raise HTTPException(status_code=404, detail="run not found")
        values = {
            "run_id": run_id,
            "id": run_id,
            "run": run_id,
            "session": session,
            "db": session,
        }
        return _jsonable(await _invoke(func, values))


# --------------------------------------------------------------------------- #
# observability / dashboard
# --------------------------------------------------------------------------- #
@router.get("/metrics")
async def metrics(request: Request) -> Any:
    func, error = _lazy("evalharness.obs.metrics", "metrics_response")
    if error is not None:
        return error
    refresh, refresh_error = _lazy("evalharness.obs.metrics", "refresh_from_db")
    if refresh_error is None:
        async with get_session() as session:
            await _invoke(refresh, {"session": session})
    result = await _invoke(func, {"request": request})
    if isinstance(result, Response):
        return result
    if isinstance(result, bytes):
        return Response(content=result, media_type="text/plain; version=0.0.4")
    return PlainTextResponse(str(result), media_type="text/plain; version=0.0.4")


@router.get("/report/{run_id}", response_class=HTMLResponse)
async def report(run_id: int) -> Any:
    func, error = _lazy("evalharness.reporting.dashboard", "render_report")
    if error is not None:
        return error
    async with get_session() as session:
        if await session.get(Run, run_id) is None:
            raise HTTPException(status_code=404, detail="run not found")
        values = {
            "run_id": run_id,
            "id": run_id,
            "run": run_id,
            "session": session,
            "db": session,
        }
        result = await _invoke(func, values)
    if isinstance(result, Response):
        return result
    if isinstance(result, bytes):
        result = result.decode("utf-8", errors="replace")
    return HTMLResponse(content=str(result))


def create_app() -> FastAPI:
    """Build the FastAPI application with every route bound."""
    app = FastAPI(title="evalharness", version=__version__, lifespan=lifespan)
    app.include_router(router)
    return app
