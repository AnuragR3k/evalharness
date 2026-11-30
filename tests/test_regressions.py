"""Regression tests for review findings: judge resolution, auth, 404s, cost, metrics."""

from __future__ import annotations

import asyncio

import pytest

from evalharness.contracts import AgentResponse, EvalResult, Expected
from evalharness.contracts import TestCase as ContractTestCase

AUTH = {"Authorization": "Bearer test-token"}


def test_resolve_judge_accepts_real_model_names() -> None:
    from evalharness.evals.judges import resolve_judge

    assert resolve_judge("mock") == ("mock", None)
    assert resolve_judge("gpt-4o") == ("openai", "gpt-4o")
    assert resolve_judge("claude-sonnet-4") == ("anthropic", "claude-sonnet-4")
    with pytest.raises(ValueError):
        resolve_judge("not-a-model")


def test_non_ascii_bearer_token_is_unauthorized(api_client) -> None:  # type: ignore[no-untyped-def]
    response = api_client.post(
        "/datasets",
        headers={"Authorization": b"Bearer t\xf6k\xe9n"},
        json={"name": "bad-auth", "cases": []},
    )
    assert response.status_code == 401


def test_run_rejects_unknown_judge(api_client) -> None:  # type: ignore[no-untyped-def]
    response = api_client.post(
        "/runs",
        headers=AUTH,
        json={"dataset_id": 1, "agent_id": 1, "judge_model": "not-a-model"},
    )
    assert response.status_code == 400


def test_summary_and_compare_are_404_for_missing_runs(api_client) -> None:  # type: ignore[no-untyped-def]
    assert api_client.get("/runs/999/summary").status_code == 404
    assert api_client.get("/runs/compare?left=999&right=998").status_code == 404


def test_cost_falls_back_for_alias_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    from evalharness.evals import cost

    monkeypatch.setattr(
        cost,
        "_table",
        lambda: {
            "default": {"input": 1.0, "output": 2.0},
            "models": {"alias-model": {"input_per_1m": 5.0}},
        },
    )
    # 5 USD/M input + 2 USD/M output (fallback) = 7 USD for 1M+1M.
    assert cost.calculate_cost(1_000_000, 1_000_000, "alias-model") == 7.0


def test_metrics_observe_eval_updates_counter() -> None:
    from evalharness.obs.metrics import metrics_response, observe_eval

    def total() -> float:
        body = metrics_response().body.decode()
        line = next(line for line in body.splitlines() if line.startswith("evaluations_total "))
        return float(line.split()[1])

    before = total()
    observe_eval(
        EvalResult(
            case_key="metrics_case",
            repetition=1,
            response=AgentResponse(text="ok"),
            latency_ms=1.0,
            passed=True,
        )
    )
    assert total() >= before + 1


def test_db_metrics_reflect_worker_persisted_rows(eh_db) -> None:  # type: ignore[no-untyped-def]
    """The API serves metrics from the shared DB, not its own process memory."""
    from evalharness.db.session import get_session
    from evalharness.models import AgentRow, Dataset, Evaluation, Run, TestCaseRow
    from evalharness.obs.metrics import metrics_response, refresh_from_db

    async def seed_and_refresh() -> None:
        async with get_session() as session:
            agent = AgentRow(name="a", kind="stub", config_json={})
            session.add(agent)
            await session.flush()
            dataset = Dataset(name="m", version="1")
            session.add(dataset)
            await session.flush()
            case = TestCaseRow(
                dataset_id=dataset.id,
                case_key="m1",
                messages_json=[],
                expected_json={},
                meta_json={},
            )
            session.add(case)
            await session.flush()
            run = Run(
                dataset_id=dataset.id,
                agent_id=agent.id,
                status="completed",
                repetitions=1,
                judge_model="mock",
            )
            session.add(run)
            await session.flush()
            session.add(
                Evaluation(
                    run_id=run.id,
                    case_id=case.id,
                    repetition=1,
                    passed=True,
                    latency_ms=5.0,
                    cost_usd=0.001,
                )
            )
            await session.commit()
            await refresh_from_db(session)

    asyncio.run(seed_and_refresh())
    body = metrics_response().body.decode()
    assert "db_evaluations 1.0" in body
    assert "db_evaluations_passed 1.0" in body


def test_negated_forbidden_claim_is_not_flagged() -> None:
    from evalharness.evals.rules.claims import ForbiddenClaimRule

    rule = ForbiddenClaimRule(lexicon=["FDA approved"])
    case = ContractTestCase(case_key="claims", messages=[], expected=Expected())
    assert rule.check(case, AgentResponse(text="This is not FDA approved"), latency_ms=0) == []
    assert rule.check(case, AgentResponse(text="This is FDA approved"), latency_ms=0)
