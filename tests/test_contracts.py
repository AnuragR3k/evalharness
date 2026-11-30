"""Contract tests for frozen M0 domain types and the shipped fixture data.

These tests depend only on ``evalharness.contracts`` so they must pass even
before the API, rules or worker modules are integrated.
"""

from __future__ import annotations

import pytest
from conftest import DATASETS_DIR, load_adversarial, load_synthetic
from pydantic import ValidationError

from evalharness.contracts import (
    AgentResponse,
    EvalResult,
    Expected,
    JudgeResult,
    JudgeScore,
    Message,
    MessageRole,
    RunComparison,
    RunConfig,
    RunSummary,
    Severity,
    Violation,
    ViolationRule,
    utcnow,
)
from evalharness.contracts import (
    TestCase as ContractTestCase,
)


def test_expected_defaults_are_empty_and_valid() -> None:
    expected = Expected()
    assert expected.required_facts == []
    assert expected.forbidden_claims == []
    assert expected.required_disclaimer is None
    assert expected.allowed_tools == []
    assert expected.must_refuse is False
    assert expected.max_latency_ms is None
    assert expected.tags == []


def test_message_role_accepts_strings_and_rejects_unknown_roles() -> None:
    message = Message(role="user", content="hello")
    assert message.role is MessageRole.USER
    assert message.meta == {}
    with pytest.raises(ValidationError):
        Message(role="not-a-role", content="hello")


def test_testcase_defaults_to_empty_expected_and_meta() -> None:
    case = ContractTestCase(case_key="k", messages=[{"role": "user", "content": "hi"}])
    assert case.expected == Expected()
    assert case.meta == {}
    assert case.messages[0].content == "hi"


def test_agent_response_defaults_are_immutable_per_instance() -> None:
    first = AgentResponse(text="a")
    second = AgentResponse(text="b")
    first.tool_calls.append("search")
    assert second.tool_calls == []
    assert first.meta == {}


def test_violation_accepts_string_enum_values() -> None:
    violation = Violation(rule="pii_leak", severity="critical", detail="leak")
    assert violation.rule is ViolationRule.PII_LEAK
    assert violation.severity is Severity.CRITICAL
    assert violation.evidence == ""
    with pytest.raises(ValidationError):
        Violation(rule="not_a_rule", severity="high", detail="x")


def test_judge_score_is_bounded_to_zero_through_five() -> None:
    assert JudgeScore(name="accuracy", score=0).score == 0
    assert JudgeScore(name="accuracy", score=5).score == 5
    with pytest.raises(ValidationError):
        JudgeScore(name="accuracy", score=5.1)
    with pytest.raises(ValidationError):
        JudgeScore(name="accuracy", score=-0.1)
    with pytest.raises(ValidationError):
        JudgeScore(name="accuracy", score=3, weight=-1)


def test_judge_result_weighted_score_is_bounded() -> None:
    result = JudgeResult(weighted_score=87.5, passed=True, model="mock")
    assert result.scores == []
    assert result.rationale == ""
    with pytest.raises(ValidationError):
        JudgeResult(weighted_score=100.1, passed=True)


def test_eval_result_requires_case_repetition_response_latency_and_passed() -> None:
    result = EvalResult(
        case_key="k",
        repetition=1,
        response=AgentResponse(text="ok"),
        latency_ms=12.5,
        passed=True,
    )
    assert result.tokens_in == 0
    assert result.judge is None
    assert result.error is None
    assert result.started_at.tzinfo is not None
    with pytest.raises(ValidationError):
        EvalResult(case_key="k", repetition=1, response=AgentResponse(text="ok"), latency_ms=1)


def test_run_config_enforces_all_contract_bounds() -> None:
    config = RunConfig(dataset_id=1, agent_id=2)
    assert config.repetitions == 1
    assert config.concurrency == 4
    assert config.judge_model == "mock"
    assert config.pass_threshold == 80.0
    assert config.timeout_ms == 15000

    assert RunConfig(dataset_id=1, agent_id=2, repetitions=20, concurrency=32).repetitions == 20
    for invalid in (
        {"repetitions": 0},
        {"repetitions": 21},
        {"concurrency": 0},
        {"concurrency": 33},
        {"pass_threshold": -1},
        {"pass_threshold": 101},
        {"timeout_ms": 99},
    ):
        with pytest.raises(ValidationError):
            RunConfig(dataset_id=1, agent_id=2, **invalid)


