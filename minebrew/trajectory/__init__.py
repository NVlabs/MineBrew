# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Trajectories: how a session's recorded model calls become training traces, and how the session is scored.

``[builder] strategy`` and ``[evaluator] strategy`` each name one: a built-in listed here, or your own subclass
as ``package.module:Class`` or ``path/file.py:Class``. The table's ``config`` becomes the keyword arguments of its
``__init__``.
"""

from minebrew.plugins import Registry
from minebrew.trajectory.builder.base import BaseTrajectoryBuilder
from minebrew.trajectory.evaluator.base import BaseTrajectoryEvaluator, EvalContext
from minebrew.trajectory.models import (
    CompletionRecord,
    CompletionSession,
    EvalResult,
    EvaluatorSettings,
    EvaluatorSpec,
    StrategySpec,
    Trace,
    Trajectory,
)

BUILDERS: Registry[BaseTrajectoryBuilder] = Registry(
    "builder",
    BaseTrajectoryBuilder,
    {
        "per_request": "minebrew.trajectory.builder.per_request:PerRequestBuilder",
        "prefix_merging": "minebrew.trajectory.builder.prefix_merging:PrefixMergingBuilder",
        "prefix_merging_exclude_compaction": (
            "minebrew.trajectory.builder.prefix_merging:PrefixMergingExcludeCompactionBuilder"
        ),
    },
)
EVALUATORS: Registry[BaseTrajectoryEvaluator] = Registry(
    "evaluator",
    BaseTrajectoryEvaluator,
    {
        "command": "minebrew.trajectory.evaluator.command:CommandEvaluator",
        "harbor": "minebrew.trajectory.evaluator.harbor:HarborEvaluator",
        "session_completed": "minebrew.trajectory.evaluator.session_completed:SessionCompletedEvaluator",
    },
)

__all__ = [
    "BUILDERS",
    "EVALUATORS",
    "BaseTrajectoryBuilder",
    "BaseTrajectoryEvaluator",
    "CompletionRecord",
    "CompletionSession",
    "EvalContext",
    "EvalResult",
    "EvaluatorSettings",
    "EvaluatorSpec",
    "StrategySpec",
    "Trace",
    "Trajectory",
]
