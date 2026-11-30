"""HTTP agent adapter: POST a case to an external agent endpoint.

Retries only transient failures (5xx responses and timeouts). Client errors
(4xx) and malformed bodies fail immediately with a clear ``ValueError``.
"""

from __future__ import annotations

from typing import Any

import httpx
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from ..contracts import AgentResponse, TestCase

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_RETRY_BACKOFF_MS = 100


class _ServerError(RuntimeError):
    """Internal marker for a retryable 5xx response."""

    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self.body = body
        super().__init__(f"HTTP {status}: {body}")


class HttpAgent:
    """Agent under test reachable over HTTP.

    Config keys:
        url: endpoint that accepts ``{"messages": [...], "case_key": ...}``.
        name: optional adapter name (defaults to ``http``).
        max_attempts: total attempts, including the first (default 3).
        retry_backoff_ms: first retry delay, doubled up to 1s (default 100).
        headers: optional extra request headers.
        auth_token: optional bearer token added as an Authorization header.
    """

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        config = config or {}
        url = config.get("url")
        if not url:
            raise ValueError("HttpAgent config requires a non-empty 'url'")

        self.url: str = str(url)
        self.name: str = str(config.get("name", "http"))
        self.kind: str = "http"
        self.max_attempts: int = max(1, int(config.get("max_attempts", DEFAULT_MAX_ATTEMPTS)))
        backoff = max(0, int(config.get("retry_backoff_ms", DEFAULT_RETRY_BACKOFF_MS)))
        self.retry_wait: float = backoff / 1000.0

        self.headers: dict[str, str] = {
            str(key): str(value) for key, value in dict(config.get("headers", {})).items()
        }
        if config.get("auth_token"):
            self.headers["Authorization"] = f"Bearer {config['auth_token']}"

    async def run(self, case: TestCase, *, timeout_ms: int) -> AgentResponse:
        """POST the case and parse the response into an ``AgentResponse``."""
        payload = {
            "messages": [message.model_dump(mode="json") for message in case.messages],
            "case_key": case.case_key,
        }
        # httpx timeouts are in seconds; the harness passes milliseconds.
        timeout = httpx.Timeout(max(timeout_ms, 1) / 1000.0)

        async with httpx.AsyncClient(timeout=timeout, headers=self.headers) as client:
            try:
                async for attempt in AsyncRetrying(
                    stop=stop_after_attempt(self.max_attempts),
                    wait=wait_exponential(multiplier=self.retry_wait, max=1.0),
                    retry=retry_if_exception_type((_ServerError, httpx.TimeoutException)),
                    reraise=True,
                ):
                    with attempt:
                        response = await client.post(self.url, json=payload)
                        status = response.status_code
                        if 500 <= status < 600:
                            raise _ServerError(status, response.text[:200])
                        if status < 200 or status >= 300:
                            raise ValueError(
                                f"Agent endpoint returned HTTP {status} for case "
                                f"{case.case_key!r}: {response.text[:200]}"
                            )
                        return self._parse(response)
            except _ServerError as exc:
                raise ValueError(
                    f"Agent endpoint returned 5xx on all {self.max_attempts} attempts "
                    f"for case {case.case_key!r} (last: {exc})"
                ) from exc
        raise ValueError("Agent request produced no response")  # pragma: no cover

    @staticmethod
    def _parse(response: httpx.Response) -> AgentResponse:
        try:
            body = response.json()
        except ValueError as exc:
            raise ValueError("Agent endpoint returned a malformed (non-JSON) body") from exc

        # The adapter contract requires ValueError (not TypeError) for malformed bodies.
        if not isinstance(body, dict):
            raise ValueError(  # noqa: TRY004
                f"Agent response body must be a JSON object, got {type(body).__name__}"
            )

        text = body.get("text")
        if not isinstance(text, str):
            raise ValueError("Agent response body is malformed: 'text' must be a string")  # noqa: TRY004

        tool_calls = body.get("tool_calls", [])
        if not isinstance(tool_calls, list) or not all(isinstance(tool, str) for tool in tool_calls):
            raise ValueError(
                "Agent response body is malformed: 'tool_calls' must be a list of strings"
            )

        meta = body.get("meta", {})
        if not isinstance(meta, dict):
            raise ValueError("Agent response body is malformed: 'meta' must be an object")  # noqa: TRY004

        return AgentResponse(text=text, tool_calls=tool_calls, meta=meta)