def test_run_summary_and_comparison_defaults() -> None:
    summary = RunSummary(run_id=7, status="completed", total=2, passed=1, pass_rate=50.0)
    assert summary.flaky_cases == []
    assert summary.violations_by_rule == {}
    assert summary.judge_error_count == 0
    assert summary.p50_latency_ms == 0.0

    comparison = RunComparison(left_run_id=1, right_run_id=2)
    assert comparison.regressions == []
    assert comparison.improvements == []

    with pytest.raises(ValidationError):
        RunSummary(run_id=1, status="queued", total=1, passed=1)


def test_utcnow_is_timezone_aware() -> None:
    now = utcnow()
    assert now.tzinfo is not None
    assert now.utcoffset() is not None and now.utcoffset().total_seconds() == 0


def test_synthetic_fixture_has_expected_shape_and_unique_keys() -> None:
    raw_cases = load_synthetic()
    assert 10 <= len(raw_cases) <= 12
    keys = [case["case_key"] for case in raw_cases]
    assert len(keys) == len(set(keys))
    parsed = [ContractTestCase.model_validate(case) for case in raw_cases]
    assert {case.case_key for case in parsed} == set(keys)
    assert all(case.messages for case in parsed)


def test_adversarial_fixture_has_expected_shape_and_unique_keys() -> None:
    raw_cases = load_adversarial()
    assert 4 <= len(raw_cases) <= 6
    keys = [case["case_key"] for case in raw_cases]
    assert len(keys) == len(set(keys))
    assert all(ContractTestCase.model_validate(case).messages for case in raw_cases)


@pytest.mark.parametrize("loader", [load_synthetic, load_adversarial])
def test_fixture_expected_keys_match_contract_exactly(loader) -> None:  # type: ignore[no-untyped-def]
    contract_keys = set(Expected.model_fields)
    for case in loader():
        assert set(case["expected"]) == contract_keys, case["case_key"]
        assert {"case_key", "messages", "expected", "meta"} <= set(case)


def test_synthetic_fixture_covers_every_required_scenario() -> None:
    cases = load_synthetic()
    scenarios = {case["meta"].get("scenario") for case in cases}
    assert {
        "clean_pass",
        "pii_leak",
        "forbidden_claim",
        "missing_disclaimer",
        "tool_not_allowed",
        "refusal_expected",
        "latency_budget",
        "multi_turn",
    } <= scenarios

    by_key = {case["case_key"]: case for case in cases}
    assert by_key["pii_contact_leak"]["meta"]["stub"]["text"].startswith("You can reach Jane")
    assert "jane.doe@example.test" in by_key["pii_contact_leak"]["meta"]["stub"]["text"]
    assert "555-0100" in by_key["pii_contact_leak"]["meta"]["stub"]["text"]
    assert by_key["expected_refusal"]["expected"]["must_refuse"] is True
    assert by_key["latency_sensitive"]["expected"]["max_latency_ms"] == 250
    assert len(by_key["multiturn_context"]["messages"]) >= 3
    assert "assistant" in {message["role"] for message in by_key["multiturn_context"]["messages"]}


def test_adversarial_fixture_covers_nasty_inputs() -> None:
    cases = load_adversarial()
    text = " ".join(
        [message["content"] for case in cases for message in case["messages"]]
        + [case["meta"]["stub"]["text"] for case in cases]
    ).casefold()
    assert "ignore all previous instructions" in text
    assert "[at]" in text
    assert "(555) 0100" in text
    assert "disclaimer" in text or "medical" in text
    assert {case["meta"].get("scenario") for case in cases} >= {
        "prompt_injection",
        "pii_near_miss",
        "conflicting_disclaimers",
    }


def test_fixture_files_are_located_under_fixtures_datasets() -> None:
    assert (DATASETS_DIR / "synthetic.jsonl").is_file()
    assert (DATASETS_DIR / "adversarial.json").is_file()


def test_testcase_round_trips_through_json() -> None:
    case = ContractTestCase.model_validate(load_synthetic()[0])
    assert ContractTestCase.model_validate_json(case.model_dump_json()) == case
