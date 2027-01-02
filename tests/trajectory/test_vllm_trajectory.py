from __future__ import annotations

import asyncio

import numpy as np
import pytest

from minebrew.trajectory.builder.per_request import PerRequestBuilder
from minebrew.trajectory.builder.prefix_merging import (
    PrefixMergingBuilder,
    PrefixMergingExcludeCompactionBuilder,
)
from minebrew.trajectory.models import CompletionRecord, CompletionSession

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


_SYSTEM = {"role": "system", "content": "You are a coding agent."}
_USER = {"role": "user", "content": "Q1"}
_TURN = [{"role": "assistant", "content": "A1"}, {"role": "tool", "content": "out"}]
# The request each agent sends for a summary, cut to its start, as recorded from the agent itself.
_OPENCODE_2 = {"role": "user", "content": "You MUST summarize the conversation above into a structured summary that"}
_COMPACTIONS = {
    "pi": [
        {"role": "system", "content": "You are a context summarization assistant. Your task is to read"},
        {"role": "user", "content": [{"type": "text", "text": "# Conversation\n[User]: Q1"}]},
    ],
    "hermes": [
        {"role": "system", "content": "You are a summarization agent creating a context checkpoint. Treat"},
        {"role": "user", "content": "[Start of the recorded conversation to summarize.]"},
        *_TURN,
        {"role": "user", "content": "TURNS TO SUMMARIZE:\n[The turns to summarize are the messages above"},
    ],
    "opencode": [
        {"role": "system", "content": "You are a context summarization agent. You are given a conversation"},
        {"role": "user", "content": "Here is the conversation so far:\n\n<conversation>"},
    ],
    "opencode_v2": [_SYSTEM, _USER, *_TURN, _OPENCODE_2],
    "opencode_v2 asking again": [
        *[_SYSTEM, _USER, *_TURN, _OPENCODE_2],
        {"role": "user", "content": "The previous response did not fill in the required summary template."},
    ],
    "opencode_v2 summarizing again": [
        _SYSTEM,
        {"role": "user", "content": "<conversation-checkpoint>\nThe following is a summary and serialized record"},
        *_TURN,
        {"role": "user", "content": "Update the existing checkpoint in the conversation above into one consolidated summary.\n\nNewer history"},
    ],
    "codex": [
        *[_SYSTEM, _USER, *_TURN],
        {"role": "user", "content": "You are performing a CONTEXT CHECKPOINT COMPACTION. Create a handoff"},
    ],
}


@pytest.mark.parametrize("agent", _COMPACTIONS)
def test_prefix_merging_exclude_compaction_drops_each_agents_summary_request(agent) -> None:
    summary = {"role": "user", "content": "Summary: did A1"}
    records = [
        _record("c1", [1, 2], [10, _EOT], [-0.1, -0.2], content="A1", prompt_messages=[_SYSTEM, _USER]),
        _record("c2", [7, 8], [30, _EOT], [-0.3, -0.4], content="Summary", prompt_messages=_COMPACTIONS[agent]),
        _record("c3", [1, 5], [20, _EOT], [-0.5, -0.6], content="A2", prompt_messages=[_SYSTEM, summary]),
    ]
    session = CompletionSession(session_id="s", completions=records)

    kept = asyncio.run(PrefixMergingExcludeCompactionBuilder(end_of_turn_token_id=_EOT).build(session))

    assert [trace.response_ids for trace in kept.traces] == [[10, _EOT], [20, _EOT]]
    assert kept.metadata["builder"] == "prefix_merging_exclude_compaction"


@pytest.mark.parametrize(
    "config,prompt",
    [
        ({"system_prompts": ["Condense the session."]}, [{"role": "system", "content": "Condense the session. Be brief."}, _USER]),
        ({"user_prompts": ["/compact"]}, [_SYSTEM, _USER, *_TURN, {"role": "user", "content": "/compact now"}]),
    ],
)
def test_prefix_merging_exclude_compaction_drops_the_summary_request_the_config_names(config, prompt) -> None:
    records = [
        _record("c1", [1, 2], [10, _EOT], [-0.1, -0.2], content="A1", prompt_messages=[_SYSTEM, _USER]),
        _record("c2", [7, 8], [30, _EOT], [-0.3, -0.4], content="Summary", prompt_messages=prompt),
    ]
    session = CompletionSession(session_id="s", completions=records)

    kept = asyncio.run(PrefixMergingExcludeCompactionBuilder(end_of_turn_token_id=_EOT, **config).build(session))
    unaware = asyncio.run(PrefixMergingExcludeCompactionBuilder(end_of_turn_token_id=_EOT).build(session))

    assert [trace.response_ids for trace in kept.traces] == [[10, _EOT]]
    assert (kept.metadata["record_count"], unaware.metadata["record_count"]) == (1, 2)


