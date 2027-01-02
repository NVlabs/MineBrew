# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Task and result models shared by the trainer and the gateways."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Annotated, Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from minebrew.harness.models import AgentSpec
from minebrew.runtime.models import RuntimeSpec
from minebrew.trajectory.models import EvaluatorSpec, StrategySpec, Trajectory


class SessionStatus(StrEnum):
    """How a rollout session ended."""

    COMPLETED = "COMPLETED"
    ERROR = "ERROR"
    TIMEOUT = "TIMEOUT"


def _default_builder_spec() -> StrategySpec:
    return StrategySpec(strategy="per_request")


class TaskSpec(BaseModel):
    """One task: its instruction and the container, harness, builder, and evaluator recipe that runs it."""

    model_config = ConfigDict(extra="forbid")

    instruction: str
    runtime: RuntimeSpec
    agent: AgentSpec | Annotated[list[AgentSpec], Field(min_length=1)]  # a list is a pool: each group draws one
    builder: StrategySpec = Field(default_factory=_default_builder_spec)
    evaluator: EvaluatorSpec
    metadata: dict[str, object] = Field(default_factory=dict)


class TaskRequest(TaskSpec):
    """One task group: the task, the one agent that runs it, and how many sessions do."""

    agent: AgentSpec
    task_id: str
    num_samples: int = Field(ge=1)
    timeout_seconds: float = Field(gt=0)

    @classmethod
    def of(cls, task: TaskSpec, num_samples: int, timeout_seconds: float, task_id: str | None = None) -> TaskRequest:
        """A group of ``task``: a new one, or with ``task_id`` the one an earlier job started.

        From a pool of agents one is drawn at random, and the whole group runs it. The group's id seeds the
        draw, so a group that is taken up again runs the agent its saved sessions ran.
        """
        task_id = task_id or uuid4().hex
        agent = random.Random(task_id).choice(task.agent) if isinstance(task.agent, list) else task.agent
        fields = {**task.model_dump(), "agent": agent, "task_id": task_id}
        return cls(**fields, num_samples=num_samples, timeout_seconds=timeout_seconds)


class SessionTiming(BaseModel):
    """Per-session durations in milliseconds.

    `register_to_init_queue_ms` is the wait at the gateway before INIT starts; the other three
    cover runtime startup + prepare, agent harness execution, and post-run work (build/eval/teardown).
    """

    model_config = ConfigDict(extra="forbid")

    register_to_init_queue_ms: float = 0.0
    init_ms: float = 0.0
    run_ms: float = 0.0
    postrun_ms: float = 0.0


class SessionResult(BaseModel):
    """One finished session."""

    session_id: str
    task_id: str
    status: SessionStatus
    trajectory: Trajectory
    timing: SessionTiming = Field(default_factory=SessionTiming)
    node_id: str | None = None
    harness: str | None = None  # the agent that ran it; tells the sessions of a pool apart
    error: str | None = None
    metadata: dict[str, object] = Field(default_factory=dict)


@dataclass
class SessionOutcome:
    """What a gateway returns of a finished session. The session itself is on disk."""

    status: SessionStatus
    reward: float | None = None
    """The evaluator's ``outcome_reward``."""
    calls: dict[str, int] = field(default_factory=dict)
    """How many model calls the session made, and how many of them its traces hold."""
    samples: list[Any] = field(default_factory=list)
    """Its training samples, each an ``Experience`` whose tensors stayed on the gateway's node."""
    dropped: list[str] = field(default_factory=list)
    """Why each trace that gave no sample did not."""

    @classmethod
    def of(cls, session: SessionResult) -> SessionOutcome:
        metadata = session.trajectory.metadata
        reward = metadata.get("evaluation", {}).get("outcome_reward")
        return cls(session.status, reward, metadata.get("reconstruction_stats", {}))
