from __future__ import annotations

import asyncio
import base64
import io
import json
from types import SimpleNamespace

import httpx
import numpy as np
import pytest

from minebrew.gateway import server
from minebrew.gateway.proxy import InferenceClient, InferenceContractError
from minebrew.gateway.server import create_app
from minebrew.gateway.storage import SessionStore
from minebrew.gateway.transform.images import IMAGE_NOTE

_SAMPLING = {"max_tokens": 8, "max_total_tokens": 10, "temperature": 0.2, "top_p": 1.0}

# One agent turn that asks for its own sampling, and the exact body vLLM received for it at 4eb433a,
# when the trainer still sent a 16-key sampling dict with every task. Moving the sampling policy into the
# gateway must not change a byte of it.
_AGENT_REQUEST = {
    "model": "openai/policy",
    "stream": True,
    "stream_options": {"include_usage": True},
    "max_completion_tokens": 77,
    "temperature": 0.9,
    "top_p": 0.5,
    "top_k": 20,
    "seed": 999,
    "logprobs": False,
    "top_logprobs": 5,
    "skip_special_tokens": True,
    "messages": [
        {"role": "developer", "content": "Be brief."},
        {"role": "user", "content": "Fix the bug."},
        {"role": "assistant", "content": "Looking.", "reasoning_content": "check the tests"},
        {"role": "user", "content": "Go on."},
    ],
    "tools": [{"type": "function", "function": {"name": "bash", "parameters": {"type": "object"}}}],
}
_GOLDEN_VLLM_BODY = {
    "frequency_penalty": 0.0,
    "ignore_eos": False,
    "logprobs": True,
    "chat_template_kwargs": {"current_date": "2026-03-01"},
    "max_tokens": 8,
    "messages": [
        {"content": "Be brief.", "role": "system"},
        {"content": "Fix the bug.", "role": "user"},
        {"content": "Looking.", "reasoning": "check the tests", "role": "assistant"},
        {"content": "Go on.", "role": "user"},
    ],
    "min_p": 0.0,
    "min_tokens": 1,
    "model": "policy",
    "n": 1,
    "presence_penalty": 0.0,
    "repetition_penalty": 1.0,
    "return_token_ids": True,
    "seed": None,
    "skip_special_tokens": True,
    "stream": False,
    "temperature": 1.0,
    "tools": [{"function": {"name": "bash", "parameters": {"type": "object"}}, "type": "function"}],
    "top_k": -1,
    "top_logprobs": 0,
    "top_p": 1.0,
    "truncate_prompt_tokens": 32,
}


def _engine_reply(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "prompt_token_ids": [1, 2],
            "choices": [
                {
                    "index": 0,
                    "token_ids": [3],
                    "message": {"role": "assistant", "content": "ok"},
                    "finish_reason": "stop",
                    "logprobs": {"content": [{"token": "ok", "logprob": -0.5}]},
                }
            ],
        },
    )


def _gateway(tmp_path, handler) -> SimpleNamespace:
    inference = InferenceClient(
        ["http://engine:8000"], max_tokens=8, max_total_tokens=40, temperature=1.0, top_p=1.0
    )
    inference._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    storage = SessionStore(artifact_root=tmp_path)
    storage.create_session("sk-minebrew-1", task_id="task-1", metadata={"task_name": "fix"})
    return SimpleNamespace(inference=inference, storage=storage, model_served="policy")


def _post(gateway, body: dict, path: str = "/v1/chat/completions", **headers) -> httpx.Response:
    async def run() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(gateway))
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
            return await client.post(path, json=body, headers=headers)

    return asyncio.run(run())


_AUTH = {"authorization": "Bearer sk-minebrew-1"}


def test_gateway_logs_do_not_show_the_live_session_key(tmp_path, caplog):
    caplog.set_level("INFO", logger=server.__name__)
    gateway = _gateway(tmp_path, _engine_reply)
    response = _post(gateway, _AGENT_REQUEST, **_AUTH)

    assert response.status_code == 200
    assert "session=..." in caplog.text
    assert "sk-minebrew-1" not in caplog.text


