"""HTTP client for forwarding requests to the vLLM engines."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
from collections import OrderedDict
from collections.abc import Sequence
from copy import deepcopy
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class UpstreamError(RuntimeError):
    """Base class for upstream gateway failures."""


class UpstreamHTTPError(UpstreamError):
    """Raised when the upstream returns a non-2xx status."""

    def __init__(self, status_code: int, body: dict[str, Any] | str | None = None):
        self.status_code = status_code
        self.body = body
        super().__init__(self._build_message(status_code, body))

    @staticmethod
    def _build_message(status_code: int, body: dict[str, Any] | str | None) -> str:
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                message = error.get("message")
                if isinstance(message, str) and message:
                    return message
            message = body.get("message")
            if isinstance(message, str) and message:
                return message
        if isinstance(body, str) and body:
            return body
        return f"Upstream request failed with status {status_code}"


class UpstreamTimeoutError(UpstreamError):
    """Raised when the upstream times out."""


class UpstreamTransportError(UpstreamError):
    """Raised for connection and transport failures."""


class InferenceContractError(UpstreamError):
    """Raised when an inference response violates the training contract."""


# The sampling the policy trains under, besides the four values the trainer sets. Like those, it
# overrides whatever the agent asks for, so no agent can change how tokens are sampled.
_FIXED_SAMPLING: dict[str, object] = {
    "top_k": -1,
    "min_p": 0.0,
    "min_tokens": 1,
    "repetition_penalty": 1.0,
    "frequency_penalty": 0.0,
    "presence_penalty": 0.0,
    "seed": None,
    "ignore_eos": False,
    "n": 1,
}


_TOKENIZE_KEYS = ("model", "messages", "tools", "chat_template_kwargs")


def _for_vllm(request: dict[str, Any]) -> dict[str, Any]:
    """A copy whose messages carry reasoning under the field vLLM's chat templates read."""
    request = deepcopy(request)
    for message in request.get("messages") or []:
        if isinstance(message, dict) and message.get("reasoning_content") is not None:
            message["reasoning"] = message.pop("reasoning_content")
    return request


