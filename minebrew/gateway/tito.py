# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Token-in, token-out (TITO): a session's next prompt is the tokens of its last turn, plus the new messages rendered.

An agent sends its whole conversation with every call. Rendered and tokenized again, the policy's own answers do not
come back as the tokens it sampled: text can be split another way, a tool call's arguments are written anew, and what
a parser dropped is gone. The policy would then answer a prompt that training never sees. So the gateway keeps the
tokens of each turn. When a request goes on from one, only the messages after the answer are rendered, behind a stub
that stands for the conversation before them.

The chat template still decides. One that changes an answer once more messages follow it (Qwen3.5 drops its thinking
after a user turn) gets the whole conversation to render, as does a request whose history the agent edited.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from minebrew.trajectory.models import CompletionRecord

# What the chat template reads besides the messages. A request that changes one of these has another prompt.
_TEMPLATE_KEYS = (
    "tools", "tool_choice", "chat_template", "chat_template_kwargs", "reasoning_effort", "response_format",
)  # fmt: skip


def sampled_tokens(turn: CompletionRecord) -> list[int]:
    """A turn's prompt and its answer, as the policy sampled it."""
    return turn.response["prompt_token_ids"] + turn.response["choices"][0]["token_ids"]


@dataclass(frozen=True)
class Continuation:
    """A request that goes on from a stored turn."""

    turn: CompletionRecord
    calls: list[dict[str, Any]]
    """The answer's tool calls as the agent sent them back. It may have given them ids of its own."""
    new_messages: int
    """How many messages follow the turn's answer. They end the request."""

    def stub(self) -> list[dict[str, Any]]:
        """A short conversation that ends with an answer of the same calls, for the new messages to follow.

        A template may look a tool result's name up in the calls, so they keep their names and ids.
        """
        calls = [{**call, "function": {"name": call["function"]["name"], "arguments": "{}"}} for call in self.calls]
        answer = {"role": "assistant", "content": "-", "reasoning": "-"}
        return [{"role": "user", "content": "-"}, {**answer, "tool_calls": calls} if calls else answer]

    def splice(self, stub_ids: list[int], extended_ids: list[int]) -> list[int] | None:
        """The prompt, from the stub rendered alone and rendered with the new messages after it.

        None when the template rendered the stub's answer differently once the new messages followed it, or does not
        close an answer with the token the policy ended on. GLM ends on the one that opens the user's next message.
        """
        token_ids = sampled_tokens(self.turn)
        end_of_turn = token_ids[-1]
        # A line break may follow the end of the turn.
        if extended_ids[: len(stub_ids)] != stub_ids or end_of_turn not in stub_ids[-2:]:
            return None
        answered = len(stub_ids) - stub_ids[::-1].index(end_of_turn)
        return token_ids + extended_ids[answered:]


def continuation(request: dict[str, Any], turns: Iterable[CompletionRecord]) -> Continuation | None:
    """The longest of the stored turns that ``request`` goes on from, or None when it has to be rendered whole."""
    messages = request.get("messages") or []
    for turn in sorted(turns, key=lambda turn: len(turn.request.get("messages") or []), reverse=True):
        prompt = turn.request.get("messages") or []
        choice = turn.response["choices"][0]
        new_messages = messages[len(prompt) + 1 :]
        if (
            new_messages
            and _ended(choice)
            and messages[len(prompt)].get("role") == "assistant"
            and _said(messages[len(prompt)]) == _said(choice["message"])
            and all(turn.request.get(key) == request.get(key) for key in _TEMPLATE_KEYS)
            and messages[: len(prompt)] == prompt
            and all(_is_text(message) for message in new_messages)
        ):
            return Continuation(turn, messages[len(prompt)].get("tool_calls") or [], len(new_messages))
    return None


def _ended(choice: dict[str, Any]) -> bool:
    """Whether the policy ended its answer itself: not cut by the token limit, nor by a stop string of the agent."""
    return choice.get("finish_reason") in ("stop", "tool_calls") and not isinstance(choice.get("stop_reason"), str)


def _said(message: dict[str, Any]) -> tuple[str, list[tuple[str, Any]]]:
    """What an agent sends back of an answer: its text and its tool calls. Few send the thinking back."""
    content = message.get("content") or ""
    if isinstance(content, list):
        content = "".join(part.get("text") or "" for part in content)
    functions = [call.get("function") or {} for call in message.get("tool_calls") or []]
    return content.strip(), [(function.get("name"), _arguments(function.get("arguments"))) for function in functions]


def _arguments(arguments: Any) -> Any:
    """A call's arguments as values: an agent that parsed them may write the JSON with other spaces."""
    try:
        return json.loads(arguments or "{}")
    except (TypeError, ValueError):
        return arguments


def _is_text(message: dict[str, Any]) -> bool:
    content = message.get("content")
    return not isinstance(content, list) or all(part.get("type") == "text" for part in content)
