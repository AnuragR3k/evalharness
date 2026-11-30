"""FastAPI integration flow against a temporary SQLite database.

The whole module skips until ``evalharness.api.app`` is importable. The
``api_client`` fixture (see conftest.py) sets ``EH_DATABASE_URL`` *before* the
app module is imported so no real database is ever touched.
"""

from __future__ import annotations

from typing import Any

from conftest import load_synthetic

AUTH = {"Authorization": "Bearer test-token"}


def _created_id(response: Any) -> int:
    assert response.status_code in {200, 201, 202}, response.text
    body = response.json()
    for key in ("id", "run_id", "dataset_id", "agent_id"):
        if key in body:
            return int(body[key])
    raise AssertionError(f"no identifier in response: {body}")


def _seed(api_client: Any) -> tuple[int, int]:
    dataset_response = api_client.post(
        "/datasets",
        headers=AUTH,
        json={"name": "synthetic", "version": "1", "cases": load_synthetic()},
    )
    dataset_id = _created_id(dataset_response)

    agent_response = api_client.post(
        "/agents",
        headers=AUTH,
        json={"name": "stub-good", "kind": "stub", "config": {"mode": "good"}},
    )
    agent_id = _created_id(agent_response)
    assert agent_response.json()["kind"] == "stub"
    return dataset_id, agent_id


def test_health_endpoint(api_client: Any) -> None:
    response = api_client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "evalharness"


def test_mutations_require_bearer_token(api_client: Any) -> None:
    response = api_client.post("/datasets", json={"name": "unauthorized", "cases": []})
    assert response.status_code == 401


def test_dataset_list_reflects_created_fixture(api_client: Any) -> None:
    dataset_id, _ = _seed(api_client)
    response = api_client.get("/datasets")
    assert response.status_code == 200
    datasets = response.json()
    assert any(item["id"] == dataset_id for item in datasets)
    created = next(item for item in datasets if item["id"] == dataset_id)
    assert created["name"] == "synthetic"
    assert created["case_count"] == len(load_synthetic())


def test_dataset_accepts_jsonl_multipart_upload(api_client: Any) -> None:
    from conftest import DATASETS_DIR

    content = (DATASETS_DIR / "synthetic.jsonl").read_bytes()
    response = api_client.post(
        "/datasets",
        headers=AUTH,
        files={"file": ("synthetic.jsonl", content, "application/x-ndjson")},
        data={"name": "uploaded", "version": "2"},
    )
    assert response.status_code in {200, 201}, response.text
    assert response.json()["case_count"] == len(load_synthetic())


def test_agent_list_reflects_created_stub(api_client: Any) -> None:
    _, agent_id = _seed(api_client)
    response = api_client.get("/agents")
    assert response.status_code == 200
    agents = response.json()
    assert any(item["id"] == agent_id for item in agents)
    created = next(item for item in agents if item["id"] == agent_id)
    assert created["name"] == "stub-good"
    assert created["kind"] == "stub"
    assert created["config"] == {"mode": "good"}


def test_create_dataset_rejects_invalid_jsonl(api_client: Any) -> None:
    response = api_client.post(
        "/datasets",
        headers=AUTH,
        files={"file": ("broken.jsonl", b"not json\n", "application/x-ndjson")},
    )
    assert response.status_code == 400


def test_run_lifecycle_endpoints(api_client: Any) -> None:
    dataset_id, agent_id = _seed(api_client)
    queued = api_client.post(
        "/runs",
        headers=AUTH,
        json={
            "dataset_id": dataset_id,
            "agent_id": agent_id,
            "repetitions": 1,
            "concurrency": 2,
            "judge_model": "mock",
            "pass_threshold": 80.0,
            "timeout_ms": 15000,
        },
    )
    assert queued.status_code in {200, 201, 202}, queued.text
    run_id = _created_id(queued)
    assert queued.json().get("status") == "queued"

    listed = api_client.get("/runs")
    assert listed.status_code == 200
    assert any(item["id"] == run_id for item in listed.json())

    detail = api_client.get(f"/runs/{run_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["id"] == run_id
    assert body["dataset_id"] == dataset_id
    assert body["agent_id"] == agent_id
    assert body["status"] == "queued"

    results = api_client.get(f"/runs/{run_id}/results")
    assert results.status_code == 200
    assert results.json()["total"] == 0
    assert results.json()["results"] == []

    missing = api_client.get("/runs/999999")
    assert missing.status_code == 404


def test_run_creation_validates_references_and_config(api_client: Any) -> None:
    dataset_id, agent_id = _seed(api_client)
    invalid = api_client.post(
        "/runs",
        headers=AUTH,
        json={"dataset_id": dataset_id, "agent_id": agent_id, "repetitions": 0},
    )
    assert invalid.status_code == 400
