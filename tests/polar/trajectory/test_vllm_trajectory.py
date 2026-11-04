from __future__ import annotations

import asyncio

import pytest

from polar.trajectory.builder.per_request import PerRequestBuilder
from polar.trajectory.builder.prefix_merging import PrefixMergingBuilder, PrefixMergingExcludeCompactionPiBuilder
from polar.trajectory.models import CompletionRecord, CompletionSession

_EOT = 99


def _record(
    completion_id: str,
    prompt_ids: list[int],
    response_ids: list[int],
    logprobs: list[float] | None,
    *,
    content: str,
    prompt_messages: list[dict],
    reasoning: str | None = None,
    media_paths: list[str] | None = None,
) -> CompletionRecord:
    message = {"role": "assistant", "content": content}
    if reasoning is not None:
        message["reasoning_content"] = reasoning
    choice = {
        "token_ids": response_ids,
        "message": message,
        "finish_reason": "stop",
    }
    if logprobs is not None:
        choice["logprobs"] = {
            "content": [
                {"token_id": token_id, "logprob": logprob} for token_id, logprob in zip(response_ids, logprobs)
            ]
        }
    return CompletionRecord(
        completion_id=completion_id,
        request={"messages": prompt_messages},
        response={"prompt_token_ids": prompt_ids, "choices": [choice]},
        media_paths=media_paths or [],
    )


def test_per_request_builder_preserves_vllm_training_fields() -> None:
    record = _record(
        "c1",
        [1, 2, 3],
        [10, 11, 12],
        [-0.1, -0.2, -0.3],
        content="4",
        reasoning="thinking",
        prompt_messages=[{"role": "user", "content": "2+2?"}],
        media_paths=["/run/image.png"],
    )

    trajectory = asyncio.run(PerRequestBuilder().build(CompletionSession(session_id="s", completions=[record])))
    trace = trajectory.traces[0]

    assert trace.prompt_ids == [1, 2, 3]
    assert trace.response_ids == [10, 11, 12]
    assert trace.loss_mask == [1, 1, 1]
    assert trace.response_logprobs == [-0.1, -0.2, -0.3]
    assert trace.response_messages[0]["reasoning_content"] == "thinking"
    assert trace.media_paths == ["/run/image.png"]


def test_prefix_merging_preserves_interstitial_tokens_and_logprobs() -> None:
    user = {"role": "user", "content": "Q1"}
    assistant = {"role": "assistant", "content": "A1"}
    tool = {"role": "tool", "content": "result"}
    records = [
        _record(
            "c1",
            [1, 2, 3],
            [10, 11, _EOT],
            [-0.1, -0.2, -0.3],
            content="A1",
            prompt_messages=[user],
        ),
        _record(
            "c2",
            [1, 2, 3, 10, 11, _EOT, 50, 51],
            [20, 21, _EOT],
            [-0.5, -0.6, -0.7],
            content="A2",
            prompt_messages=[user, assistant, tool],
        ),
    ]

    trajectory = asyncio.run(
        PrefixMergingBuilder(end_of_turn_token_id=_EOT).build(CompletionSession(session_id="s", completions=records))
    )
    trace = trajectory.traces[0]

    assert trace.response_ids == [10, 11, _EOT, 50, 51, 20, 21, _EOT]
    assert trace.loss_mask == [1, 1, 1, 0, 0, 1, 1, 1]
    assert trace.response_logprobs == [-0.1, -0.2, -0.3, 0.0, 0.0, -0.5, -0.6, -0.7]


