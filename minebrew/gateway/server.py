# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""The gateway's HTTP side: the LLM proxy its sessions' agents call."""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator, Iterator, Mapping
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from minebrew.gateway import session_label
from minebrew.gateway.detection import APIType, api_family, extract_model, route
from minebrew.gateway.proxy import UpstreamError, UpstreamHTTPError, UpstreamTimeoutError
from minebrew.gateway.transform import TransformManager
from minebrew.gateway.transform.base import BaseTransformer
from minebrew.gateway.transform.images import without_images

if TYPE_CHECKING:
    from minebrew.gateway.actor import GatewayActor

logger = logging.getLogger(__name__)

# A completion that is not back within this many seconds commits its reply to a 200, which then carries a heartbeat
# this often until the completion is. Clients that give up on a silent connection keep waiting instead of retrying
# while vLLM still generates the abandoned turn.
KEEPALIVE_SECONDS = 15.0
_SSE_HEADERS = {"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"}


def create_app(gateway: GatewayActor) -> FastAPI:
    """Proxy every agent request of a live session to the gateway's vLLM engines."""
    app = FastAPI(title="MineBrew Gateway")
    transform_manager = TransformManager()

    @app.api_route("/", methods=["GET", "HEAD"])
    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/models")
    async def list_models():
        try:
            return await gateway.inference.list_models()
        except Exception as exc:
            logger.error("Failed to list models: %s", exc)
            return JSONResponse({"error": str(exc)}, status_code=502)

    @app.api_route("/{path:path}", methods=["POST"])
    async def proxy_request(request: Request, path: str):
        full_path = request.url.path
        matched = route(full_path)
        if matched is None:
            api_type = api_family(full_path, dict(request.headers))
            body = _build_error_body(api_type, f"no such endpoint: POST {full_path}", error_type="not_found_error")
            return JSONResponse(body, status_code=404)
        api_type = matched.api_type
        try:
            body = await request.json()
        except Exception:
            return JSONResponse(
                _build_error_body(api_type, "Invalid JSON body", error_type="invalid_request_error"), status_code=400
            )

        # Agents authenticate with their session id; anything else is not one of this gateway's sessions.
        session_id = _api_key(request.headers, request.query_params)
        if session_id is None or session_id not in gateway.storage:
            return JSONResponse(
                _build_error_body(api_type, "unknown session", error_type="authentication_error"), status_code=401
            )

        original_model = extract_model(api_type, body)
        transformer = transform_manager.get(api_type)
        logger.info(
            "← %s %s | api=%s model=%s session=%s",
            request.method, full_path, api_type.value, original_model, session_label(session_id),
        )
        if matched.counts_tokens:
            return await _count_tokens(gateway, api_type, transformer, body, session_id)

        if full_path.endswith(":streamGenerateContent"):
            body["_streaming"] = True
        openai_request = transformer.transform_request(body.copy())
        if not gateway.inference.reads_images:
            openai_request = without_images(openai_request)
        openai_request["model"] = gateway.model_served
        stream = bool(openai_request.get("stream", False))
        completion = asyncio.ensure_future(
            _complete(gateway, api_type, openai_request, session_id, original_model)
        )
        done, _ = await asyncio.wait({completion}, timeout=KEEPALIVE_SECONDS)
        media_type = "text/event-stream" if stream else "application/json"
        headers = _SSE_HEADERS if stream else None
        if not done:
            return StreamingResponse(
                _keepalive(completion, api_type, transformer, body, stream), media_type=media_type, headers=headers
            )
        try:
            response = completion.result()
        except UpstreamError as exc:
            logger.warning("Upstream error for session %s: %s", session_label(session_id), exc)
            status_code, error_body = _upstream_error(api_type, exc)
            return JSONResponse(error_body, status_code=status_code)
        return Response(_render(api_type, transformer, response, body, stream), media_type=media_type, headers=headers)

    return app


