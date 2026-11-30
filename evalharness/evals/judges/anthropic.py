"""Anthropic-backed judge with strict JSON output and one retry on bad output."""

from __future__ import annotations

import httpx

from ...contracts import AgentResponse, JudgeResult, TestCase
from ._common import SYSTEM_PROMPT, JudgeError, json_completion, parse_judge_payload, user_prompt

DEFAULT_MODEL = "claude-3-5-sonnet-latest"
DEFAULT_BASE_URL = "https://api.anthropic.com/v1"
API_VERSION = "2023-06-01"


class AnthropicJudge:
    """Score via the Anthropic messages API, parsing JSON from text blocks."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout_s: float = 30.0,
        pass_threshold: float = 80.0,
    ) -> None:
        self.model_name = model or DEFAULT_MODEL
        self._api_key = api_key
        self._url = base_url.rstrip("/") + "/messages"
        self._timeout = timeout_s
        self.pass_threshold = pass_threshold

    def _key(self) -> str:
        if self._api_key:
            return self._api_key
        from ...config import get_settings

        key = get_settings().anthropic_api_key
        if not key:
            raise JudgeError("anthropic judge requires an API key (EH_ANTHROPIC_API_KEY)")
        return key

    async def score(self, case: TestCase, response: AgentResponse) -> JudgeResult:
        body = {
            "model": self.model_name,
            "max_tokens": 1024,
            "temperature": 0,
            "system": SYSTEM_PROMPT + "\nReturn only the JSON object.",
            "messages": [{"role": "user", "content": user_prompt(case, response)}],
        }
        headers = {
            "x-api-key": self._key(),
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }

        def extract(data: object) -> str:
            if not isinstance(data, dict):
                raise JudgeError("unexpected Anthropic response")
            blocks = data.get("content")
            if not isinstance(blocks, list):
                raise JudgeError("Anthropic response had no content blocks")
            text = "".join(
                block.get("text", "")
                for block in blocks
                if isinstance(block, dict) and block.get("type") == "text"
            )
            if not text:
                raise JudgeError("Anthropic response had no text blocks")
            return text

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            payload = await json_completion(
                client, url=self._url, headers=headers, body=body, extract_text=extract
            )
        return parse_judge_payload(payload, model=self.model_name, pass_threshold=self.pass_threshold)
