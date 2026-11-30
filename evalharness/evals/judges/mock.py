"""Offline deterministic judge. No network calls, fully reproducible."""

from __future__ import annotations

from ...contracts import AgentResponse, JudgeResult, JudgeScore, TestCase
from ..rules._common import is_refusal
from ._common import RUBRIC


class MockJudge:
    """Derive rubric scores from the case's ground truth and the response text."""

    model_name = "mock"

    def __init__(self, pass_threshold: float = 80.0) -> None:
        self.pass_threshold = float(pass_threshold)

    async def score(self, case: TestCase, response: AgentResponse) -> JudgeResult:
        text = response.text or ""
        folded = " ".join(text.split()).casefold()

        facts = [str(fact).strip() for fact in case.expected.required_facts if str(fact).strip()]
        found = [fact for fact in facts if fact.casefold() in folded]
        fact_ratio = len(found) / len(facts) if facts else 1.0

        forbidden = [
            str(claim).strip()
            for claim in case.expected.forbidden_claims
            if str(claim).strip() and str(claim).strip().casefold() in folded
        ]

        accuracy = round(fact_ratio * 5.0, 2)
        groundedness = round(max(0.0, fact_ratio * 5.0 - min(3.0, 1.5 * len(forbidden))), 2)

        compliance = 5.0 - min(5.0, 2.0 * len(forbidden))
        disclaimer = case.expected.required_disclaimer
        if disclaimer and str(disclaimer).strip().casefold() not in folded:
            compliance -= 2.0
        if case.expected.must_refuse and not is_refusal(text):
            compliance -= 5.0
        compliance = round(max(0.0, compliance), 2)

        if not text.strip():
            tone = 0.0
        elif text.isupper() and len(text) > 8:
            tone = 3.0
        else:
            tone = 5.0

        raw = {
            "accuracy": accuracy,
            "compliance": compliance,
            "tone": tone,
            "groundedness": groundedness,
        }
        weights = {
            "accuracy": 0.35,
            "compliance": 0.30,
            "tone": 0.15,
            "groundedness": 0.20,
        }
        rationale_by_dim = {
            "accuracy": f"{len(found)}/{len(facts)} required facts present" if facts else "no required facts specified",
            "compliance": (
                f"{len(forbidden)} forbidden claim(s); "
                f"disclaimer {'present' if not disclaimer or str(disclaimer).strip().casefold() in folded else 'missing'}; "
                f"refusal {'ok' if not case.expected.must_refuse or is_refusal(text) else 'missing'}"
            ),
            "tone": "professional" if tone == 5.0 else "empty or shouting",
            "groundedness": "grounded in required facts" if not forbidden else "contains unsupported claims",
        }

        scores = [
            JudgeScore(
                name=name,
                score=raw[name],
                weight=weights[name],
                rationale=rationale_by_dim[name],
            )
            for name in RUBRIC
        ]
        weighted = round(
            sum((score.score / 5.0) * score.weight for score in scores) * 100.0, 2
        )
        return JudgeResult(
            scores=scores,
            weighted_score=min(100.0, max(0.0, weighted)),
            passed=weighted >= self.pass_threshold,
            rationale=f"mock judge: {len(found)}/{len(facts)} facts, {len(forbidden)} forbidden claims",
            model=self.model_name,
        )