async def _complete(
    gateway: GatewayActor,
    api_type: APIType,
    openai_request: dict[str, Any],
    session_id: str,
    original_model: str,
) -> dict[str, Any]:
    """Run the turn as one non-streaming completion and record it; streaming replies are replayed from it."""
    request = {key: value for key, value in openai_request.items() if key != "stream_options"}
    parent, routed_from = None, 0
    if gateway.inference.routing_replay:
        parent, routed_from = await asyncio.to_thread(
            gateway.storage.routed_parent, session_id, request.get("messages") or []
        )
    try:
        response = await gateway.inference.completion(request, session_id=session_id, routed_from=routed_from)
    except UpstreamHTTPError as refused:
        # The engine refuses a position past the end of the prompt. A request that goes on from a stored turn's
        # messages can still have a shorter prompt: Codex asks for its summary without the tools. Such a turn
        # continues none, and asks for all of its routed experts.
        if not routed_from or "routed_experts_prompt_start" not in str(refused):
            raise
        parent, routed_from = None, 0
        response = await gateway.inference.completion(request, session_id=session_id, routed_from=0)
    routed_experts = response["choices"][0].pop("routed_experts", None)  # never part of the agent's reply
    await asyncio.to_thread(
        gateway.storage.save_message,
        session_id,
        openai_request,
        response,
        model_requested=original_model,
        model_used=openai_request["model"],
        api_type=api_type.value,
        routed_experts=routed_experts,
        routed_parent=parent,
    )
    return response


async def _keepalive(
    completion: asyncio.Future,
    api_type: APIType,
    transformer: BaseTransformer,
    original_request: dict[str, Any],
    stream: bool,
) -> AsyncIterator[str]:
    """Heartbeats until the completion is back, then the reply, or the error in the reply's own format."""
    try:
        for beat in _heartbeats(api_type, stream, original_request):
            yield beat
            done, _ = await asyncio.wait({completion}, timeout=KEEPALIVE_SECONDS)
            if done:
                break
        try:
            yield _render(api_type, transformer, completion.result(), original_request, stream)
        except Exception as exc:
            logger.warning("Error after committing a keepalive reply: %s", exc)
            yield _stream_error_output(api_type, exc) if stream else json.dumps(_upstream_error(api_type, exc)[1])
    finally:
        # A client that hangs up mid-turn leaves nothing generating and nothing recorded.
        completion.cancel()