class InferenceClient:
    """Direct httpx client to the vLLM engines' OpenAI-compatible APIs.

    Per-call bound comes from the session's remaining-timeout budget
    (`_await_with_budget` at the gateway node). The internal httpx timeout
    is only a liveness ceiling: a long turn on a loaded engine can exceed 15
    minutes, and timing it out makes the agent retry while vLLM keeps
    generating the abandoned request.
    """

    _LIVENESS_TIMEOUT_SECONDS = 3600.0
    # Far above the live sessions of one gateway; idle pins age out least-recently-used first.
    _MAX_SESSION_PINS = 4096

    def __init__(
        self,
        base_urls: Sequence[str],
        *,
        max_tokens: int | None,
        max_total_tokens: int,
        temperature: float,
        top_p: float,
    ):
        self.base_urls = tuple(url.rstrip("/") for url in base_urls)
        self._sampling = {**_FIXED_SAMPLING, "max_tokens": max_tokens, "temperature": temperature, "top_p": top_p}
        if max_tokens is not None and max_total_tokens > max_tokens:
            # Left-truncate a prompt that would not leave room for a full completion.
            self._sampling["truncate_prompt_tokens"] = max_total_tokens - max_tokens
        self._client: httpx.AsyncClient | None = None
        self._engine_by_session: OrderedDict[str, str] = OrderedDict()
        self._resumed = asyncio.Event()
        self._resumed.set()

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(self._LIVENESS_TIMEOUT_SECONDS, connect=30))
        return self._client

    async def _engine_load(self, url: str) -> float:
        client = await self._get_client()
        try:
            response = await client.get(f"{url}/metrics", timeout=5.0)
            response.raise_for_status()
        except httpx.HTTPError:
            return math.inf  # an unreachable engine takes no new sessions
        return sum(
            float(line.rsplit(" ", 1)[1])
            for line in response.text.splitlines()
            if line.startswith(("vllm:num_requests_running{", "vllm:num_requests_waiting{"))
        )

    async def _engine_for(self, session_id: str) -> str:
        """Pin each session to one engine so every turn hits its prefix cache.

        A new session goes to the engine with the fewest running + waiting requests as vLLM
        reports them. Placement without load feedback let one engine fill its KV cache and
        thrash while the others idled.
        """
        engine = self._engine_by_session.pop(session_id, None)
        if engine is None:
            engine = self.base_urls[0]
            if len(self.base_urls) > 1:
                loads = await asyncio.gather(*(self._engine_load(url) for url in self.base_urls))
                engine = min(zip(loads, self.base_urls), key=lambda pair: (pair[0], random.random()))[1]
        self._engine_by_session[session_id] = engine
        if len(self._engine_by_session) > self._MAX_SESSION_PINS:
            self._engine_by_session.popitem(last=False)
        return engine

    async def _read_error_body(self, response: httpx.Response) -> dict[str, Any] | str | None:
        content = await response.aread()
        if not content:
            return None

        text = content.decode("utf-8", errors="replace").strip()
        if not text:
            return None

        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text

    async def _raise_for_status(self, response: httpx.Response) -> None:
        if response.is_success:
            return

        body = await self._read_error_body(response)
        await response.aclose()
        raise UpstreamHTTPError(response.status_code, body)

    @staticmethod
    def _translate_transport_error(exc: httpx.RequestError) -> UpstreamError:
        if isinstance(exc, httpx.TimeoutException):
            return UpstreamTimeoutError("Upstream request timed out")
        return UpstreamTransportError(f"Upstream request failed: {exc}")

    async def completion(self, request: dict[str, Any], *, session_id: str) -> dict[str, Any]:
        """Run one non-streaming chat completion with the training sampling policy."""
        request_copy = _for_vllm(request)
        request_copy.update(self._sampling)
        # vLLM gives this OpenAI alias precedence over max_tokens.
        request_copy.pop("max_completion_tokens", None)
        request_copy["stream"] = False
        request_copy["logprobs"] = True
        request_copy["return_token_ids"] = True
        request_copy["top_logprobs"] = 0

        await self._resumed.wait()
        try:
            engine = await self._engine_for(session_id)
            client = await self._get_client()
            response = await client.post(f"{engine}/v1/chat/completions", json=request_copy)
            await self._raise_for_status(response)
        except httpx.RequestError as exc:
            raise self._translate_transport_error(exc) from exc

        result = response.json()
        prompt_ids = result.get("prompt_token_ids")
        if not isinstance(prompt_ids, list):
            raise InferenceContractError("chat completion returned no prompt_token_ids")

        choices = result.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise InferenceContractError("chat completion returned no choices[0]")
        choice = choices[0]
        token_ids = choice.get("token_ids")
        if not isinstance(token_ids, list):
            raise InferenceContractError("chat completion returned no choices[0].token_ids")
        logprobs = choice.get("logprobs")
        content = logprobs.get("content") if isinstance(logprobs, dict) else None
        if not isinstance(content, list):
            raise InferenceContractError("chat completion returned no choices[0].logprobs.content")
        if len(content) != len(token_ids):
            raise InferenceContractError(
                f"chat completion returned {len(token_ids)} token IDs and {len(content)} log probabilities"
            )
        if any(not isinstance(entry, dict) or entry.get("logprob") is None for entry in content):
            raise InferenceContractError("chat completion returned a token without a log probability")
        for entry, token_id in zip(content, token_ids, strict=True):
            entry["token_id"] = token_id
        message = choice.get("message")
        if (
            isinstance(message, dict)
            and message.get("reasoning_content") is None
            and message.get("reasoning") is not None
        ):
            message["reasoning_content"] = message.pop("reasoning")
        return result

    async def count_tokens(self, request: dict[str, Any], *, session_id: str) -> int:
        """Count a request's prompt tokens with the session's engine tokenizer; nothing is generated or recorded."""
        body = {key: value for key, value in _for_vllm(request).items() if key in _TOKENIZE_KEYS}
        try:
            engine = await self._engine_for(session_id)
            client = await self._get_client()
            response = await client.post(f"{engine}/tokenize", json={**body, "add_generation_prompt": True})
            await self._raise_for_status(response)
        except httpx.RequestError as exc:
            raise self._translate_transport_error(exc) from exc
        return response.json()["count"]

    def pause_generation(self) -> None:
        """Park new turns for a weight update.

        In-flight completions are not drained: the engines freeze them (vLLM ``pause_generation(mode="keep")``)
        across the update instead of letting them run to their natural end first, which with agentic turns of
        up to 16k tokens would idle every engine for minutes.
        """
        self._resumed.clear()

    def resume_generation(self) -> None:
        self._resumed.set()

    async def list_models(self) -> dict[str, Any]:
        """Passthrough GET /v1/models (every engine serves the same policy)."""
        client = await self._get_client()
        try:
            resp = await client.get(f"{self.base_urls[0]}/v1/models")
        except httpx.RequestError as exc:
            raise self._translate_transport_error(exc) from exc
        await self._raise_for_status(resp)
        return resp.json()

    async def health(self) -> dict[str, Any]:
        """GET /health on every engine."""
        client = await self._get_client()
        for url in self.base_urls:
            try:
                resp = await client.get(f"{url}/health")
            except httpx.RequestError as exc:
                raise self._translate_transport_error(exc) from exc
            await self._raise_for_status(resp)
        return {"status": "ok"}

    async def close(self):
        if self._client and not self._client.is_closed:
            await self._client.aclose()
