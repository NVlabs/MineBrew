# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""A session's later turns are sent as the tokens it sampled, not rendered again."""

import asyncio
import json

import httpx
import pytest

from minebrew.gateway.proxy import InferenceClient, UpstreamHTTPError
from minebrew.gateway.tito import continuation
from minebrew.trajectory.models import CompletionRecord

_END = 99  # the end-of-turn token
_USER = {"role": "user", "content": "Fix the bug."}
_CALL = {"id": "c1", "type": "function", "function": {"name": "bash", "arguments": '{"command": "ls"}'}}
_ANSWER = {"role": "assistant", "content": "Listing.", "reasoning_content": "look first", "tool_calls": [_CALL]}
_RESULT = {"role": "tool", "tool_call_id": "c1", "content": "app.py"}
_TOOLS = [{"type": "function", "function": {"name": "bash", "parameters": {"type": "object"}}}]


def _turn(message=_ANSWER, messages=(_USER,), prompt=(1, 2, 3), answer=(40, 41, _END), **choice) -> CompletionRecord:
    choice = {"finish_reason": "tool_calls", "message": message, "token_ids": list(answer), **choice}
    return CompletionRecord(
        completion_id="turn",
        request={"messages": list(messages), "tools": _TOOLS},
        response={"prompt_token_ids": list(prompt), "choices": [choice]},
    )


def _request(*messages, **fields) -> dict:
    return {"model": "policy", "messages": list(messages), "tools": _TOOLS, **fields}


@pytest.mark.parametrize(
    "echo",
    [
        _ANSWER,
        {key: value for key, value in _ANSWER.items() if key != "reasoning_content"},  # most agents drop the thinking
        {**_ANSWER, "content": [{"type": "text", "text": "Listing.\n"}]},
        {**_ANSWER, "tool_calls": [{**_CALL, "function": {"name": "bash", "arguments": '{"command":"ls"}'}}]},
    ],
)
def test_a_request_that_sends_the_answer_back_goes_on_from_its_turn(echo):
    turn = _turn()
    found = continuation(_request(_USER, echo, _RESULT), [turn])

    assert (found.turn, found.new_messages) == (turn, 1)


def test_the_longest_turn_a_request_extends_is_the_one_it_goes_on_from():
    later = _turn({"role": "assistant", "content": "Done."}, messages=(_USER, _ANSWER, _RESULT))
    request = _request(_USER, _ANSWER, _RESULT, {"role": "assistant", "content": "Done."}, _USER, _USER)

    found = continuation(request, [_turn(), later])

    assert (found.turn, found.new_messages) == (later, 2)


@pytest.mark.parametrize(
    ("request_", "turn"),
    [
        (_request(_USER), _turn()),  # the same request again
        (_request(_USER, _ANSWER), _turn()),  # nothing follows the answer
        (_request({**_USER, "content": "Fix the other bug."}, _ANSWER, _RESULT), _turn()),
        (_request(_USER, {**_ANSWER, "content": "Edited."}, _RESULT), _turn()),
        (_request(_USER, {**_ANSWER, "tool_calls": []}, _RESULT), _turn()),
        (_request(_USER, _USER, _RESULT), _turn()),  # a summary request in place of the answer
        (_request(_USER, _ANSWER, _RESULT, tools=[]), _turn()),
        (_request(_USER, _ANSWER, _RESULT, reasoning_effort="low"), _turn()),
        (_request(_USER, _ANSWER, {**_RESULT, "content": [{"type": "image_url", "image_url": {}}]}), _turn()),
        (_request(_USER, _ANSWER, _RESULT), _turn(finish_reason="length")),  # the answer has no end
        (_request(_USER, _ANSWER, _RESULT), _turn(finish_reason="stop", stop_reason="</done>")),
    ],
)
def test_every_other_request_is_rendered_whole(request_, turn):
    assert continuation(request_, [turn]) is None


def _engine(sent: list, extended: list | None = None):
    """vLLM with a template of one token a message: 10 a user, 20 an answer and then the end of the turn, 30 a tool
    result, and 5 where the next answer opens. ``extended`` is the stub with the new messages after it, rendered."""

    def reply(request: httpx.Request) -> httpx.Response:
        body, path = json.loads(request.content), request.url.path
        sent.append((path, body))
        if path == "/v1/chat/completions/render":
            ids = [7]
            for message in body["messages"]:
                ids += {"user": [10], "assistant": [20, _END, 6], "tool": [30]}[message["role"]]
            if body.get("add_generation_prompt", True):
                ids = extended or [*ids, 5]
            sampling = {"max_tokens": 1, "logprobs": 0}
            rendered = {"token_ids": ids, "sampling_params": sampling, "parse_context": {"tools": []}}
            return httpx.Response(200, json=rendered)
        prompt = body.get("token_ids") or [1, 2, 3]
        choice = {
            "index": 0,
            "token_ids": [50, _END],
            "message": {"role": "assistant", "content": "ok", "reasoning": "sure"},
            "finish_reason": "stop",
            "logprobs": {"content": [{"token": "ok", "logprob": -0.5}, {"token": "", "logprob": -0.1}]},
        }
        return httpx.Response(200, json={"request_id": "r1", "prompt_token_ids": prompt, "choices": [choice]})

    return reply


