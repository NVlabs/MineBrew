# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Built-in evaluator that scores based on whether the session completed."""

from __future__ import annotations

from minebrew.trajectory.evaluator.base import BaseTrajectoryEvaluator, EvalContext
from minebrew.trajectory.models import EvalResult, Trajectory


class SessionCompletedEvaluator(BaseTrajectoryEvaluator):
    """Return reward 1.0 for COMPLETED trajectories, 0.0 otherwise."""

    async def evaluate(self, trajectory: Trajectory, context: EvalContext) -> EvalResult:
        reward = 1.0 if trajectory.status == "COMPLETED" else 0.0
        return EvalResult(outcome_reward=reward)
