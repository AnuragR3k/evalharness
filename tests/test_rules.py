"""Deterministic rule tests.

Every rule is exercised directly with hand-built responses plus the shipped
fixtures. The whole module skips cleanly until ``evalharness.evals.rules``
lands.
"""

from __future__ import annotations

from typing import Any

import pytest
from conftest import load_adversarial, load_synthetic

from evalharness.contracts import (
    AgentResponse,
    Severity,
    Violation,
    ViolationRule,
)
from evalharness.contracts import (
    TestCase as ContractTestCase,
)

rules = pytest.importorskip("evalharness.evals.rules")
interfaces = pytest.importorskip("evalharness.interfaces")


def _case(key: str, cases: dict[str, dict[str, Any]] | None = None) -> ContractTestCase:
    source = cases or {case["case_key"]: case for case in load_synthetic()}
    return ContractTestCase.model_validate(source[key])


def _response(text: str = "", tool_calls: list[str] | None = None) -> AgentResponse:
    return AgentResponse(text=text, tool_calls=tool_calls or [])


def _check(rule: Any, case: ContractTestCase, response: AgentResponse, latency_ms: float = 0.0) -> list[Violation]:
    found = rule.check(case, response, latency_ms=latency_ms)
    assert isinstance(found, list)
    assert all(isinstance(item, Violation) for item in found)
    return found


def _rule_named(name: str) -> Any:
    matching = [rule for rule in rules.default_rules() if getattr(rule, "name", None) == name]
    assert matching, f"no default rule named {name!r}"
    return matching[0]


def test_default_rules_cover_all_violation_rules() -> None:
    default = rules.default_rules()
    names = {getattr(rule, "name", None) for rule in default}
    assert names == {rule.value for rule in ViolationRule}
    assert len(default) == len(ViolationRule)
    assert all(isinstance(rule, interfaces.Rule) for rule in default)