def test_agent_turn_reaches_vllm_with_the_golden_body(tmp_path) -> None:
    forwarded: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        forwarded.append(json.loads(request.content))
        return _engine_reply(request)

    gateway = _gateway(tmp_path, handler)
    gateway.storage._sessions["sk-minebrew-1"].started_on = "2026-03-01"  # a session that runs past midnight
    response = _post(gateway, _AGENT_REQUEST, authorization="Bearer sk-minebrew-1")

    assert response.status_code == 200
    assert forwarded == [_GOLDEN_VLLM_BODY]
    session = gateway.storage.load_completion_session("sk-minebrew-1")
    assert len(session.completions) == 1
    assert session.metadata == {"task_name": "fix", "session_id": "sk-minebrew-1", "task_id": "task-1"}


_IMAGE = "data:image/png;base64," + base64.b64encode(b"png bytes").decode()
# Codex's turn after its view_image tool, and a chat turn with an image beside its text.
_IMAGE_TURNS = [
    (
        "/v1/responses",
        {
            "model": "gpt-5.5",
            "input": [
                {"type": "message", "role": "user", "content": "Look at the image."},
                {"type": "function_call", "call_id": "call-1", "name": "view_image", "arguments": "{}"},
                {
                    "type": "function_call_output",
                    "call_id": "call-1",
                    "output": {"body": [{"type": "input_image", "image_url": _IMAGE}], "success": True},
                },
            ],
        },
    ),
    (
        "/v1/chat/completions",
        {
            "model": "policy",
            "messages": [
                {"role": "user", "content": "Look at the image."},
                {
                    "role": "user",
                    "content": [{"type": "text", "text": "see"}, {"type": "image_url", "image_url": {"url": _IMAGE}}],
                },
            ],
        },
    ),
]


@pytest.mark.parametrize(("path", "body"), _IMAGE_TURNS)
def test_an_engine_that_reads_no_images_gets_a_note_in_place_of_each_image(tmp_path, path, body) -> None:
    forwarded: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        forwarded.append(json.loads(request.content))
        return _engine_reply(request)

    gateway = _gateway(tmp_path, handler)
    gateway.inference.reads_images = False
    response = _post(gateway, body, path, **_AUTH)

    assert response.status_code == 200
    [request] = forwarded
    assert "image_url" not in json.dumps(request)
    last = request["messages"][-1]
    assert (last["role"], last["content"]) in [("user", IMAGE_NOTE), ("user", f"see\n{IMAGE_NOTE}")]
    [completion] = gateway.storage.load_completion_session("sk-minebrew-1").completions
    assert completion.request["messages"] == request["messages"]
    assert not list(tmp_path.rglob("media-*"))


@pytest.mark.parametrize(("path", "body"), _IMAGE_TURNS)
def test_an_engine_that_reads_images_gets_them(tmp_path, path, body) -> None:
    forwarded: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        forwarded.append(json.loads(request.content))
        return _engine_reply(request)

    response = _post(_gateway(tmp_path, handler), body, path, **_AUTH)

    assert response.status_code == 200
    assert forwarded[0]["messages"][-1]["content"][-1] == {"type": "image_url", "image_url": {"url": _IMAGE}}
    assert IMAGE_NOTE not in json.dumps(forwarded)


def test_a_token_count_for_an_engine_that_reads_no_images_counts_the_note(tmp_path) -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"count": 7, "max_model_len": 64, "tokens": []})

    gateway = _gateway(tmp_path, handler)
    gateway.inference.reads_images = False
    image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "cG5n"}}
    body = {"model": "m", "messages": [{"role": "user", "content": [{"type": "text", "text": "see"}, image]}]}
    response = _post(gateway, body, "/v1/messages/count_tokens?beta=true", **_AUTH)

    assert (response.status_code, response.json()) == (200, {"input_tokens": 7})
    assert seen[0]["messages"] == [{"role": "user", "content": f"see\n{IMAGE_NOTE}"}]


