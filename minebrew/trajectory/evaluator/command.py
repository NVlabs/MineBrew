# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Built-in evaluator for a task graded by one command."""

from __future__ import annotations

from minebrew.trajectory.evaluator.base import BaseTrajectoryEvaluator, EvalContext
from minebrew.trajectory.models import EvalResult, Trajectory


class CommandEvaluator(BaseTrajectoryEvaluator):
    """Reward 1.0 when ``command`` exits 0 in the sandbox the agent worked in, 0.0 otherwise.

      [evaluator]
      strategy = "command"
      config = { command = "pytest -q tests/test_hidden.py" }

    The command runs in the task's ``workdir`` with ``evaluator.env``, after the agent has stopped. A task of a
    JSONL dataset may carry its own command in its ``evaluator.config``. One that runs past ``timeout`` seconds, or
    past the session's time, scores 0.
    """

    def __init__(self, *, command: str, timeout: float = 600.0) -> None:
        self.command = command
        self.timeout = timeout

    async def evaluate(self, trajectory: Trajectory, context: EvalContext) -> EvalResult:
        result = await context.runtime.exec(
            self.command, env=context.env, timeout_sec=min(self.timeout, context.timeout_seconds)
        )
        output = (result.stdout or "") + (result.stderr or "")
        (context.artifacts_dir / "command.log").write_text(output)
        return EvalResult(
            outcome_reward=float(result.return_code == 0),
            metadata={"return_code": result.return_code, "output_tail": output[-2000:]},
        )
