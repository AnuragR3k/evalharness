"""OpenAI-backed judge with strict JSON output and one retry on bad output."""

from __future__ import annotations

import httpx

from ...contracts import AgentResponse, JudgeResult, TestCase
from ._common import SYSTEM_PROMPT, JudgeError, json_completion, parse_judge_payload, user_prompt

DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_BASE_URL = "https://api.openai.com/v1"


class OpenAIJudge:
    """Score via the OpenAI chat-completions API using ``response_format`` JSON."""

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
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._timeout = timeout_s
        self.pass_threshold = pass_threshold

    def _key(self) -> str:
        if self._api_key:
            return self._api_key
        from ...config import get_settings

        key = get_settings().openai_api_key
        if not key:
            raise JudgeError("openai judge requires an API key (EH_OPENAI_API_KEY)")
        return key

    async def score(self, case: TestCase, response: AgentResponse) -> JudgeResult:
        body = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt(case, response)},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0,
        }
        headers = {
            "Authorization": f"Bearer {self._key()}",
            "Content-Type": "application/json",
        }

        def extract(data: object) -> str:
            if not isinstance(data, dict):
                raise JudgeError("unexpected OpenAI response")
            choices = data.get("choices")
            if not isinstance(choices, list) or not choices:
                raise JudgeError("OpenAI response had no choices")
            message = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, str):
                raise JudgeError("OpenAI response had no message content")
            return content

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            payload = await json_completion(
                client, url=self._url, headers=headers, body=body, extract_text=extract
            )
        return parse_judge_payload(payload, model=self.model_name, pass_threshold=self.pass_threshold)