def test_prefix_merging_exclude_compaction_pi_drops_compaction_requests() -> None:
    system = {"role": "system", "content": "You are a coding agent."}
    user = {"role": "user", "content": "Q1"}
    summarizer = {"role": "system", "content": "You are a context summarization assistant. Summarize."}
    summary = {"role": "user", "content": "Summary: did A1"}
    records = [
        _record("c1", [1, 2], [10, _EOT], [-0.1, -0.2], content="A1", prompt_messages=[system, user]),
        _record("c2", [7, 8], [30, _EOT], [-0.3, -0.4], content="Summary", prompt_messages=[summarizer, user]),
        _record("c3", [1, 5], [20, _EOT], [-0.5, -0.6], content="A2", prompt_messages=[system, summary]),
    ]
    session = CompletionSession(session_id="s", completions=records)

    kept = asyncio.run(PrefixMergingExcludeCompactionPiBuilder(end_of_turn_token_id=_EOT).build(session))
    merged = asyncio.run(PrefixMergingBuilder(end_of_turn_token_id=_EOT).build(session))

    assert [trace.response_ids for trace in kept.traces] == [[10, _EOT], [20, _EOT]]
    assert kept.metadata["builder"] == "prefix_merging_exclude_compaction_pi"
    assert len(merged.traces) == 3


def test_prefix_merging_tolerates_retokenized_final_prompt_token() -> None:
    user = {"role": "user", "content": "Q1"}
    records = [
        _record(
            "c1",
            [1, 2, 198],
            [10, _EOT],
            [-0.1, -0.2],
            content="A1",
            prompt_messages=[user],
        ),
        _record(
            "c2",
            [1, 2, 271, 10, _EOT, 50],
            [20, _EOT],
            [-0.3, -0.4],
            content="A2",
            prompt_messages=[
                user,
                {"role": "assistant", "content": "A1"},
                {"role": "tool", "content": "result"},
            ],
        ),
    ]

    trajectory = asyncio.run(
        PrefixMergingBuilder(end_of_turn_token_id=_EOT).build(
            CompletionSession(session_id="s", completions=records)
        )
    )

    assert trajectory.metadata["trace_count"] == 1
    assert trajectory.metadata["reconstruction_stats"]["completions_merged"] == 2
    assert trajectory.traces[0].response_ids == [10, _EOT, 50, 20, _EOT]


def test_prefix_merging_keeps_media_with_merged_tokens() -> None:
    records = [
        _record(
            "c1",
            [1, 2],
            [10, _EOT],
            [-0.1, -0.2],
            content="A1",
            prompt_messages=[{"role": "user", "content": "Q1"}],
            media_paths=["first.png"],
        ),
        _record(
            "c2",
            [1, 2, 10, _EOT, 50],
            [20, _EOT],
            [-0.3, -0.4],
            content="A2",
            prompt_messages=[
                {"role": "user", "content": "Q1"},
                {"role": "assistant", "content": "A1"},
                {"role": "tool", "content": "result"},
            ],
            media_paths=["first.png", "second.png"],
        ),
    ]

    trajectory = asyncio.run(
        PrefixMergingBuilder(end_of_turn_token_id=_EOT).build(CompletionSession(session_id="s", completions=records))
    )
    trace = trajectory.traces[0]

    assert trace.prompt_ids + trace.response_ids == [1, 2, 10, _EOT, 50, 20, _EOT]
    assert trace.media_paths == ["first.png", "second.png"]


def test_prefix_merging_rejects_incomplete_trainable_logprobs() -> None:
    user = {"role": "user", "content": "Q1"}
    records = [
        _record(
            "c1",
            [1, 2, 3],
            [10, 11, _EOT],
            [-0.1, -0.2, -0.3],
            content="A1",
            prompt_messages=[user],
        ),
        _record(
            "c2",
            [1, 2, 3, 10, 11, _EOT, 50, 51],
            [20, 21, _EOT],
            None,
            content="A2",
            prompt_messages=[
                user,
                {"role": "assistant", "content": "A1"},
                {"role": "tool", "content": "result"},
            ],
        ),
    ]

    with pytest.raises(ValueError, match="trainable response tokens require aligned response_logprobs"):
        asyncio.run(
            PrefixMergingBuilder(end_of_turn_token_id=_EOT).build(
                CompletionSession(session_id="s", completions=records)
            )
        )
