# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Merge calls that extend the same conversation into one training trace.

Group by message prefix because a chat template can retokenize the last prompt token.
Keep the sampled token IDs and log-probabilities for assistant turns. Copy tool results,
user turns and template tokens from the next prompt, masking them out of the loss.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from copy import deepcopy
from typing import Any

from minebrew.trajectory.builder.base import BaseTrajectoryBuilder
from minebrew.trajectory.builder.record_utils import RoutedExperts, build_trace_from_completion
from minebrew.trajectory.models import CompletionRecord, CompletionSession, Trace, Trajectory

logger = logging.getLogger(__name__)

# finish_reasons where the model emitted the natural end-of-turn token itself.
_NATURAL_STOP_REASONS = frozenset({"stop", "tool_calls"})
# How an agent asks the policy to summarize the conversation so far, as the gateway records the request.
# pi, Hermes and OpenCode 1 hand the conversation to a summarizer under a system prompt of its own.
_COMPACTION_SYSTEM_PROMPTS = (
    "You are a context summarization assistant.",  # pi
    "You are a summarization agent creating a context checkpoint.",  # Hermes
    "You are a context summarization agent.",  # OpenCode 1
)
# OpenCode 2 and Codex keep their system prompt and end the conversation with the instruction as a user turn.
_COMPACTION_USER_PROMPTS = (
    "You MUST summarize the conversation above into a structured summary",  # OpenCode 2
    "Update the existing checkpoint in the conversation above into one consolidated summary",  # its later ones
    "You are performing a CONTEXT CHECKPOINT COMPACTION.",  # Codex
)