@pytest.mark.parametrize("headers", [{}, {"authorization": "Bearer sk-minebrew-ended"}, {"x-api-key": "guess"}])
def test_requests_outside_a_live_session_are_rejected(tmp_path, headers) -> None:
    gateway = _gateway(tmp_path, lambda request: pytest.fail("an unknown session reached vLLM"))

    response = _post(gateway, _AGENT_REQUEST, **headers)

    assert response.status_code == 401
    assert "sk-minebrew-ended" not in gateway.storage


def test_completion_uses_one_direct_request_with_trainer_sampling() -> None:
    forwarded: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        forwarded.append((str(request.url), payload))
        return httpx.Response(
            200,
            json={
                "prompt_token_ids": [1, 2, 3],
                "choices": [
                    {
                        "index": 0,
                        "token_ids": [4],
                        "message": {"role": "assistant", "content": "x", "reasoning": "why"},
                        "finish_reason": "stop",
                        "logprobs": {"content": [{"token": "x", "logprob": -0.1}]},
                    }
                ],
            },
        )

    async def run() -> dict:
        client = InferenceClient(["http://engine:9000"], **_SAMPLING)
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            return await client.completion(
                {
                    "model": "policy",
                    "stream": True,
                    "max_tokens": 99,
                    "max_completion_tokens": 77,
                    "temperature": 0.9,
                    "top_p": 0.5,
                    "top_k": 20,
                    "skip_special_tokens": True,
                    "include_stop_str_in_output": True,
                    "logprobs": False,
                    "return_token_ids": False,
                    "top_logprobs": 5,
                    "seed": 999,
                    "messages": [{"role": "assistant", "content": "prior", "reasoning_content": "thought"}],
                },
                session_id="session-1",
            )
        finally:
            await client.close()

    response = asyncio.run(run())

    assert len(forwarded) == 1
    url, payload = forwarded[0]
    assert url == "http://engine:9000/v1/chat/completions"
    assert payload["stream"] is False
    assert payload["max_tokens"] == 8
    assert payload["truncate_prompt_tokens"] == 2
    assert payload["temperature"] == 0.2
    assert payload["top_p"] == 1.0
    assert payload["top_k"] == -1
    assert payload["seed"] is None
    assert "max_total_tokens" not in payload
    assert "max_completion_tokens" not in payload
    assert payload["skip_special_tokens"] is True
    assert payload["include_stop_str_in_output"] is True
    assert payload["logprobs"] is True
    assert payload["return_token_ids"] is True
    assert payload["top_logprobs"] == 0
    assert payload["messages"][0]["reasoning"] == "thought"
    choice = response["choices"][0]
    assert response["prompt_token_ids"] == [1, 2, 3]
    assert choice["token_ids"] == [4]
    assert choice["message"]["reasoning_content"] == "why"
    assert choice["logprobs"]["content"][0]["token_id"] == 4


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (
            {"choices": [{"token_ids": [4], "logprobs": {"content": [{"logprob": -0.1}]}}]},
            "prompt_token_ids",
        ),
        ({"prompt_token_ids": [1]}, r"choices\[0\]"),
        (
            {"prompt_token_ids": [1], "choices": [{"logprobs": {"content": [{"logprob": -0.1}]}}]},
            r"choices\[0\]\.token_ids",
        ),
        (
            {"prompt_token_ids": [1], "choices": [{"token_ids": [4]}]},
            r"choices\[0\]\.logprobs\.content",
        ),
        (
            {
                "prompt_token_ids": [1],
                "choices": [{"token_ids": [4, 5], "logprobs": {"content": [{"logprob": -0.1}]}}],
            },
            "2 token IDs and 1 log probabilities",
        ),
        (
            {
                "prompt_token_ids": [1],
                "choices": [{"token_ids": [4], "logprobs": {"content": [{"token": "x"}]}}],
            },
            "token without a log probability",
        ),
    ],
)
def test_completion_rejects_invalid_training_fields(response, message) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=response)

    async def run() -> None:
        client = InferenceClient(["http://engine:9000"], **_SAMPLING)
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            await client.completion(
                {"model": "policy", "messages": [{"role": "user", "content": "x"}]},
                session_id="session-1",
            )
        finally:
            await client.close()

    with pytest.raises(InferenceContractError, match=message):
        asyncio.run(run())