def _complete(handler, request, turns, **limits) -> dict:
    async def run():
        limits_ = {"max_tokens": 8, "max_total_tokens": 40, **limits}
        client = InferenceClient(["http://engine:8000"], temperature=1.0, top_p=1.0, **limits_)
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            return await client.completion(request, session_id="s", turns=turns)
        finally:
            await client.close()

    return asyncio.run(run())


def test_a_later_turn_is_sent_as_the_sampled_tokens_and_those_of_the_new_messages():
    sent = []
    reply = _complete(_engine(sent), _request(_USER, _ANSWER, _RESULT), [_turn()])

    *renders, (path, body) = sent
    assert path == "/inference/v1/generate"
    # The turn's prompt and answer, then what the template writes after an answer's end, the result, the next opening.
    assert body["token_ids"] == [1, 2, 3, 40, 41, _END, 6, 30, 5]
    assert (body["output_mode"], body["sampling_params"]["max_tokens"]) == ("derender", 8)
    # Neither render holds the conversation, only a stub with the answer's calls and the new messages.
    assert [[message["role"] for message in body["messages"]] for _, body in renders] == [
        ["user", "assistant"], ["user", "assistant", "tool"],
    ]
    assert all("Fix the bug." not in json.dumps(body["messages"]) for _, body in renders)
    assert renders[1][1]["messages"][1]["tool_calls"] == [{**_CALL, "function": {"name": "bash", "arguments": "{}"}}]
    assert reply["prompt_token_ids"] == body["token_ids"]
    assert (reply["id"], reply["object"]) == ("r1", "chat.completion")
    assert reply["choices"][0]["message"]["reasoning_content"] == "sure"


@pytest.mark.parametrize(
    ("extended", "limits"),
    [
        ([7, 10, 21, _END, 6, 30, 5], {}),  # the template changes an answer that messages follow
        (None, {"max_total_tokens": 16}),  # the prompt would not leave room for an answer: vLLM cuts its start
    ],
)
def test_a_conversation_the_template_or_the_window_changes_is_rendered_whole(extended, limits):
    sent = []
    _complete(_engine(sent, extended), _request(_USER, _ANSWER, _RESULT), [_turn()], **limits)

    path, body = sent[-1]
    assert path == "/v1/chat/completions"
    assert [message["role"] for message in body["messages"]] == ["user", "assistant", "tool"]


def test_the_stub_s_calls_have_the_ids_the_agent_sent():
    """Hermes gives a call an id of its own, and the template finds a result's tool by it."""
    sent, own = [], {**_CALL, "id": "hermes-1"}
    answer, result = {**_ANSWER, "tool_calls": [own]}, {**_RESULT, "tool_call_id": "hermes-1"}
    _complete(_engine(sent), _request(_USER, answer, result), [_turn()])

    assert sent[-1][0] == "/inference/v1/generate"
    assert sent[1][1]["messages"][1]["tool_calls"] == [{**own, "function": {"name": "bash", "arguments": "{}"}}]


def test_an_answer_that_ends_on_the_opening_of_the_user_s_message_is_rendered_whole():
    """GLM's policy ends on the token that opens a user message, which is no end of an answer in the template."""
    sent = []
    _complete(_engine(sent), _request(_USER, _ANSWER, _RESULT), [_turn(answer=(40, 41, 10))])

    assert sent[-1][0] == "/v1/chat/completions"


@pytest.mark.parametrize(("status", "refused"), [(400, False), (404, True)])
def test_only_a_template_that_refuses_the_stub_is_passed_over(status, refused):
    """An engine without the token routes must fail the run's first later turn, not train it on rendered prompts."""
    engine = _engine([])

    def handler(request):
        render = request.url.path.endswith("/render")
        return httpx.Response(status, json={"error": {"message": "no"}}) if render else engine(request)

    if refused:
        with pytest.raises(UpstreamHTTPError):
            _complete(handler, _request(_USER, _ANSWER, _RESULT), [_turn()])
    else:
        assert _complete(handler, _request(_USER, _ANSWER, _RESULT), [_turn()])["prompt_token_ids"] == [1, 2, 3]


def test_with_routing_replay_a_later_turn_asks_only_for_the_experts_after_the_sampled_tokens():
    import base64
    import io

    import numpy as np

    sent = []
    engine = _engine(sent)

    def handler(request):
        response = engine(request)
        if request.url.path != "/inference/v1/generate":
            return response
        reply, body = response.json(), json.loads(request.content)
        rows = range(body["sampling_params"]["routed_experts_prompt_start"], len(body["token_ids"]) + 1)
        encoded = io.BytesIO()
        np.save(encoded, np.array([[[row]] for row in rows], dtype=np.uint8))
        reply["choices"][0]["routed_experts"] = base64.b64encode(encoded.getvalue()).decode()
        return httpx.Response(200, json=reply)

    reply = _complete(handler, _request(_USER, _ANSWER, _RESULT), [_turn()], routing_replay=True)

    routed = reply["choices"][0]["routed"]
    # The turn's own rows end before its last sampled token, the first position asked for here.
    assert (routed["routed_from"], routed["routed_parent"]) == (5, "turn")
    assert routed["routed_experts"][:, 0, 0].tolist() == [5, 6, 7, 8, 9]
