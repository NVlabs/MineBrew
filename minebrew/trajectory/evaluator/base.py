# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""The evaluator interface: a session's trajectory in, its reward out."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from minebrew.trajectory.models import EvalResult, Trajectory

if TYPE_CHECKING:
    from minebrew.harness.models import AgentRunResult
    from minebrew.runtime.base import BaseRuntime
    from minebrew.task import TaskRequest


@dataclass(frozen=True)
class EvalContext:
    """What an evaluator may use besides the trajectory."""

    task: TaskRequest
    """The task as this session ran it: ``instruction``, ``metadata``, and its runtime, agent and evaluator tables."""
    session_id: str
    session_dir: Path
    """The session's folder on the host. The ``docker`` and ``apptainer`` backends mount it in the sandbox at
    ``/minebrew/session``; to reach a sandbox of any backend, use ``upload_file``."""
    artifacts_dir: Path
    """A folder on the host for what the evaluator writes, such as test output, inside ``session_dir``. It exists
    when ``evaluate`` is called, and so does the ``artifacts_dir`` of ``fresh_runtime``."""
    agent_result: AgentRunResult
    """How the agent's process ended."""
    runtime: BaseRuntime
    """The sandbox the agent ran in, still up: run commands in it, copy files in and out."""
    timeout_seconds: float
    """What is left of the session's time."""
    fresh_runtime: BaseRuntime | None = None
    """With ``evaluator.refresh_runtime``, a second sandbox of the same task that the agent never touched."""

    @property
    def env(self) -> dict[str, str]:
        """``evaluator.env``, the environment for commands the evaluator runs."""
        return dict(self.task.evaluator.env)


class BaseTrajectoryEvaluator(ABC):
    """Scores one finished session.

    A new evaluator is made for each session, and ``evaluator.config`` arrives as the keyword arguments of
    ``__init__``. ``EvalResult(outcome_reward=...)`` gives every trace the same reward; ``trace_rewards`` sets
    each one. Numbers under ``metadata["metrics"]`` are plotted on the board.
    """

    def __init__(self, **config: Any) -> None:  # noqa: B027
        ...

    @abstractmethod
    async def evaluate(self, trajectory: Trajectory, context: EvalContext) -> EvalResult: ...
