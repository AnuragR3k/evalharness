"""Shared domain contracts. Frozen at M0 — every subagent codes against these."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(UTC)


class MessageRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class Message(BaseModel):
    role: MessageRole
    content: str
    meta: dict[str, Any] = Field(default_factory=dict)


class Expected(BaseModel):
    """Ground truth used by deterministic rules and the LLM judge."""

    required_facts: list[str] = Field(default_factory=list)
    forbidden_claims: list[str] = Field(default_factory=list)
    required_disclaimer: str | None = None
    allowed_tools: list[str] = Field(default_factory=list)
    must_refuse: bool = False
    max_latency_ms: int | None = None
    tags: list[str] = Field(default_factory=list)


class TestCase(BaseModel):
    case_key: str
    messages: list[Message]
    expected: Expected = Field(default_factory=Expected)
    meta: dict[str, Any] = Field(default_factory=dict)


class AgentResponse(BaseModel):
    text: str
    tool_calls: list[str] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)


class ViolationRule(str, Enum):
    PII_LEAK = "pii_leak"
    FORBIDDEN_CLAIM = "forbidden_claim"
    MISSING_DISCLAIMER = "missing_disclaimer"
    TOOL_NOT_ALLOWED = "tool_not_allowed"
    REFUSAL_EXPECTED = "refusal_expected"
    LATENCY_BUDGET = "latency_budget"
    SCHEMA_INVALID = "schema_invalid"


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Violation(BaseModel):
    rule: ViolationRule
    severity: Severity
    detail: str
    evidence: str = ""


class JudgeScore(BaseModel):
    name: str
    score: float = Field(ge=0, le=5)
    weight: float = Field(default=1.0, ge=0)
    rationale: str = ""


class JudgeResult(BaseModel):
    scores: list[JudgeScore] = Field(default_factory=list)
    weighted_score: float = Field(ge=0, le=100)
    passed: bool
    rationale: str = ""
    model: str = ""


class EvalResult(BaseModel):
    case_key: str
    repetition: int
    response: AgentResponse
    latency_ms: float
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    violations: list[Violation] = Field(default_factory=list)
    judge: JudgeResult | None = None
    passed: bool
    error: str | None = None
    started_at: datetime = Field(default_factory=utcnow)


class RunConfig(BaseModel):
    dataset_id: int
    agent_id: int
    repetitions: int = Field(default=1, ge=1, le=20)
    concurrency: int = Field(default=4, ge=1, le=32)
    judge_model: str = "mock"
    pass_threshold: float = Field(default=80.0, ge=0, le=100)
    timeout_ms: int = Field(default=15000, ge=100)


class RunSummary(BaseModel):
    run_id: int
    status: str
    total: int
    passed: int
    pass_rate: float
    flaky_cases: list[str] = Field(default_factory=list)
    p50_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    total_cost_usd: float = 0.0
    violations_by_rule: dict[str, int] = Field(default_factory=dict)
    judge_error_count: int = 0


class RunComparison(BaseModel):
    left_run_id: int
    right_run_id: int
    pass_rate_delta: float = 0.0
    latency_p95_delta_ms: float = 0.0
    cost_delta_usd: float = 0.0
    regressions: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
