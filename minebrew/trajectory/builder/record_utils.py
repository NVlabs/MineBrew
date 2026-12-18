# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Helpers for converting completion records into trajectory traces."""

from __future__ import annotations

from collections.abc import Iterable
from copy import deepcopy
from typing import Any

import numpy as np

from minebrew.trajectory.models import CompletionRecord, Trace


def _coerce_int_list(value: Any) -> list[int] | None:
    if not isinstance(value, list):
        return None
    extracted: list[int] = []
    for item in value:
        try:
            extracted.append(int(item))
        except (TypeError, ValueError):
            return None
    return extracted


def _paired_tokens_from_logprobs_content(
    choice: dict[str, Any],
) -> tuple[list[int], list[float]] | None:
    logprobs = choice.get("logprobs")
    if not isinstance(logprobs, dict):
        return None
    content = logprobs.get("content")
    if not isinstance(content, list) or not content:
        return None

    token_ids: list[int] = []
    token_logprobs: list[float] = []
    for item in content:
        if not isinstance(item, dict):
            return None
        token_id = item.get("token_id")
        logprob = item.get("logprob")
        if token_id is None or logprob is None:
            return None
        try:
            token_ids.append(int(token_id))
            token_logprobs.append(float(logprob))
        except (TypeError, ValueError):
            return None
    return token_ids, token_logprobs


def _extract_response_tokens(completion_id: str, choice: dict[str, Any]) -> tuple[list[int], list[float] | None]:
    """Extract response ids and logprobs without mixing unaligned sources."""
    response_ids = _coerce_int_list(choice.get("token_ids"))
    if response_ids is None:
        raise ValueError(f"completion {completion_id}: the response has no token_ids, or they are not integers")
    paired = _paired_tokens_from_logprobs_content(choice)

    if paired is not None:
        paired_ids, paired_logprobs = paired
        if paired_ids == response_ids:
            return response_ids, paired_logprobs
    return response_ids, None


def _extract_prompt_messages(request: dict[str, Any]) -> list[dict[str, Any]]:
    messages = request.get("messages")
    if not isinstance(messages, list):
        return []
    return [deepcopy(message) for message in messages if isinstance(message, dict)]


def _extract_tools(request: dict[str, Any]) -> list[dict[str, Any]] | None:
    tools = request.get("tools")
    if not isinstance(tools, list) or not tools:
        return None
    extracted = [deepcopy(tool) for tool in tools if isinstance(tool, dict)]
    return extracted or None


def build_trace_from_completion(completion: CompletionRecord) -> Trace:
    """Normalize one stored completion record into a trajectory trace."""

    request, response = completion.request, completion.response
    first_choice = response["choices"][0]
    response_message = first_choice.get("message")
    finish_reason = first_choice.get("finish_reason")

    response_ids, response_logprobs = _extract_response_tokens(completion.completion_id, first_choice)

    return Trace(
        prompt_ids=list(response["prompt_token_ids"]),
        response_ids=response_ids,
        loss_mask=[1] * len(response_ids),
        prompt_messages=_extract_prompt_messages(request),
        response_messages=[deepcopy(response_message)] if isinstance(response_message, dict) else [],
        tools=_extract_tools(request),
        finish_reason=str(finish_reason) if finish_reason is not None else None,
        response_logprobs=response_logprobs,
        media_paths=list(completion.media_paths),
    )


class RoutedExperts:
    """The rows of a trace's tokens, taken as a builder appends the tokens.

    With routing replay each completion holds the experts the engine chose for its positions, from where its
    prompt leaves the prompt of the completion it continues. ``rows`` ends as one array for the whole trace, or
    None when the session holds no rows for one of its tokens.
    """

    def __init__(self, completions: Iterable[CompletionRecord]) -> None:
        self._by_id = {completion.completion_id: completion for completion in completions}
        self._parts: list[np.ndarray] | None = []

    def take(self, completion: CompletionRecord, start: int, stop: int) -> None:
        """Append the rows of positions ``start`` to ``stop`` of the completion's prompt plus response."""
        if self._parts is None or stop <= start:
            return
        parts, lo, hi = [], start, stop
        while completion is not None and completion.routed_experts is not None:
            first = completion.routed_from
            parts.append(completion.routed_experts[max(lo - first, 0) : max(hi - first, 0)])
            if lo >= first:
                break
            # The positions before `first` hold the tokens of the completion this one continues.
            hi, completion = min(hi, first), self._by_id.get(completion.routed_parent)
        else:
            self._parts = None
            return
        if sum(map(len, parts)) != stop - start:
            self._parts = None
            return
        self._parts.extend(part for part in reversed(parts) if len(part))

    def last(self, completion: CompletionRecord | None = None, position: int = 0) -> None:
        """Append the row of a response's last token, which the engine does not return with the response.

        A later completion holds it at ``position`` of its prompt. Without one the row before is repeated:
        nothing follows the token in the trace, so nothing reads what its experts compute.
        """
        if self._parts is None:
            return
        if completion is not None:
            return self.take(completion, position, position + 1)
        if not self._parts:
            self._parts = None
            return
        self._parts.append(self._parts[-1][-1:])

    @property
    def rows(self) -> np.ndarray | None:
        return np.concatenate(self._parts) if self._parts else None
