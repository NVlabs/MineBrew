# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Training samples from a finished session, made by the gateway that ran it."""

from __future__ import annotations

from functools import cached_property

import torch

from minebrew.task import SessionOutcome, SessionResult, SessionStatus
from minebrew.trainer.algorithm.experience import Experience
from minebrew.trainer.utils.logging_utils import init_logger
from minebrew.trainer.utils.utils import get_tokenizer
from minebrew.trainer.utils.vlm_utils import load_images, media_token_ids
from minebrew.trajectory.models import Trace

logger = init_logger(__name__)


class SampleMaker:
    """Turn a session's traces into samples whose tensors stay in the object store of the node it ran on.

    The trainer groups and balances samples by their light fields. Only the GPU that trains on a sample fetches its
    tensors, straight from that node, so a batch never passes through one process.
    """

    def __init__(
        self,
        model: str,
        *,
        max_len: int,
        train_max_len: int | None,
        routing_replay: bool,
        language_model_only: bool,
        use_fast_tokenizer: bool,
    ) -> None:
        self._model = model
        self._max_len = max_len
        # A trajectory is one indivisible microbatch, so its backward can overflow GPU memory at long context on few
        # CP ranks. train_max_len caps the trained length; the rollout itself still ran at the full data.max_len.
        self._train_max_len = min(max_len, train_max_len or max_len)
        self._routing_replay = routing_replay
        self._language_model_only = language_model_only
        self._use_fast_tokenizer = use_fast_tokenizer

    @cached_property
    def tokenizer(self):
        return get_tokenizer(
            self._model, None, use_fast=self._use_fast_tokenizer, language_model_only=self._language_model_only
        )

    def __call__(self, session: SessionResult, instruction: str) -> SessionOutcome:
        outcome = SessionOutcome.of(session)
        info = self._session_info(session)
        for trace in session.trajectory.traces:
            sample = self._sample(trace, info)
            if isinstance(sample, str):
                outcome.dropped.append(sample)
                continue
            sample.prompts = [instruction]
            sample.group_ids, sample.rollout_ids = [session.task_id], [session.session_id]
            outcome.samples.append(sample.offload())
        # A sandbox refused at INIT or an agent cut off from its gateway leaves no traces; count it, or it
        # shows up only as an incomplete group.
        if not session.trajectory.traces:
            outcome.dropped.append(f"no_traces_{session.status.lower()}")
        return outcome

    @staticmethod
    def _session_info(session: SessionResult) -> dict[str, torch.Tensor]:
        """What the step metrics report of a session. Each of its samples carries it."""
        evaluation = session.trajectory.metadata.get("evaluation", {})
        turns = sum(
            message.get("role") == "assistant"
            for trace in session.trajectory.traces
            for message in trace.response_messages
        )
        info = {f"evaluation/{name}": float(value) for name, value in evaluation.get("metrics", {}).items()}
        if evaluation.get("outcome_reward") is not None:
            info["evaluation/outcome_reward"] = float(evaluation["outcome_reward"])
        info |= {f"session/{name}": value for name, value in session.timing.model_dump().items()}
        info["session/turns"] = turns
        # Fraction of trained rows that came from sessions which hit the session budget
        # (still graded on their final state unless --rollout.drop_timeouts), for the step metrics.
        info["session/timeout"] = float(session.status == SessionStatus.TIMEOUT)
        return {name: torch.tensor([value]) for name, value in info.items()}

    def _sample(self, trace: Trace, session_info: dict[str, torch.Tensor]) -> Experience | str:
        """The sample of one trace, or why it cannot be trained on."""
        if not trace.prompt_ids:
            return "empty_prompt_tokens"
        full_sequence_ids = trace.prompt_ids + trace.response_ids
        sequence_ids = full_sequence_ids[: self._train_max_len]
        token_mask = ([0] * len(trace.prompt_ids) + trace.loss_mask)[: self._train_max_len]
        logprobs = ([0.0] * len(trace.prompt_ids) + (trace.response_logprobs or []))[: self._train_max_len]

        if trace.media_paths and len(full_sequence_ids) > self._max_len:
            media_ids = media_token_ids(self.tokenizer)
            if not media_ids:
                return "vlm_media_unresolved"
            if any(token in media_ids for token in full_sequence_ids[self._max_len :]):
                return "vlm_truncation"
        if not any(token_mask):
            return "no_action_tokens"
        if trace.reward is None:
            return "missing_reward"
        routed_experts = None
        if self._routing_replay:
            # One row a token. A builder that fills none, or a session that lost some, cannot be replayed.
            if trace.routed_experts is None or len(trace.routed_experts) != len(full_sequence_ids):
                return "no_routed_experts"
            rows = torch.from_numpy(trace.routed_experts[: self._train_max_len])
            routed_experts = rows.permute(1, 2, 0).contiguous().unsqueeze(0)

        mm_train_inputs, image_tokens = None, 0
        if trace.media_paths:
            media = self._media(trace.media_paths, sequence_ids)
            if isinstance(media, str):
                return media
            mm_train_inputs, image_tokens = media
        # A trajectory with no image can still hold the placeholder token: the text a tool returned
        # spells it, or the model sampled it. The trainer has no pixels to put there and stops the run.
        elif not media_token_ids(self.tokenizer).isdisjoint(sequence_ids):
            return "vlm_media_misaligned"

        return Experience(
            sequences=torch.tensor([sequence_ids], dtype=torch.long),
            attention_mask=torch.ones((1, len(sequence_ids)), dtype=torch.long),
            action_mask=torch.tensor([token_mask[1:]], dtype=torch.bool),
            rollout_log_probs=torch.tensor([logprobs[1:]]),
            routed_experts=routed_experts,
            mm_train_inputs=[mm_train_inputs],
            rewards=torch.tensor([float(trace.reward)]),
            scores=torch.tensor([float(trace.reward)]),
            response_length=torch.tensor([sum(token_mask)]),
            truncated=torch.tensor([trace.finish_reason == "length" or len(full_sequence_ids) > self._max_len]),
            total_length=torch.tensor([len(sequence_ids)]),
            # Every sample has the same fields. The trainer reduces each one across the DP ranks in a
            # collective of its own: a rank whose sample has a field the others lack waits for them forever.
            info={
                "reward": torch.tensor([float(trace.reward)]),
                "score": torch.tensor([float(trace.reward)]),
                "response_clip_ratio": torch.tensor([len(sequence_ids) >= self._train_max_len]),
                # Prompt plus every turn as rolled out, before the train-side --data.train_max_len cut.
                "context_length": torch.tensor([len(full_sequence_ids)]),
                "image_tokens": torch.tensor([image_tokens]),
                **session_info,
            },
        )

    def _media(self, media_paths: list[str], sequence_ids: list[int]) -> tuple[dict, int] | str:
        """The processed images of a trace and how many tokens stand for them, or why they do not fit its tokens."""
        images = load_images(media_paths)
        image_processor = getattr(self.tokenizer, "image_processor", None)
        if len(images) != len(media_paths):
            return "vlm_media_unreadable"
        if image_processor is None:
            return "vlm_processor_missing"
        try:
            inputs = dict(image_processor(images=images, return_tensors="pt"))
        except Exception:
            logger.exception("Failed to build VLM training inputs from rollout media")
            return "vlm_processing_failed"

        media_ids = media_token_ids(self.tokenizer)
        image_tokens = sum(token in media_ids for token in sequence_ids)
        if media_ids:
            media_runs = sum(
                token in media_ids and (index == 0 or sequence_ids[index - 1] not in media_ids)
                for index, token in enumerate(sequence_ids)
            )
            if media_runs != len(media_paths):
                return "vlm_media_misaligned"
            image_grid = inputs.get("image_grid_thw")
            if image_grid is not None:
                image_grid = torch.as_tensor(image_grid).reshape(-1, 3).long()
                merge_size = int(getattr(image_processor, "merge_size", 1) or 1)
                if image_tokens != int((image_grid.prod(dim=-1) // merge_size**2).sum()):
                    return "vlm_media_misaligned"
        return inputs, image_tokens