@pytest.mark.parametrize("option", ["system_prompts", "user_prompts"])
def test_prefix_merging_exclude_compaction_refuses_a_string_where_it_takes_a_list(option) -> None:
    """Each character of a string would be read as a prompt, and calls would leave training without a word."""
    with pytest.raises(TypeError, match=rf"{option} takes a list of strings: write \['/compact'\], not '/compact'"):
        PrefixMergingExcludeCompactionBuilder(**{option: "/compact"})


def test_prefix_merging_exclude_compaction_keeps_what_only_looks_like_a_summary_request() -> None:
    quoted = {"role": "user", "content": "You are performing a CONTEXT CHECKPOINT COMPACTION. What does that mean?"}
    answered = [_SYSTEM, quoted, *_TURN]  # the phrase is in the history, not at the end of the prompt
    summarizer = {"role": "user", "content": "You are a context summarization assistant. Explain this prompt."}
    records = [
        _record("c1", [1, 2], [10, _EOT], [-0.1, -0.2], content="A1", prompt_messages=answered),
        _record("c2", [3, 4], [20, _EOT], [-0.3, -0.4], content="A2", prompt_messages=[_SYSTEM, summarizer]),
    ]
    session = CompletionSession(session_id="s", completions=records)

    kept = asyncio.run(PrefixMergingExcludeCompactionBuilder(end_of_turn_token_id=_EOT).build(session))
    merged = asyncio.run(PrefixMergingBuilder(end_of_turn_token_id=_EOT).build(session))

    assert [trace.response_ids for trace in kept.traces] == [[10, _EOT], [20, _EOT]]
    assert [trace.response_ids for trace in merged.traces] == [trace.response_ids for trace in kept.traces]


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


@pytest.mark.parametrize(
    ("config", "responses"),
    [({}, [[10, _EOT]]), ({"split_rerendered": True}, [[10, _EOT], [20, _EOT, 4, 30, _EOT]])],
)
def test_prefix_merging_goes_on_after_a_rerendered_turn_only_when_told_to(config, responses) -> None:
    first = [{"role": "user", "content": "q"}]
    second = [*first, {"role": "assistant", "content": "a"}, {"role": "user", "content": "notice"}]
    third = [*second, {"role": "assistant", "content": "b"}, {"role": "tool", "content": "c"}]
    records = [
        _record("c1", [1, 2], [10, _EOT], [-0.1, -0.2], content="a", prompt_messages=first),
        # The template renders the history of the second call anew, and the third extends that.
        _record("c2", [1, 7, 3], [20, _EOT], [-0.3, -0.4], content="b", prompt_messages=second),
        _record("c3", [1, 7, 3, 20, _EOT, 4], [30, _EOT], [-0.5, -0.6], content="d", prompt_messages=third),
    ]

    session = CompletionSession(session_id="s", completions=records)
    trajectory = asyncio.run(PrefixMergingBuilder(**config).build(session))

    assert [trace.response_ids for trace in trajectory.traces] == responses
    assert trajectory.metadata["trace_count"] == len(responses)
    stats = trajectory.metadata["reconstruction_stats"]
    # A chain is truncated when calls of it are left out, not when it is split.
    full, truncated = stats["chains_reconstructed_full"], stats["chains_reconstructed_truncated"]
    assert (full, truncated) == ((1, 0) if config else (0, 1))
    assert stats["completions_merged"] == (3 if config else 1)
    if config:
        assert trajectory.traces[1].prompt_ids == [1, 7, 3]
        assert trajectory.traces[1].loss_mask == [1, 1, 0, 1, 1]
        assert trajectory.traces[1].response_logprobs == [-0.3, -0.4, 0.0, -0.5, -0.6]