class PrefixMergingBuilder(BaseTrajectoryBuilder):
    """Split consecutive turns at ``end_of_turn_token_id`` (e.g. ChatML's ``<|im_end|>``).

    By default, infer it from the final token of the first naturally stopped completion.

    A chat template may render earlier turns anew: Qwen3.5's drops their thinking once a user turn follows. The
    calls from there on extend the messages of the trace and not its tokens. They are left out of training, or
    with ``split_rerendered`` go on as a trace of their own.
    """

    name = "prefix_merging"

    def __init__(self, *, end_of_turn_token_id: int | None = None, split_rerendered: bool = False) -> None:
        self._configured_eot_id = end_of_turn_token_id
        self._split_rerendered = split_rerendered

    async def build(self, session: CompletionSession) -> Trajectory:
        if not session.completions:
            return Trajectory(
                status="ERROR",
                metadata={
                    "builder": self.name,
                    "session_id": session.session_id,
                    "task_metadata": dict(session.metadata),
                    "record_count": 0,
                },
                traces=[],
                error="no completions",
            )

        chains: list[list[CompletionRecord]] = []
        chain_tips: list[list[dict[str, Any]]] = []

        for completion in session.completions:
            prompt_messages = build_trace_from_completion(completion).prompt_messages
            chain_idx = self._find_extendable_chain(prompt_messages, chain_tips)
            if chain_idx is None:
                chain_idx = len(chains)
                chains.append([])
                chain_tips.append([])
            chains[chain_idx].append(completion)
            chain_tips[chain_idx] = prompt_messages

        stats: dict[str, int] = {
            "chains_total": len(chains),
            "chains_reconstructed_full": 0,
            "chains_reconstructed_truncated": 0,
            "completions_total": len(session.completions),
            "completions_merged": 0,
        }
        final_traces = []
        for chain in chains:
            while chain:
                trace, kept = self._finalize_chain(chain, stats, session.completions)
                final_traces.append(trace)
                chain = chain[kept:]
                if not self._split_rerendered:
                    break
            stats["chains_reconstructed_truncated" if chain else "chains_reconstructed_full"] += 1

        return Trajectory(
            status="COMPLETED",
            metadata={
                "builder": self.name,
                "session_id": session.session_id,
                "task_id": session.task_id,
                "api_type": session.api_type,
                "model_requested": session.model_requested,
                "model_used": session.model_used,
                "record_count": len(session.completions),
                "task_metadata": dict(session.metadata),
                "trace_count": len(final_traces),
                "reconstruction_stats": stats,
            },
            traces=final_traces,
        )

    def _finalize_chain(
        self,
        chain: list[CompletionRecord],
        stats: dict[str, int],
        completions: list[CompletionRecord],
    ) -> tuple[Trace, int]:
        """One trace of the calls at the start of ``chain`` whose tokens extend each other, and how many those are."""
        # The first prompt is fixed context, even if it includes prior assistant or tool turns.
        first_trace = build_trace_from_completion(chain[0])
        eot_id = self._resolve_eot_id(chain)

        prompt_ids = list(first_trace.prompt_ids)
        stream_ids: list[int] = list(prompt_ids)
        response_slots: list[float | None] = []
        loss_mask: list[int] = []
        response_messages: list[dict[str, Any]] = []

        # Track the canonical prompt_ids of the most recently merged
        # completion, used for the canonical-vs-canonical prefix check.
        prev_prompt_ids: list[int] = list(first_trace.prompt_ids)
        prev_raw_response: list[int] = list(first_trace.response_ids)

        # Running count of messages consumed = prompt_messages + all response_messages emitted.
        msg_acc = len(first_trace.prompt_messages)

        self._append_response_tokens(first_trace, stream_ids, response_slots, loss_mask)
        response_messages.extend(deepcopy(m) for m in first_trace.response_messages)
        msg_acc += len(first_trace.response_messages)
        kept = 1
        # With routing replay, the experts the engine chose for each token of the stream. A sampled token keeps
        # the row of the completion that sampled it, an interstitial the row of the prompt that first held it.
        routed = RoutedExperts(completions)
        routed.take(chain[0], 0, len(stream_ids) - 1)

        for i in range(1, len(chain)):
            Ci_trace = build_trace_from_completion(chain[i])
            Ci_prompt_ids = list(Ci_trace.prompt_ids)

            # Appending a response can retokenize the final prompt token at its
            # boundary (for example "\n" + "\n" becoming one "\n\n" token).
            prefix_len = len(prev_prompt_ids)
            if Ci_prompt_ids[:prefix_len] != prev_prompt_ids:
                prefix_len -= 1
            if prefix_len <= 0 or Ci_prompt_ids[:prefix_len] != prev_prompt_ids[:prefix_len]:
                logger.debug(
                    "prefix_merging: canonical prefix break at step %d/%d",
                    i,
                    len(chain),
                )
                break

            # canonical_tail = canonical tokens for [prev assistant msg + new interstitials].
            canonical_tail = Ci_prompt_ids[prefix_len:]
            interstitial = self._slice_interstitial(
                canonical_tail=canonical_tail,
                prev_raw_response=prev_raw_response,
                eot_id=eot_id,
            )
            if interstitial is None:
                logger.debug(
                    "prefix_merging: interstitial split failed at step %d/%d (eot_id=%r, tail_len=%d)",
                    i,
                    len(chain),
                    eot_id,
                    len(canonical_tail),
                )
                break

            # The interstitial ends the prompt. The token before it is the canonical copy of the previous
            # response's last token, whose row the previous completion does not hold.
            first = len(Ci_prompt_ids) - len(interstitial)
            if first and Ci_prompt_ids[first - 1] == prev_raw_response[-1]:
                routed.last(chain[i], first - 1)
            else:
                routed.last()
            routed.take(chain[i], first, len(Ci_prompt_ids) + len(Ci_trace.response_ids) - 1)

            if interstitial:
                stream_ids.extend(interstitial)
                response_slots.extend([None] * len(interstitial))
                loss_mask.extend([0] * len(interstitial))

            if len(Ci_trace.prompt_messages) > msg_acc:
                interstitial_msgs = Ci_trace.prompt_messages[msg_acc:]
                response_messages.extend(deepcopy(m) for m in interstitial_msgs)
                msg_acc += len(interstitial_msgs)

            self._append_response_tokens(Ci_trace, stream_ids, response_slots, loss_mask)
            response_messages.extend(deepcopy(m) for m in Ci_trace.response_messages)
            msg_acc += len(Ci_trace.response_messages)

            prev_prompt_ids = Ci_prompt_ids
            prev_raw_response = list(Ci_trace.response_ids)
            kept += 1

        stats["completions_merged"] += kept

        routed.last()
        response_ids = stream_ids[len(prompt_ids) :]
        response_logprobs = self._finalize_logprobs(response_slots)
        last_kept_trace = build_trace_from_completion(chain[kept - 1])

        trace = Trace(
            prompt_ids=prompt_ids,
            response_ids=response_ids,
            loss_mask=loss_mask,
            prompt_messages=[deepcopy(m) for m in first_trace.prompt_messages],
            response_messages=response_messages,
            tools=deepcopy(first_trace.tools),
            finish_reason=last_kept_trace.finish_reason,
            response_logprobs=response_logprobs,
            media_paths=list(last_kept_trace.media_paths),
            routed_experts=routed.rows,
        )
        return trace, kept

    def _resolve_eot_id(self, chain: list[CompletionRecord]) -> int | None:
        """Use the configured boundary or the first naturally sampled end-of-turn token."""
        if self._configured_eot_id is not None:
            return self._configured_eot_id
        for completion in chain:
            trace = build_trace_from_completion(completion)
            if trace.finish_reason in _NATURAL_STOP_REASONS and trace.response_ids:
                return trace.response_ids[-1]
        return None

    @staticmethod
    def _slice_interstitial(
        *,
        canonical_tail: list[int],
        prev_raw_response: list[int],
        eot_id: int | None,
    ) -> list[int] | None:
        """Take tool and user tokens after the previous response in the next prompt.

        Include the boundary only if truncation removed it from the sampled response.
        An unknown or missing boundary breaks the chain.
        """
        if eot_id is None:
            return None
        try:
            k = canonical_tail.index(eot_id)
        except ValueError:
            return None
        if prev_raw_response and prev_raw_response[-1] == eot_id:
            return canonical_tail[k + 1 :]
        return canonical_tail[k:]

    @staticmethod
    def _append_response_tokens(
        trace: Trace,
        stream_ids: list[int],
        response_slots: list[float | None],
        loss_mask: list[int],
    ) -> None:
        """Append a completion's response_ids and parallel logprob slots."""
        stream_ids.extend(trace.response_ids)
        loss_mask.extend(trace.loss_mask)
        response_slots.extend(trace.response_logprobs or [])

    @staticmethod
    def _finalize_logprobs(slots: list[float | None]) -> list[float] | None:
        if not any(slot is not None for slot in slots):
            return None
        # Interstitial slots (tool results, chat glue) get 0.0; loss_mask=0
        # makes the trainer ignore them.
        return [slot if slot is not None else 0.0 for slot in slots]

    @staticmethod
    def _find_extendable_chain(
        prompt_messages: list[dict[str, Any]],
        chain_tips: list[list[dict[str, Any]]],
    ) -> int | None:
        """Return the open chain this completion append-extends, else None.

        A completion continues a chain iff its prompt messages begin with that
        chain's prior prompt messages. On overlap the longest matching tip wins.
        """
        best_idx: int | None = None
        best_len = -1
        for idx, tip in enumerate(chain_tips):
            n = len(tip)
            if n > best_len and 0 < n <= len(prompt_messages) and prompt_messages[:n] == tip:
                best_idx, best_len = idx, n
        return best_idx