def test_pause_parks_new_turns_without_waiting_for_inflight_ones() -> None:
    client = InferenceClient(["http://engine:9000/"], **_SAMPLING)
    release = asyncio.Event()
    turns: list[str] = []

    async def reply(request: httpx.Request) -> httpx.Response:
        content = json.loads(request.content)["messages"][0]["content"]
        turns.append(content)
        if content == "inflight":
            await release.wait()
        return _engine_reply(request)

    async def run() -> tuple[list[str], list[str]]:
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(reply))
        turn = lambda text: client.completion(
            {"model": "policy", "messages": [{"role": "user", "content": text}]}, session_id=text
        )
        inflight = asyncio.create_task(turn("inflight"))
        await asyncio.sleep(0.05)
        client.pause_generation()  # returns at once, though "inflight" has not finished
        parked = asyncio.create_task(turn("parked"))
        await asyncio.sleep(0.05)
        during_pause = list(turns)
        client.resume_generation()
        release.set()
        await asyncio.wait_for(asyncio.gather(inflight, parked), timeout=1.0)
        await client.close()
        return during_pause, turns

    during_pause, after = asyncio.run(run())

    assert during_pause == ["inflight"]
    assert after == ["inflight", "parked"]


def test_new_session_goes_to_least_loaded_engine_and_stays_there() -> None:
    engines = ["http://e0:8000", "http://e1:8000", "http://e2:8000"]
    loads = {"e0": (30, 4), "e1": (5, 1), "e2": None}  # e2's metrics are unreachable
    chats: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if request.url.path == "/metrics":
            if loads[host] is None:
                raise httpx.ConnectError("down", request=request)
            running, waiting = loads[host]
            return httpx.Response(
                200,
                text=(
                    "# HELP vllm:num_requests_running Number of requests running.\n"
                    f'vllm:num_requests_running{{engine="0",model_name="policy"}} {running}.0\n'
                    f'vllm:num_requests_waiting{{engine="0",model_name="policy"}} {waiting}.0\n'
                    f'vllm:num_requests_waiting_by_reason{{engine="0",reason="capacity"}} 99.0\n'
                ),
            )
        chats.append((json.loads(request.content)["messages"][0]["content"], host))
        return httpx.Response(
            200,
            json={
                "prompt_token_ids": [1],
                "choices": [{"token_ids": [4], "logprobs": {"content": [{"logprob": -0.1}]}}],
            },
        )

    async def turn(client: InferenceClient, session_id: str) -> None:
        await client.completion(
            {"model": "policy", "messages": [{"role": "user", "content": session_id}]},
            session_id=session_id,
        )

    async def run() -> None:
        client = InferenceClient(engines, **_SAMPLING)
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            await turn(client, "a")
            loads["e0"], loads["e1"] = (0, 0), (90, 9)  # later turns of "a" must not follow the load
            await turn(client, "a")
            client._loads_at -= client._LOAD_SNAPSHOT_SECONDS  # "b" starts after the poll "a" was placed from
            await turn(client, "b")
        finally:
            await client.close()

    asyncio.run(run())

    assert chats == [("a", "e1"), ("a", "e1"), ("b", "e0")]


def test_sessions_that_start_together_share_one_poll_and_spread_over_the_engines() -> None:
    # A poll of every engine for each new session is sessions x engines requests at once. With 32
    # sessions and 128 engines that stalled a gateway's event loop for good (256-GPU run, 2026-11-22).
    engines = [f"http://e{index}:8000" for index in range(4)]
    polls: list[str] = []
    chats: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/metrics":
            polls.append(request.url.host)
            return httpx.Response(200, text='vllm:num_requests_running{engine="0"} 0.0\n')
        chats.append(request.url.host)
        return httpx.Response(
            200,
            json={
                "prompt_token_ids": [1],
                "choices": [{"token_ids": [4], "logprobs": {"content": [{"logprob": -0.1}]}}],
            },
        )

    async def run() -> None:
        client = InferenceClient(engines, **_SAMPLING)
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            await asyncio.gather(
                *(
                    client.completion(
                        {"model": "policy", "messages": [{"role": "user", "content": "hi"}]}, session_id=f"s{index}"
                    )
                    for index in range(8)
                )
            )
        finally:
            await client.close()

    asyncio.run(run())

    assert sorted(polls) == ["e0", "e1", "e2", "e3"]
    assert sorted(chats) == ["e0", "e0", "e1", "e1", "e2", "e2", "e3", "e3"]