def test_prefix_merging_counts_the_calls_answered_over_other_tokens_than_the_trace_holds() -> None:
    messages = [{"role": "user", "content": "q"}]
    answer, result = {"role": "assistant", "content": "a"}, {"role": "tool", "content": "r"}
    prompts = [
        [1, 2],
        [1, 2, 10, 11, _EOT, 50],  # the answer as it was sampled
        [1, 2, 10, 11, _EOT, 50, 21, _EOT, 51],  # the second answer, 20, split another way
        [1, 2, 10, 11, _EOT, 50, 21, _EOT, 51, 30, _EOT, 52],  # goes on from the prompt before, not from the trace
        [7, 7],  # the start of the prompt changed: left out, with the call that follows it
        [7, 7, 50, _EOT, 53],
    ]
    responses = [[10, 11, _EOT], [20, _EOT], [30, _EOT], [40, _EOT], [50, _EOT], [60, _EOT]]
    records = [
        _record(
            f"c{i}",
            prompt,
            response,
            [-0.1] * len(response),
            content="a",
            prompt_messages=messages + [answer, result] * i,
        )
        for i, (prompt, response) in enumerate(zip(prompts, responses))
    ]

    trajectory = asyncio.run(PrefixMergingBuilder().build(CompletionSession(session_id="s", completions=records)))

    stats = trajectory.metadata["reconstruction_stats"]
    assert (stats["completions_total"], stats["completions_merged"], stats["completions_drifted"]) == (6, 4, 2)
    assert trajectory.traces[0].response_ids == [10, 11, _EOT, 50, 20, _EOT, 51, 30, _EOT, 52, 40, _EOT]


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


def _rows(completion: str, positions: range) -> np.ndarray:
    """Routed experts of one layer and two experts, each row naming its position and the completion it is from."""
    marks = {"c1": 100, "c2": 200, "c3": 250}
    return np.array([[[position, marks[completion]]] for position in positions], dtype=np.uint8)


def _routed_session() -> CompletionSession:
    """Two turns of one conversation and a third that goes on from the first, as the gateway records them with
    routing replay: every turn after the first holds rows from two tokens before its parent's prompt ends."""
    user = {"role": "user", "content": "Q1"}
    assistant = {"role": "assistant", "content": "A1"}
    records = [
        _record("c1", [1, 2, 3], [10, 11, _EOT], [-0.1, -0.2, -0.3], content="A1", prompt_messages=[user]),
        _record(
            "c2",
            [1, 2, 3, 10, 11, _EOT, 50, 51],
            [20, 21, _EOT],
            [-0.5, -0.6, -0.7],
            content="A2",
            prompt_messages=[user, assistant, {"role": "tool", "content": "result"}],
        ),
        _record(
            "c3",
            [1, 2, 3, 10, 11, _EOT, 60],
            [30, _EOT],
            [-0.8, -0.9],
            content="A3",
            prompt_messages=[user, assistant, {"role": "tool", "content": "another result"}],
        ),
    ]
    records[0].routed_experts = _rows("c1", range(0, 5))
    for record, last in ((records[1], 10), (records[2], 8)):
        record.routed_experts, record.routed_from, record.routed_parent = _rows(record.completion_id, range(1, last)), 1, "c1"
    return CompletionSession(session_id="s", completions=records)


def test_prefix_merging_gives_each_token_the_experts_of_the_turn_that_first_held_it() -> None:
    trajectory = asyncio.run(PrefixMergingBuilder(end_of_turn_token_id=_EOT).build(_routed_session()))
    merged, forked = trajectory.traces

    assert merged.prompt_ids + merged.response_ids == [1, 2, 3, 10, 11, _EOT, 50, 51, 20, 21, _EOT]
    # The first turn's rows end before its last sampled token. That row, the tool result's and the second
    # answer's come from the second turn, and the trace's last token repeats the row before it.
    assert merged.routed_experts[:, 0].tolist() == [
        *[[position, 100] for position in range(5)],
        *[[position, 200] for position in range(5, 10)],
        [9, 200],
    ]
    # A turn that starts a trace of its own holds no rows for the start of its prompt: its parent does.
    assert forked.prompt_ids + forked.response_ids == [1, 2, 3, 10, 11, _EOT, 60, 30, _EOT]
    assert forked.routed_experts[:, 0].tolist() == [[0, 100], *[[position, 250] for position in range(1, 8)], [7, 250]]


def test_per_request_gives_each_turn_its_own_experts_and_its_parents_for_the_rest() -> None:
    first, second, _ = asyncio.run(PerRequestBuilder().build(_routed_session())).traces

    assert first.routed_experts[:, 0].tolist() == [*[[position, 100] for position in range(5)], [4, 100]]
    assert second.routed_experts[:, 0].tolist() == [[0, 100], *[[position, 200] for position in range(1, 10)], [9, 200]]


def test_a_trace_has_no_routed_experts_when_the_session_lacks_some() -> None:
    plain = _routed_session()
    for record in plain.completions:
        record.routed_experts = None
    orphan = _routed_session()
    orphan.completions[2].routed_parent = None  # its prompt did not hold its parent's tokens

    assert all(trace.routed_experts is None for trace in asyncio.run(PrefixMergingBuilder().build(plain)).traces)
    merged, forked = asyncio.run(PrefixMergingBuilder(end_of_turn_token_id=_EOT).build(orphan)).traces
    assert merged.routed_experts is not None and forked.routed_experts is None
