"""Judge implementations and factory."""

from __future__ import annotations

from typing import Any

from ...interfaces import Judge
from ._common import JudgeError
from .anthropic import AnthropicJudge
from .mock import MockJudge
from .openai import OpenAIJudge

__all__ = [
    "AnthropicJudge",
    "JudgeError",
    "MockJudge",
    "OpenAIJudge",
    "get_judge",
    "resolve_judge",
]

_OPENAI_NAMES = {"openai", "gpt", "oai"}
_ANTHROPIC_NAMES = {"anthropic", "claude"}
_MOCK_NAMES = {"mock", "none", "stub", "offline"}


def resolve_judge(name: str | None = None, settings: Any | None = None) -> tuple[str, str | None]:
    """Map a provider alias or real model name to ``(provider, model)``.

    Accepts ``mock``/``openai``/``anthropic`` plus names like ``gpt-4o``,
    ``o3-mini`` and ``claude-sonnet-4``. The explicit model is passed to the
    provider judge when it is a real model name.
    """
    if settings is None:
        from ...config import get_settings

        settings = get_settings()

    raw = str(name or getattr(settings, "judge_model", "mock") or "mock").strip()
    low = raw.casefold()
    if low in _MOCK_NAMES:
        return "mock", None
    if low in _OPENAI_NAMES:
        return "openai", None
    if low in _ANTHROPIC_NAMES:
        return "anthropic", None
    if low.startswith(("gpt-", "chatgpt-", "o1", "o3", "o4")):
        return "openai", raw
    if low.startswith("claude-"):
        return "anthropic", raw
    raise ValueError(f"unknown judge model: {name!r}")


def get_judge(name: str | None = None, settings: Any | None = None) -> Judge:
    """Build a judge by provider alias or model name."""
    if settings is None:
        from ...config import get_settings

        settings = get_settings()

    provider, explicit_model = resolve_judge(name, settings)
    threshold = float(getattr(settings, "default_pass_threshold", 80.0))

    if provider == "mock":
        return MockJudge(pass_threshold=threshold)
    if provider == "openai":
        return OpenAIJudge(
            api_key=getattr(settings, "openai_api_key", None),
            model=explicit_model or getattr(settings, "openai_model", None),
            pass_threshold=threshold,
        )
    return AnthropicJudge(
        api_key=getattr(settings, "anthropic_api_key", None),
        model=explicit_model or getattr(settings, "anthropic_model", None),
        pass_threshold=threshold,
    )
