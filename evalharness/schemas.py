"""Pydantic request models.

These are thin wrappers around the frozen contracts in :mod:`evalharness.contracts`;
domain objects themselves are never redefined here.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .contracts import RunConfig, TestCase


class DatasetCreate(BaseModel):
    """JSON body for ``POST /datasets`` (JSONL uploads are parsed into the same shape)."""

    name: str
    version: str = "1"
    cases: list[TestCase] = Field(default_factory=list)


class AgentCreate(BaseModel):
    """JSON body for ``POST /agents``."""

    name: str
    kind: Literal["stub", "http", "voice"] = "stub"
    config: dict[str, Any] = Field(default_factory=dict)


class RunCreate(RunConfig):
    """JSON body for ``POST /runs``.

    Inherits ``dataset_id`` / ``agent_id`` as required and all tuning defaults
    (``repetitions``, ``concurrency``, ``judge_model``, ``pass_threshold``,
    ``timeout_ms``) directly from :class:`evalharness.contracts.RunConfig`.
    """
