"""What the evaluator tests share."""

from __future__ import annotations

import pytest

from minebrew.harness.models import AgentRunResult, AgentSpec
from minebrew.runtime.models import RuntimeSpec
from minebrew.task import TaskRequest
from minebrew.trajectory import EvalContext, EvaluatorSpec


@pytest.fixture
def eval_context(tmp_path):
    """``eval_context(runtime)`` is what the gateway hands an evaluator for a session that ran in ``runtime``.

    ``env`` is the task's ``evaluator.env``, ``metadata`` its metadata and ``skills`` its skills folder.
    """

    def make(
        runtime, *, env=None, metadata=None, skills=None, fresh_runtime=None, timeout_seconds=600.0
    ) -> EvalContext:
        task = TaskRequest(
            instruction="task",
            runtime=RuntimeSpec(image="fake", skills=skills),
            agent=AgentSpec(harness="pi"),
            evaluator=EvaluatorSpec(strategy="harbor", env=env or {}),
            metadata=metadata or {},
            task_id="task",
            num_samples=1,
            timeout_seconds=600,
        )
        session_dir = tmp_path / "session"
        # The gateway makes both folders before it calls an evaluator.
        for folder in (session_dir / "artifacts", *([fresh_runtime.artifacts_dir] if fresh_runtime else [])):
            folder.mkdir(parents=True, exist_ok=True)
        return EvalContext(
            task=task,
            session_id="session",
            session_dir=session_dir,
            artifacts_dir=session_dir / "artifacts",
            agent_result=AgentRunResult(status="completed", return_code=0),
            runtime=runtime,
            timeout_seconds=timeout_seconds,
            fresh_runtime=fresh_runtime,
        )

    return make