class PrefixMergingExcludeCompactionBuilder(PrefixMergingBuilder):
    """Prefix merging without the agent's context-compaction requests.

    An agent compacts a long session by asking the policy to summarize the conversation so far. That summary is
    context bookkeeping rather than an action on the task, so those completions are dropped before chaining;
    the summary still reaches training as prompt context. The requests of pi, Hermes, OpenCode 1 and 2, and
    Codex are recognized. For another agent, give the builder how its requests begin: ``system_prompts`` for one
    that summarizes under a system prompt of its own, ``user_prompts`` for one that ends the conversation with the
    instruction. Without that its summaries are kept as ordinary turns.
    """

    name = "prefix_merging_exclude_compaction"

    def __init__(self, *, system_prompts: Sequence[str] = (), user_prompts: Sequence[str] = (), **config: Any) -> None:
        super().__init__(**config)
        for option, prompts in (("system_prompts", system_prompts), ("user_prompts", user_prompts)):
            if isinstance(prompts, str):  # each of its characters would be read as a prompt
                wanted = [prompts] if prompts else []  # an empty prompt would match every request
                raise TypeError(f"{option} takes a list of strings: write {wanted}, not {prompts!r}")
        self._system_prompts = (*_COMPACTION_SYSTEM_PROMPTS, *system_prompts)
        self._user_prompts = (*_COMPACTION_USER_PROMPTS, *user_prompts)

    async def build(self, session: CompletionSession) -> Trajectory:
        completions = [completion for completion in session.completions if not self._is_compaction(completion)]
        return await super().build(session.model_copy(update={"completions": completions}))

    def _is_compaction(self, completion: CompletionRecord) -> bool:
        messages = build_trace_from_completion(completion).prompt_messages
        if not messages:
            return False
        if messages[0].get("role") == "system" and _text(messages[0]).startswith(self._system_prompts):
            return True
        # The user turns that end the prompt: OpenCode 2 follows a summary it cannot parse with a turn that asks again.
        for message in reversed(messages):
            if message.get("role") != "user":
                return False
            if _text(message).startswith(self._user_prompts):
                return True
        return False


def _text(message: dict[str, Any]) -> str:
    """A message's text, whether its content is a string or a list of parts."""
    content = message.get("content")
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return str(content or "")