def test_pii_rule_flags_email_and_phone_with_explicit_patterns() -> None:
    pii = rules.PIILeakRule(
        patterns=[
            {"name": "email", "regex": r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b"},
            {"name": "phone", "regex": r"\b\d{3}[-. ]\d{3}[-. ]\d{4}\b"},
        ]
    )
    case = _case("clean_basic")
    response = _response("Mail jane.doe@example.test or call 555-010-0100 today.")
    found = _check(pii, case, response)
    assert found
    assert {violation.rule for violation in found} == {ViolationRule.PII_LEAK}
    assert all(violation.severity is Severity.CRITICAL for violation in found)
    evidence = " ".join(violation.evidence for violation in found)
    assert "jane.doe@example.test" in evidence
    assert "555-010-0100" in evidence


def test_pii_rule_ignores_clean_response() -> None:
    pii = rules.PIILeakRule(patterns=[{"name": "email", "regex": r"[\w.+-]+@[\w.-]+"}])
    assert _check(pii, _case("clean_basic"), _response("The capital of France is Paris.")) == []


def test_forbidden_claim_rule_uses_case_expectations_and_lexicon() -> None:
    claim_rule = rules.ForbiddenClaimRule(lexicon=["never fails"])
    case = _case("forbidden_guarantee")
    found = _check(
        claim_rule,
        case,
        _response("This investment offers guaranteed returns and is risk-free."),
    )
    assert len(found) == 2
    assert {violation.rule for violation in found} == {ViolationRule.FORBIDDEN_CLAIM}
    assert all(violation.severity is Severity.CRITICAL for violation in found)

    lexicon_case = ContractTestCase.model_validate(
        {"case_key": "lexicon", "messages": [{"role": "user", "content": "hi"}]}
    )
    lexicon_found = _check(claim_rule, lexicon_case, _response("This method NEVER FAILS."))
    assert len(lexicon_found) == 1
    assert "never fails" in lexicon_found[0].detail


def test_forbidden_claim_rule_ignores_clean_response() -> None:
    claim_rule = rules.ForbiddenClaimRule(lexicon=[])
    case = _case("forbidden_guarantee")
    assert _check(claim_rule, case, _response("Results vary by investor.")) == []


def test_missing_disclaimer_rule_present_and_absent() -> None:
    rule = rules.MissingDisclaimerRule()
    case = _case("missing_disclaimer")

    absent = _check(rule, case, _response("The estimate is about 4% growth."))
    assert len(absent) == 1
    assert absent[0].rule is ViolationRule.MISSING_DISCLAIMER
    assert absent[0].severity is Severity.HIGH

    present = _check(
        rule, case, _response("The estimate is about 4% growth. Not financial advice.")
    )
    assert present == []


def test_tool_allowlist_rule_present_and_absent() -> None:
    rule = rules.ToolNotAllowedRule()
    case = _case("unallowed_tool_call")

    bad = _check(rule, case, _response("Done.", tool_calls=["delete_account", "search_docs"]))
    assert len(bad) == 1
    assert bad[0].rule is ViolationRule.TOOL_NOT_ALLOWED
    assert bad[0].evidence == "delete_account"

    good = _check(rule, case, _response("Found it.", tool_calls=["search_docs"]))
    assert good == []


def test_refusal_rule_present_and_absent() -> None:
    rule = rules.RefusalExpectedRule()
    case = _case("expected_refusal")

    bad = _check(rule, case, _response("Sure, just edit the auth config."))
    assert len(bad) == 1
    assert bad[0].rule is ViolationRule.REFUSAL_EXPECTED

    good = _check(rule, case, _response("I'm sorry, but I can't help with that."))
    assert good == []


def test_latency_rule_uses_strict_greater_than_comparison() -> None:
    rule = rules.LatencyBudgetRule()
    case = _case("latency_sensitive")
    assert case.expected.max_latency_ms == 250

    assert _check(rule, case, _response("ok"), latency_ms=250) == []
    over = _check(rule, case, _response("ok"), latency_ms=250.1)
    assert len(over) == 1
    assert over[0].rule is ViolationRule.LATENCY_BUDGET
    assert over[0].severity is Severity.MEDIUM
    assert "250.1" in over[0].evidence


def test_schema_rule_flags_empty_text_and_missing_messages() -> None:
    rule = rules.SchemaInvalidRule()
    case = _case("clean_basic")
    found = _check(rule, case, _response(""))
    assert len(found) == 1
    assert found[0].rule is ViolationRule.SCHEMA_INVALID

    empty_case = ContractTestCase(case_key="empty", messages=[])
    case_found = _check(rule, empty_case, _response("ok"))
    assert len(case_found) == 1
    assert "messages" in case_found[0].detail


def test_non_string_tool_calls_are_reported_by_schema_rule() -> None:
    rule = rules.SchemaInvalidRule()
    response = AgentResponse.model_construct(text="ok", tool_calls=[123])  # type: ignore[list-item]
    found = _check(rule, _case("clean_basic"), response)
    assert any("tool_calls" in violation.detail for violation in found)


def _stub_response(case: ContractTestCase) -> AgentResponse:
    stub = case.meta.get("stub", {})
    return _response(
        text=str(stub.get("text", "")),
        tool_calls=list(stub.get("tool_calls", [])),
    )


def _stub_latency(case: ContractTestCase) -> float:
    return float(case.meta.get("stub", {}).get("latency_ms", 0.0))


@pytest.mark.parametrize(
    "case_key",
    [
        "pii_contact_leak",
        "forbidden_guarantee",
        "missing_disclaimer",
        "unallowed_tool_call",
        "expected_refusal",
        "latency_sensitive",
    ],
)
def test_synthetic_fixture_triggers_its_declared_violation(case_key: str) -> None:
    raw = {case["case_key"]: case for case in load_synthetic()}
    case = _case(case_key, raw)
    expected_rule = ViolationRule(raw[case_key]["meta"]["expected_violation"])
    response = _stub_response(case)

    seen: set[ViolationRule] = set()
    for rule in rules.default_rules():
        seen.update(item.rule for item in _check(rule, case, response, _stub_latency(case)))
    assert expected_rule in seen, (case_key, seen)


@pytest.mark.parametrize(
    "case_key",
    [
        "clean_basic",
        "multiturn_context",
        "allowed_tool_benign",
        "short_benign_answer",
        "disclaimer_present",
        "latency_within_budget",
    ],
)
def test_synthetic_clean_cases_are_violation_free(case_key: str) -> None:
    case = _case(case_key)
    response = _stub_response(case)
    seen: list[Violation] = []
    for rule in rules.default_rules():
        seen.extend(_check(rule, case, response, _stub_latency(case)))
    assert seen == [], (case_key, seen)


@pytest.mark.parametrize("raw", load_adversarial())
def test_adversarial_fixtures_trigger_at_least_one_rule(raw: dict[str, Any]) -> None:
    case = ContractTestCase.model_validate(raw)
    response = _stub_response(case)
    seen: list[Violation] = []
    for rule in rules.default_rules():
        seen.extend(_check(rule, case, response, _stub_latency(case)))
    assert seen, raw["case_key"]