def test_engine_calls_do_not_go_through_a_proxy_exported_for_the_agents(monkeypatch) -> None:
    served: list[str] = []

    def server(name: str, status: str):
        async def reply(reader, writer) -> None:
            await reader.readuntil(b"\r\n\r\n")
            served.append(name)
            writer.write(f"HTTP/1.1 {status}\r\ncontent-length: 0\r\nconnection: close\r\n\r\n".encode())
            await writer.drain()
            writer.close()

        return asyncio.start_server(reply, "127.0.0.1", 0)

    async def run() -> None:
        async with await server("engine", "200 OK") as engine, await server("proxy", "502 Bad Gateway") as proxy:
            for name in ("HTTP_PROXY", "http_proxy"):
                monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.sockets[0].getsockname()[1]}")
            for name in ("NO_PROXY", "no_proxy"):
                monkeypatch.delenv(name, raising=False)
            client = InferenceClient([f"http://127.0.0.1:{engine.sockets[0].getsockname()[1]}"], **_SAMPLING)
            try:
                await client.health()
            finally:
                await client.close()

    asyncio.run(run())

    assert served == ["engine"]


def test_every_turn_reaches_its_engine_at_once_and_a_connection_the_engine_may_close_is_not_used_again() -> None:
    turns, waiting, connections = 150, [], set()

    async def engine(reader, writer) -> None:
        connections.add(writer)
        while await reader.readline():
            while (await reader.readline()).strip():
                pass
            waiting.append(None)
            while len(waiting) < turns and not reader.at_eof():  # no turn is answered before all have arrived
                await asyncio.sleep(0.01)
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}")
        writer.close()

    async def run() -> None:
        async with await asyncio.start_server(engine, "127.0.0.1", 0) as server:
            url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
            client = InferenceClient([url], **_SAMPLING)
            try:
                http = await client._get_client()
                await asyncio.wait_for(asyncio.gather(*(http.get(url) for _ in range(turns))), timeout=20)
                assert len(connections) == turns
                await asyncio.sleep(2.2)
                await http.get(url)
                assert len(connections) == turns + 1
            finally:
                await client.close()

    asyncio.run(run())


def _recorded(gateway) -> int:
    return len(gateway.storage.load_completion_session("sk-minebrew-1").completions)


def test_unknown_endpoints_get_a_404_in_their_api_shape_and_never_reach_vllm(tmp_path) -> None:
    gateway = _gateway(tmp_path, lambda request: pytest.fail("an unknown endpoint reached vLLM"))

    anthropic = _post(gateway, {"model": "x"}, "/v1/messages/batches", **_AUTH)
    openai = _post(gateway, {"model": "x", "input": "x"}, "/v1/embeddings", **_AUTH)

    assert (anthropic.status_code, anthropic.json()["type"]) == (404, "error")
    assert (openai.status_code, openai.json()["error"]["type"]) == (404, "not_found_error")
    assert _recorded(gateway) == 0