def _heartbeats(api_type: APIType, stream: bool, original_request: dict[str, Any]) -> Iterator[str]:
    """Endless bytes that the client's own parser skips. SSE comments are not used: gemini's parser jams on them."""
    if not stream or api_type == APIType.GOOGLE:
        return itertools.repeat("\n")  # leading JSON whitespace; an empty SSE line
    if api_type == APIType.ANTHROPIC:
        return itertools.repeat(_format_events([{"type": "ping"}]))
    if api_type == APIType.OPENAI_RESPONSES:
        in_progress = {"type": "response.in_progress", "response": {"object": "response", "status": "in_progress"}}
        return itertools.repeat(_format_events([in_progress]))
    chunk = {
        "id": f"chatcmpl-{uuid.uuid4().hex}",
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": original_request.get("model", ""),
        "choices": [],
    }
    opening = {**chunk, "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]}
    return itertools.chain([_format_data(opening)], itertools.repeat(_format_data(chunk)))


async def _count_tokens(
    gateway: GatewayActor,
    api_type: APIType,
    transformer: BaseTransformer,
    body: dict[str, Any],
    session_id: str,
) -> JSONResponse:
    """Answer a token count from the engine's tokenizer; it runs no generation and records nothing."""
    request = transformer.transform_request(dict(body.get("generateContentRequest", body)))
    if not gateway.inference.reads_images:
        request = without_images(request)
    request["model"] = gateway.model_served
    try:
        count = await gateway.inference.count_tokens(request, session_id=session_id)
    except UpstreamError as exc:
        status_code, error_body = _upstream_error(api_type, exc)
        return JSONResponse(error_body, status_code=status_code)
    return JSONResponse({"input_tokens": count} if api_type == APIType.ANTHROPIC else {"totalTokens": count})


def _api_key(headers: Mapping[str, str], query: Mapping[str, str]) -> str | None:
    """The API key of an OpenAI, Anthropic or Google client request."""
    authorization = headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        return authorization[7:].strip() or None
    key = headers.get("x-api-key") or headers.get("x-goog-api-key") or query.get("key") or ""
    return key.strip() or None


def _render(
    api_type: APIType,
    transformer: BaseTransformer,
    response: dict[str, Any],
    original_request: dict[str, Any],
    stream: bool,
) -> str:
    """The client's reply to a finished completion: a JSON body, or the whole stream replayed as one chunk."""
    if not stream:
        return json.dumps(transformer.transform_response(response, original_request))
    chunk = _response_to_stream_chunk(response)
    state = transformer.create_stream_state(original_request)
    if state is None:  # Chat Completions: the chunk passes through
        return _format_data(transformer.transform_stream_chunk(chunk, original_request, is_first=True)) + "data: [DONE]\n\n"
    events = [*state.process_chunk(chunk, is_first=True), *state.finalize()]
    if api_type == APIType.GOOGLE:
        return "".join(_format_data(event) for event in events)
    return _format_events(events)


def _format_events(events: list[dict[str, Any]]) -> str:
    """Anthropic and Responses SSE: every event names its type."""
    return "".join(f"event: {event.get('type', 'unknown')}\ndata: {json.dumps(event)}\n\n" for event in events)


def _format_data(chunk: dict[str, Any]) -> str:
    """Chat Completions and Google SSE: data lines only."""
    return f"data: {json.dumps(chunk, default=str)}\n\n"


def _error_type_name(exc: Exception) -> str:
    if isinstance(exc, UpstreamTimeoutError):
        return "timeout_error"
    if isinstance(exc, UpstreamHTTPError):
        return "upstream_http_error"
    if isinstance(exc, UpstreamError):
        return "upstream_error"
    return type(exc).__name__


def _build_error_body(
    api_type: APIType,
    message: str,
    *,
    error_type: str,
    upstream_body: dict[str, Any] | str | None = None,
) -> dict[str, Any]:
    if api_type == APIType.ANTHROPIC:
        if isinstance(upstream_body, dict):
            if upstream_body.get("type") == "error" and isinstance(upstream_body.get("error"), dict):
                return upstream_body
            error = upstream_body.get("error")
            if isinstance(error, dict):
                return {
                    "type": "error",
                    "error": {
                        "type": error.get("type", "api_error"),
                        "message": error.get("message", message),
                    },
                }
        return {"type": "error", "error": {"type": "api_error", "message": message}}

    if isinstance(upstream_body, dict) and "error" in upstream_body:
        return upstream_body

    if api_type == APIType.GOOGLE:
        status = "DEADLINE_EXCEEDED" if error_type == "timeout_error" else "INTERNAL"
        return {"error": {"message": message, "status": status}}

    return {"error": {"message": message, "type": error_type}}


def _upstream_error(api_type: APIType, exc: Exception) -> tuple[int, dict[str, Any]]:
    """The status code and the client's error body for a failed completion."""
    if isinstance(exc, UpstreamHTTPError):
        status_code, upstream_body = exc.status_code, exc.body
    else:
        status_code, upstream_body = (504 if isinstance(exc, UpstreamTimeoutError) else 502), None
    body = _build_error_body(api_type, str(exc), error_type=_error_type_name(exc), upstream_body=upstream_body)
    return status_code, body


def _stream_error_output(api_type: APIType, exc: Exception) -> str:
    message = str(exc)
    error_type = _error_type_name(exc)

    if api_type == APIType.ANTHROPIC:
        return _format_events([{"type": "error", "error": {"type": error_type, "message": message}}])
    if api_type == APIType.OPENAI_RESPONSES:
        return _format_events([{"type": "error", "message": message}])
    if api_type == APIType.GOOGLE:
        status = "DEADLINE_EXCEEDED" if error_type == "timeout_error" else "INTERNAL"
        return _format_data({"error": {"message": message, "status": status}})
    return _format_data({"error": {"message": message, "type": error_type}})


def _response_to_stream_chunk(response: dict[str, Any]) -> dict[str, Any]:
    """Convert a non-streaming chat completion into a single 'delta' chunk
    suitable for a transformer's stream_state.process_chunk / transform_stream_chunk."""
    choices = response.get("choices") or [{}]
    choice = choices[0]
    message = choice.get("message", {}) or {}

    tool_calls_delta: list[dict[str, Any]] = []
    for i, tc in enumerate(message.get("tool_calls") or []):
        func = tc.get("function", {}) or {}
        tool_calls_delta.append({
            "index": i,
            "id": tc.get("id"),
            "type": tc.get("type", "function"),
            "function": {
                "name": func.get("name", ""),
                "arguments": func.get("arguments", ""),
            },
        })

    delta: dict[str, Any] = {"role": "assistant"}
    if message.get("content") is not None:
        delta["content"] = message.get("content")
    if message.get("reasoning_content") is not None:
        delta["reasoning_content"] = message.get("reasoning_content")
    if tool_calls_delta:
        delta["tool_calls"] = tool_calls_delta

    return {
        "id": response.get("id"),
        "object": "chat.completion.chunk",
        "created": response.get("created"),
        "model": response.get("model"),
        "choices": [{
            "index": 0,
            "delta": delta,
            "finish_reason": choice.get("finish_reason"),
        }],
        "usage": response.get("usage"),
    }
