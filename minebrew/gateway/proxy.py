# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""HTTP client for forwarding requests to the vLLM engines."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import random
import time
from collections import OrderedDict
from collections.abc import Sequence
from copy import deepcopy
from typing import Any

import httpx
import numpy as np

from minebrew.gateway.tito import Continuation, continuation, sampled_tokens
from minebrew.trajectory.models import CompletionRecord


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


# The sampling the policy trains under. The gateway sets these keys, and max_tokens, temperature and top_p from
# the trainer, over whatever the agent asks for. It does not touch stop, tool_choice, response_format or
# logit_bias: an agent that sends them changes what is sampled.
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


# A prompt ends with the template's opening of the answer, a few tokens that are not there when the next request
# goes on with a user turn in place of the answer, as an agent's request for a summary does.
_PROMPT_TAIL_TOKENS = 16


def _routed_parent(request: dict[str, Any], turns: Sequence[CompletionRecord]) -> tuple[CompletionRecord | None, int]:
    """The stored turn whose messages a request extends, and how many of its tokens the prompt is sure to begin with.

    It is the longest if several do, as the trajectory builder chains them. The engine then returns rows only for
    what follows those tokens.
    """
    messages = request.get("messages") or []
    for turn in sorted(turns, key=lambda turn: len(turn.request.get("messages") or []), reverse=True):
        tip = turn.request.get("messages") or []
        if tip and messages[: len(tip)] == tip:
            return turn, max(0, len(turn.response["prompt_token_ids"]) - _PROMPT_TAIL_TOKENS)
    return None, 0


def _routed_experts(choice: dict[str, Any], positions: int) -> np.ndarray:
    """The experts vLLM chose for the turn, checked against the positions the turn must cover."""
    encoded = choice.get("routed_experts")
    if not isinstance(encoded, str):
        raise InferenceContractError("chat completion returned no choices[0].routed_experts")
    rows = np.load(io.BytesIO(base64.b64decode(encoded)))
    if rows.ndim != 3 or len(rows) != positions:
        raise InferenceContractError(
            f"chat completion returned routed experts of shape {rows.shape} for {positions} positions"
        )
    return rows