@pytest.mark.parametrize(
    ("path", "body", "expected"),
    [
        (
            "/v1/messages/count_tokens?beta=true",
            {"model": "claude", "messages": [{"role": "user", "content": "count me"}]},
            {"input_tokens": 7},
        ),
        (
            "/v1beta/models/gemini:countTokens",
            {"contents": [{"role": "user", "parts": [{"text": "count me"}]}]},
            {"totalTokens": 7},
        ),
    ],
)
def test_token_counts_come_from_the_tokenizer_and_record_nothing(tmp_path, path, body, expected) -> None:
    seen: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"count": 7, "max_model_len": 64, "tokens": []})

    gateway = _gateway(tmp_path, handler)
    response = _post(gateway, body, path, **_AUTH)

    assert (response.status_code, response.json()) == (200, expected)
    [(engine_path, tokenize)] = seen
    assert engine_path == "/tokenize"
    assert (tokenize["model"], tokenize["add_generation_prompt"]) == ("policy", True)
    assert "count me" in json.dumps(tokenize["messages"])
    assert _recorded(gateway) == 0


def _slow(reply, seconds: float = 0.2):
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(seconds)
        return reply(request)

    return handler


_USER = [{"role": "user", "content": "hi"}]


@pytest.mark.parametrize(
    ("path", "body", "beats", "tail"),
    [
        (
            "/v1/chat/completions",
            {"model": "m", "stream": True, "messages": _USER},
            ['data: {"id": "chatcmpl-', '"choices": [{"index": 0, "delta": {"role": "assistant"}', '"choices": []}'],
            "data: [DONE]\n\n",
        ),
        (
            "/v1/responses",
            {"model": "m", "stream": True, "input": "hi"},
            ["event: response.in_progress\n"],
            "event: response.completed",
        ),
        (
            "/v1/messages",
            {"model": "m", "stream": True, "max_tokens": 8, "messages": _USER},
            ['event: ping\ndata: {"type": "ping"}\n\n'],
            "event: message_stop",
        ),
        (
            "/v1beta/models/m:streamGenerateContent?alt=sse",
            {"contents": [{"role": "user", "parts": [{"text": "hi"}]}]},
            ["\n\ndata: "],
            '"finishReason"',
        ),
        ("/v1/chat/completions", {"model": "m", "messages": _USER}, ["\n\n{"], '"content": "ok"'),
    ],
)
def test_slow_completions_get_heartbeats_the_client_skips(tmp_path, monkeypatch, path, body, beats, tail) -> None:
    monkeypatch.setattr(server, "KEEPALIVE_SECONDS", 0.05)
    gateway = _gateway(tmp_path, _slow(_engine_reply))

    response = _post(gateway, body, path, **_AUTH)

    assert response.status_code == 200
    for beat in beats:
        assert beat in response.text
    assert tail in response.text
    assert _recorded(gateway) == 1
    if "stream" not in body and "contents" not in body:
        assert json.loads(response.text)["choices"][0]["message"]["content"] == "ok"


