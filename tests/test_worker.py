"""End-to-end worker test: queued run -> stub agent + mock judge -> persisted rows.

Skips cleanly if the worker, models, DB session or reporting modules are not
integrated yet. Uses the temporary SQLite database supplied by ``eh_db``.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest
from conftest import load_synthetic
from sqlalchemy import select


def _run_config(repetitions: int) -> dict[str, Any]:
    return {
        "dataset_id": 0,
        "agent_id": 0,
        "repetitions": repetitions,
        "concurrency": 2,
        "judge_model": "mock",
        "pass_threshold": 80.0,
        "timeout_ms": 15000,
    }


async def test_worker_once_persists_evaluations_and_summaries(eh_db: Any) -> None:
    models = pytest.importorskip("evalharness.models")
    db_session = pytest.importorskip("evalharness.db.session")
    worker = pytest.importorskip("evalharness.evals.worker")
    reporting = pytest.importorskip("evalharness.reporting.summary")
    pytest.importorskip("evalharness.adapters")
    pytest.importorskip("greenlet", reason="SQLAlchemy asyncio requires greenlet")

    await db_session.init_db()
    raw_cases = {case["case_key"]: case for case in load_synthetic()}

    async with db_session.get_session() as session:
        good_dataset = models.Dataset(name="good", version="1")
        bad_dataset = models.Dataset(name="bad", version="1")
        session.add_all([good_dataset, bad_dataset])
        await session.flush()

        for dataset, keys in (
            (good_dataset, ["clean_basic", "missing_disclaimer"]),
            (bad_dataset, ["clean_basic", "pii_contact_leak", "forbidden_guarantee"]),
        ):
            for key in keys:
                raw = raw_cases[key]
                session.add(
                    models.TestCaseRow(
                        dataset_id=dataset.id,
                        case_key=key,
                        messages_json=raw["messages"],
                        expected_json=raw["expected"],
                        meta_json=raw["meta"],
                    )
                )

        good_agent = models.AgentRow(
            name="stub-good", kind="stub", config_json={"mode": "good"}
        )
        bad_agent = models.AgentRow(
            name="stub-leaky", kind="stub", config_json={"mode": "leaky"}
        )
        session.add_all([good_agent, bad_agent])
        await session.flush()

        good_config = _run_config(2)
        good_config.update(dataset_id=good_dataset.id, agent_id=good_agent.id)
        bad_config = _run_config(1)
        bad_config.update(dataset_id=bad_dataset.id, agent_id=bad_agent.id)

        good_run = models.Run(
            dataset_id=good_dataset.id,
            agent_id=good_agent.id,
            status="queued",
            repetitions=2,
            judge_model="mock",
            config_json=good_config,
        )
        bad_run = models.Run(
            dataset_id=bad_dataset.id,
            agent_id=bad_agent.id,
            status="queued",
            repetitions=1,
            judge_model="mock",
            config_json=bad_config,
        )
        session.add_all([good_run, bad_run])
        await session.commit()
        good_run_id, bad_run_id = int(good_run.id), int(bad_run.id)

    # Two single-run passes drain the queue without spinning on the poll loop.
    await worker.run_worker(once=True)
    await worker.run_worker(once=True)

    async with db_session.get_session() as session:
        good_evals = (
            await session.execute(
                select(models.Evaluation).where(models.Evaluation.run_id == good_run_id)
            )
        ).scalars().all()
        bad_evals = (
            await session.execute(
                select(models.Evaluation).where(models.Evaluation.run_id == bad_run_id)
            )
        ).scalars().all()
        all_evals = [*good_evals, *bad_evals]
        bad_violations = (
            await session.execute(
                select(models.ViolationRow).where(
                    models.ViolationRow.evaluation_id.in_([item.id for item in bad_evals])
                )
            )
        ).scalars().all()

        assert len(good_evals) == 4
        assert len(bad_evals) == 3
        assert all(item.passed for item in good_evals)
        assert not any(item.passed for item in bad_evals)
        assert all(item.error is None for item in all_evals)
        assert all(isinstance(item.response_json, dict) and item.response_json["text"] for item in all_evals)
        assert all(
            isinstance(item.scores_json, dict)
            and item.scores_json["model"] == "mock"
            and 0 <= item.scores_json["weighted_score"] <= 100
            for item in all_evals
        )
        assert {item.repetition for item in good_evals} == {1, 2}

        assert len(bad_violations) == 5
        assert Counter(item.rule for item in bad_violations) == {
            "pii_leak": 3,
            "forbidden_claim": 2,
        }
        assert all(item.severity == "critical" for item in bad_violations)

        good_run_row = await session.get(models.Run, good_run_id)
        bad_run_row = await session.get(models.Run, bad_run_id)
        assert good_run_row is not None and good_run_row.status == "completed"
        assert bad_run_row is not None and bad_run_row.status == "completed"
        assert good_run_row.started_at is not None and good_run_row.finished_at is not None

        good_summary = await reporting.build_summary(good_run_id, session)
        bad_summary = await reporting.build_summary(bad_run_id, session)

    assert good_summary.run_id == good_run_id
    assert good_summary.status == "completed"
    assert (good_summary.total, good_summary.passed) == (4, 4)
    assert good_summary.pass_rate == 100.0
    assert good_summary.violations_by_rule == {}
    assert good_summary.total_cost_usd == 0.0
    assert good_summary.p50_latency_ms >= 0

    assert bad_summary.run_id == bad_run_id
    assert bad_summary.status == "completed"
    assert (bad_summary.total, bad_summary.passed) == (3, 0)
    assert bad_summary.pass_rate == 0.0
    assert bad_summary.violations_by_rule == {"forbidden_claim": 2, "pii_leak": 3}
    assert bad_summary.judge_error_count == 0
