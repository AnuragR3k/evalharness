"""Shared fixtures and helpers for the evalharness test suite.

Fixtures deliberately reset the process-wide settings cache and the lazily
created SQLAlchemy engine before each test: the application reads
``EH_DATABASE_URL`` once and caches it, so tests need a clean slate to point
the API and worker at their own temporary SQLite files.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATASETS_DIR = ROOT / "fixtures" / "datasets"


def load_synthetic() -> list[dict[str, Any]]:
    """Return every raw JSONL object from the synthetic dataset fixture."""
    path = DATASETS_DIR / "synthetic.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_adversarial() -> list[dict[str, Any]]:
    """Return every case from the adversarial dataset fixture."""
    path = DATASETS_DIR / "adversarial.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return list(data["cases"] if isinstance(data, dict) else data)


def reset_harness_state() -> None:
    """Forget cached settings and the cached async engine between tests."""
    try:
        from evalharness.config import get_settings
    except ImportError:
        return
    get_settings.cache_clear()
    try:
        from evalharness.db import session as db_session
    except ImportError:
        return
    # Abandon the old engine rather than disposing it: it may belong to the
    # event loop owned by a previous TestClient, and disposing cross-loop is
    # needlessly fragile in tests. File-backed SQLite makes this safe.
    for attribute, value in (("_engine", None), ("_session_factory", None), ("_initialized", False)):
        if hasattr(db_session, attribute):
            setattr(db_session, attribute, value)


@pytest.fixture
def eh_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the harness at a fresh, file-backed SQLite database."""
    db_path = tmp_path / "harness.db"
    monkeypatch.setenv("EH_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    monkeypatch.setenv("EH_API_TOKEN", "test-token")
    monkeypatch.setenv("EH_JUDGE_MODEL", "mock")
    reset_harness_state()
    yield db_path
    reset_harness_state()


@pytest.fixture
def api_client(eh_db: Path):  # type: ignore[no-untyped-def]  # TestClient is optional
    """Return an authenticated-ready TestClient, skipping when the API is absent."""
    pytest.importorskip("fastapi.testclient")
    # SQLAlchemy's asyncio engine needs greenlet, which is not part of the
    # base install in some environments; skip rather than error when absent.
    pytest.importorskip("greenlet", reason="SQLAlchemy asyncio requires greenlet")
    from fastapi.testclient import TestClient

    app_module = pytest.importorskip("evalharness.api.app")
    factory = getattr(app_module, "create_app", None)
    app = factory() if callable(factory) else getattr(app_module, "app", None)
    if app is None:
        pytest.skip("evalharness.api.app exposes neither create_app() nor app")
    with TestClient(app) as client:
        yield client
