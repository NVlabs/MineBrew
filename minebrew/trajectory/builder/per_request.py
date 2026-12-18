# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Built-in trajectory builder that emits one trace per request/completion."""

from __future__ import annotations

from typing import Any

from minebrew.trajectory.builder.base import BaseTrajectoryBuilder
from minebrew.trajectory.builder.record_utils import RoutedExperts, build_trace_from_completion
from minebrew.trajectory.models import CompletionRecord, CompletionSession, Trace, Trajectory


class PerRequestBuilder(BaseTrajectoryBuilder):
    """Convert every stored completion record into one trajectory trace."""

    def __init__(self, **config: Any) -> None:
        if config:
            raise TypeError(f"per_request takes no options: remove {', '.join(config)} from [builder] config")

    async def build(self, session: CompletionSession) -> Trajectory:
        if not session.completions:
            return Trajectory(
                status="ERROR",
                metadata={
                    "builder": "per_request",
                    "session_id": session.session_id,
                    "task_metadata": dict(session.metadata),
                    "record_count": 0,
                },
                traces=[],
                error="no completions",
            )

        return Trajectory(
            status="COMPLETED",
            metadata={
                "builder": "per_request",
                "session_id": session.session_id,
                "task_id": session.task_id,
                "api_type": session.api_type,
                "model_requested": session.model_requested,
                "model_used": session.model_used,
                "record_count": len(session.completions),
                "task_metadata": dict(session.metadata),
                "trace_count": len(session.completions),
            },
            traces=[_trace(completion, session.completions) for completion in session.completions],
        )


def _trace(completion: CompletionRecord, completions: list[CompletionRecord]) -> Trace:
    trace = build_trace_from_completion(completion)
    routed = RoutedExperts(completions)
    routed.take(completion, 0, len(trace.prompt_ids) + len(trace.response_ids) - 1)
    routed.last()
    trace.routed_experts = routed.rows
    return trace