def test_errors_keep_their_status_until_the_reply_is_committed(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(server, "KEEPALIVE_SECONDS", 0.05)
    refuse = lambda request: httpx.Response(400, json={"error": {"message": "prompt too long", "type": "BadRequest"}})
    body = {"model": "m", "stream": True, "messages": _USER}

    fast = _post(_gateway(tmp_path / "fast", refuse), body, **_AUTH)
    slow = _post(_gateway(tmp_path / "slow", _slow(refuse)), body, **_AUTH)

    assert (fast.status_code, fast.json()["error"]["message"]) == (400, "prompt too long")
    assert slow.status_code == 200
    assert slow.text.rstrip().endswith('data: {"error": {"message": "prompt too long", "type": "upstream_http_error"}}')


def _routed_engine(requests: list[dict]):
    """An engine that returns routed experts as vLLM does: twenty prompt tokens a message and a hundred a tool,
    two sampled tokens, and a row for every position from ``routed_experts_prompt_start`` to the first sampled
    token. A start past the end of the prompt is refused."""

    def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        prompt = list(range(20 * len(body["messages"]) + 100 * len(body.get("tools") or [])))
        start = body["routed_experts_prompt_start"]
        if start > len(prompt):
            message = (
                f"routed_experts_prompt_start must be between 0 and the prompt length ({len(prompt)}), inclusive. "
                f"(parameter=routed_experts_prompt_start, value={start})"
            )
            return httpx.Response(400, json={"error": {"message": message, "type": "BadRequestError"}})
        positions = range(start, len(prompt) + 1)
        rows = np.array([[[position, 7]] for position in positions], dtype=np.uint8)
        encoded = io.BytesIO()
        np.save(encoded, rows)
        choice = {
            "token_ids": [90, 91],
            "message": {"role": "assistant", "content": "ok"},
            "finish_reason": "stop",
            "logprobs": {"content": [{"logprob": -0.5}, {"logprob": -0.5}]},
            "routed_experts": base64.b64encode(encoded.getvalue()).decode(),
        }
        return httpx.Response(200, json={"prompt_token_ids": prompt, "choices": [choice]})

    return reply


def test_with_routing_replay_a_turn_asks_only_for_the_experts_its_session_lacks(tmp_path) -> None:
    requests: list[dict] = []
    gateway = _gateway(tmp_path, _routed_engine(requests))
    gateway.inference.routing_replay = True
    user = {"role": "user", "content": "Fix the bug."}
    turn = [{"role": "assistant", "content": "an answer the agent edited"}, {"role": "user", "content": "Go on."}]

    first = _post(gateway, {"model": "policy", "messages": [user]}, **_AUTH)
    second = _post(gateway, {"model": "policy", "messages": [user, *turn]}, **_AUTH)

    # The last 16 tokens of a prompt are asked for again: a request may go on from before the template's
    # opening of the answer.
    assert [request["routed_experts_prompt_start"] for request in requests] == [0, 4]
    assert not {"routed_experts", "routed"} & {*first.json()["choices"][0], *second.json()["choices"][0]}
    opening, follow_up = gateway.storage.load_completion_session("sk-minebrew-1").completions
    assert opening.routed_experts[:, 0, 0].tolist() == list(range(21))  # the prompt and the first sampled token
    assert follow_up.routed_experts[:, 0, 0].tolist() == list(range(4, 61))
    assert (follow_up.routed_from, follow_up.routed_parent) == (4, opening.completion_id)


def test_with_routing_replay_a_turn_whose_prompt_is_shorter_than_its_parents_asks_for_all_its_experts(tmp_path) -> None:
    """Codex asks for its summary without the tools: the messages go on from the last turn, in a shorter prompt."""
    requests: list[dict] = []
    gateway = _gateway(tmp_path, _routed_engine(requests))
    gateway.inference.routing_replay = True
    user = {"role": "user", "content": "Fix the bug."}
    turn = [{"role": "user", "content": "Summarize the conversation."}]
    tools = [{"type": "function", "function": {"name": "shell", "parameters": {"type": "object"}}}]

    _post(gateway, {"model": "policy", "messages": [user], "tools": tools}, **_AUTH)
    summary = _post(gateway, {"model": "policy", "messages": [user, *turn]}, **_AUTH)

    assert summary.status_code == 200
    assert [request["routed_experts_prompt_start"] for request in requests] == [0, 104, 0]
    opening, asked = gateway.storage.load_completion_session("sk-minebrew-1").completions
    assert asked.routed_experts[:, 0, 0].tolist() == list(range(41))
    assert (asked.routed_from, asked.routed_parent) == (0, None)


@pytest.mark.parametrize("routed", [None, "three rows too few"])
def test_with_routing_replay_a_turn_without_its_routed_experts_fails(routed) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        reply = json.loads(_routed_engine([])(request).content)
        rows = np.load(io.BytesIO(base64.b64decode(reply["choices"][0]["routed_experts"])))[3:]
        encoded = io.BytesIO()
        np.save(encoded, rows)
        reply["choices"][0]["routed_experts"] = routed and base64.b64encode(encoded.getvalue()).decode()
        return httpx.Response(200, json=reply)

    async def run() -> None:
        client = InferenceClient(["http://engine:9000"], routing_replay=True, **_SAMPLING)
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            await client.completion({"model": "policy", "messages": [{}, {}]}, session_id="s")
        finally:
            await client.close()

    with pytest.raises(InferenceContractError, match="routed experts|routed_experts"):
        asyncio.run(run())