class InferenceClient:
    """Direct httpx client to the vLLM engines' OpenAI-compatible APIs.

    The httpx timeout is the only bound on a call, and only a liveness
    ceiling: a long turn on a loaded engine can exceed 15 minutes, and timing
    it out makes the agent retry while vLLM keeps generating the abandoned
    request.
    """

    _LIVENESS_TIMEOUT_SECONDS = 3600.0
    # Far above the live sessions of one gateway; idle pins age out least-recently-used first.
    _MAX_SESSION_PINS = 4096
    # New sessions are placed from one poll of the engines for this long.
    _LOAD_SNAPSHOT_SECONDS = 2.0

    def __init__(
        self,
        base_urls: Sequence[str],
        *,
        max_tokens: int | None,
        max_total_tokens: int,
        temperature: float,
        top_p: float,
        routing_replay: bool = False,
        reads_images: bool = True,
    ):
        self.routing_replay = routing_replay
        self.reads_images = reads_images  # False: a note takes the place of every image an agent sends
        self.base_urls = tuple(url.rstrip("/") for url in base_urls)
        self._sampling = {**_FIXED_SAMPLING, "max_tokens": max_tokens, "temperature": temperature, "top_p": top_p}
        self._max_total_tokens = max_total_tokens
        if max_tokens is not None and max_total_tokens > max_tokens:
            # Left-truncate a prompt that would not leave room for a full completion.
            self._sampling["truncate_prompt_tokens"] = max_total_tokens - max_tokens
        self._client: httpx.AsyncClient | None = None
        self._engine_by_session: OrderedDict[str, str] = OrderedDict()
        self._loads: dict[str, float] = {}
        self._loads_at = -math.inf
        self._loads_lock = asyncio.Lock()
        self._resumed = asyncio.Event()
        self._resumed.set()

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            # The engines are on the cluster's own addresses. A proxy exported for the agents must not carry
            # these calls, so the environment's proxy settings are not read. An engine closes a connection that
            # was idle for 5 s; the gateway lets go of it first, so no call goes out on a closing one. Calls queue
            # in the engines, not here for a free connection.
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self._LIVENESS_TIMEOUT_SECONDS, connect=30),
                limits=httpx.Limits(keepalive_expiry=2),
                trust_env=False,
            )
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

    async def _engine_loads(self) -> dict[str, float]:
        """Every engine's load, polled once for all the sessions that start within a snapshot.

        A poll per new session puts sessions x engines requests into the connection pool when a
        wave of sessions starts, and httpcore's bookkeeping is quadratic in queued requests: with
        32 sessions and 128 engines the gateway's event loop stood still and no turn of the
        gateway's sessions was answered again.
        """
        async with self._loads_lock:
            if time.monotonic() - self._loads_at > self._LOAD_SNAPSHOT_SECONDS:
                loads = await asyncio.gather(*(self._engine_load(url) for url in self.base_urls))
                self._loads = dict(zip(self.base_urls, loads, strict=True))
                self._loads_at = time.monotonic()
            return self._loads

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
                loads = await self._engine_loads()
                engine = min(self.base_urls, key=lambda url: (loads[url], random.random()))
                # The engine reports this session only once its first turn arrives; count it here,
                # or every session placed from this snapshot goes to the same engine.
                loads[engine] += 1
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

    async def completion(
        self, request: dict[str, Any], *, session_id: str, turns: Sequence[CompletionRecord] = ()
    ) -> dict[str, Any]:
        """Run one non-streaming chat completion with the training sampling policy.

        ``turns`` are the session's stored turns. A request that goes on from one is sent as that turn's tokens
        plus those of the new messages; every other is rendered whole by the engine.

        With routing replay the reply's ``choices[0]["routed"]`` holds the experts each layer chose, as the fields
        of the turn's ``CompletionRecord``.
        """
        body = _for_vllm(request)
        body.update(self._sampling)
        # vLLM gives this OpenAI alias precedence over max_tokens.
        body.pop("max_completion_tokens", None)
        body["stream"] = False
        body["logprobs"] = True
        body["return_token_ids"] = True
        body["top_logprobs"] = 0

        engine = await self._engine_for(session_id)
        path, parent, shared = "/v1/chat/completions", None, 0
        continues = await asyncio.to_thread(continuation, request, turns)
        if continues and (token_body := await self._token_request(engine, body, continues)):
            path, body = "/inference/v1/generate", token_body
            parent, shared = continues.turn, len(sampled_tokens(continues.turn)) - 1
        elif self.routing_replay:
            parent, shared = await asyncio.to_thread(_routed_parent, request, turns)
        sampling = body.get("sampling_params", body)
        if self.routing_replay:
            sampling["routed_experts_prompt_start"] = shared
        await self._resumed.wait()
        try:
            result = await self._post(engine, path, body)
        except UpstreamHTTPError as refused:
            # The engine refuses a position past the end of the prompt. A request that goes on from a stored turn's
            # messages can still have a shorter prompt: Codex asks for its summary without the tools. Such a turn
            # continues none, and asks for all of its routed experts.
            if not shared or "routed_experts_prompt_start" not in str(refused):
                raise
            parent, shared = None, 0
            sampling["routed_experts_prompt_start"] = 0
            result = await self._post(engine, path, body)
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
        if self.routing_replay:
            rows = _routed_experts(choice, len(prompt_ids) + len(token_ids) - 1 - shared)
            held = parent is not None and prompt_ids[:shared] == sampled_tokens(parent)[:shared]
            choice["routed"] = {
                "routed_experts": rows,
                "routed_from": shared,
                "routed_parent": parent.completion_id if held else None,
            }
        choice.pop("routed_experts", None)  # never part of the agent's reply
        message = choice.get("message")
        if (
            isinstance(message, dict)
            and message.get("reasoning_content") is None
            and message.get("reasoning") is not None
        ):
            message["reasoning_content"] = message.pop("reasoning")
        return result

    async def _token_request(
        self, engine: str, body: dict[str, Any], continues: Continuation
    ) -> dict[str, Any] | None:
        """The chat request ``body`` for vLLM's token route, or None when its conversation has to be rendered whole."""
        stub = continues.stub()
        extended_messages = stub + body["messages"][-continues.new_messages :]
        render = "/v1/chat/completions/render"
        try:
            alone, extended = await asyncio.gather(
                self._post(engine, render, {**body, "messages": stub, "add_generation_prompt": False}),
                self._post(engine, render, {**body, "messages": extended_messages}),
            )
        except UpstreamHTTPError as refused:
            if refused.status_code != 400:
                raise
            return None  # the template does not take the stub
        token_ids = continues.splice(alone["token_ids"], extended["token_ids"])
        longest = self._sampling.get("truncate_prompt_tokens", self._max_total_tokens - 1)
        if token_ids is None or len(token_ids) > longest:
            return None
        room = self._max_total_tokens - len(token_ids)
        extended["sampling_params"]["max_tokens"] = min(self._sampling["max_tokens"] or room, room)
        return {**extended, "token_ids": token_ids, "output_mode": "derender"}

    async def _post(self, engine: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
        client = await self._get_client()
        try:
            response = await client.post(f"{engine}{path}", json=body)
            await self._raise_for_status(response)
        except httpx.RequestError as exc:
            raise self._translate_transport_error(exc) from exc
        reply = response.json()
        if "request_id" in reply:  # the token route's reply, which else has the fields of a chat completion
            reply |= {"id": reply.pop("request_id"), "object": "chat.completion"}
        return reply

    async def count_tokens(self, request: dict[str, Any], *, session_id: str) -> int:
        """Count a request's prompt tokens with the session's engine tokenizer; nothing is generated or recorded."""
        body = {key: value for key, value in _for_vllm(request).items() if key in _TOKENIZE_KEYS}
        engine = await self._engine_for(session_id)
        return (await self._post(engine, "/tokenize", {**body, "add_generation_prompt": True}))["count"]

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

    async def health(self) -> None:
        """GET /health on every engine."""
        client = await self._get_client()
        for url in self.base_urls:
            try:
                resp = await client.get(f"{url}/health")
            except httpx.RequestError as exc:
                raise self._translate_transport_error(exc) from exc
            await self._raise_for_status(resp)

    async def close(self):
        if self._client and not self._client.is_closed:
            await self._client.aclose()
