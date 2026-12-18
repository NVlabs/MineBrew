# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""What a session records, the trajectory built from it, and the tables that pick its builder and evaluator."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from minebrew.runtime.models import RuntimeSpec


class StrategySpec(BaseModel):
    """The ``[builder]`` table: how a session's model calls become training traces."""

    model_config = ConfigDict(extra="forbid", use_attribute_docstrings=True)

    strategy: str
    """``per_request`` (one trace per model call), ``prefix_merging`` (calls that extend one conversation become one
    trace), ``prefix_merging_exclude_compaction`` (the same, leaving out the agent's own summarizing calls), or your
    own ``BaseTrajectoryBuilder`` as ``package.module:Class`` or ``path/file.py:Class``."""
    config: dict[str, Any] = Field(default_factory=dict)
    """Keyword arguments of the builder."""


class EvaluatorSettings(BaseModel):
    """How a session is scored. ``[evaluator]`` sets these for every task; a task may set its own, which win."""

    model_config = ConfigDict(extra="forbid", use_attribute_docstrings=True)

    strategy: str | None = None
    """``harbor`` (the task's own ``tests/test.sh``), ``command`` (one command that passes or fails),
    ``session_completed``, or your own ``BaseTrajectoryEvaluator`` as ``package.module:Class`` or
    ``path/file.py:Class``."""
    config: dict[str, Any] = Field(default_factory=dict)
    """Keyword arguments of the evaluator."""
    env: dict[str, str] = Field(default_factory=dict)
    """Environment of the commands the evaluator runs."""
    refresh_runtime: bool = False
    """Grade in a new sandbox of the task, not in the one the agent used."""


class EvaluatorSpec(EvaluatorSettings):
    """The ``[evaluator]`` table as one task sees it: how its sessions are scored."""

    strategy: str
    """Required here: a task with no evaluator cannot be scored."""
    runtime: RuntimeSpec | None = None
    """The sandbox ``refresh_runtime`` grades in, when it is not a copy of the agent's. A dataset reader sets it."""



class EvalResult(BaseModel):
    """Evaluator output: the gateway merges rewards into the trajectory."""

    outcome_reward: float | None = None
    trace_rewards: list[float | None] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)



class CompletionRecord(BaseModel):
    """One normalized upstream completion payload."""

    completion_id: str
    timestamp: str | None = None
    request: dict[str, Any] = Field(default_factory=dict)
    response: dict[str, Any] = Field(default_factory=dict)
    media_paths: list[str] = Field(default_factory=list)
    routed_experts: Any = None
    """With routing replay: the experts each layer chose, a uint8 array ``[positions, layers, experts]`` for the
    positions of prompt plus response from ``routed_from`` to the last sampled token, which has none."""
    routed_from: int = 0
    routed_parent: str | None = None
    """The earlier completion whose prompt this one extends. Its rows stand for the positions before
    ``routed_from``, where the two prompts hold the same tokens."""


class CompletionSession(BaseModel):
    """Builder-facing session payload with metadata and ordered completions."""

    session_id: str
    task_id: str | None = None
    model_requested: str | None = None
    model_used: str | None = None
    api_type: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    completions: list[CompletionRecord] = Field(default_factory=list)

    @model_validator(mode="after")
    def _sort_completions(self) -> "CompletionSession":
        self.completions = sorted(
            self.completions,
            key=lambda completion: (
                str(completion.timestamp or ""),
                completion.completion_id,
            ),
        )
        return self


class Trace(BaseModel):
    """One reconstructed completion interaction."""

    prompt_ids: list[int] = Field(default_factory=list)
    response_ids: list[int] = Field(default_factory=list)
    loss_mask: list[int] = Field(default_factory=list)
    prompt_messages: list[dict[str, Any]] = Field(default_factory=list)
    response_messages: list[dict[str, Any]] = Field(default_factory=list)
    tools: list[dict[str, Any]] | None = None
    finish_reason: str | None = None
    response_logprobs: list[float] | None = None
    reward: float | None = None
    media_paths: list[str] = Field(default_factory=list)
    routed_experts: Any = None
    """With routing replay: a uint8 array ``[tokens, layers, experts]``, the experts the engine chose for each
    token of prompt plus response. Not written to the saved session."""

    @field_validator("loss_mask")
    @classmethod
    def _validate_loss_mask_values(cls, value: list[int]) -> list[int]:
        normalized: list[int] = []
        for item in value:
            mask_value = int(item)
            if mask_value not in (0, 1):
                raise ValueError("loss_mask values must be 0 or 1")
            normalized.append(mask_value)
        return normalized

    @model_validator(mode="after")
    def _validate_response_lengths(self) -> "Trace":
        if len(self.loss_mask) != len(self.response_ids):
            raise ValueError("loss_mask length must match response_ids length")
        if (
            self.response_logprobs is not None
            and len(self.response_logprobs) != len(self.response_ids)
        ):
            raise ValueError("response_logprobs length must match response_ids length")
        if any(self.loss_mask) and self.response_logprobs is None:
            raise ValueError("trainable response tokens require aligned response_logprobs")
        return self


class Trajectory(BaseModel):
    """Structured trajectory reconstructed from session completion records."""

    status: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    traces: list[Trace] = Field(default_factory=list)
    error: str | None = None

    @field_validator("status")
    @classmethod
    def _validate_status(cls, value: str) -> str:
        allowed = {"COMPLETED", "TIMEOUT", "ERROR"}
        if value not in allowed:
            raise ValueError(f"status must be one of {sorted(allowed)}")
        return value
