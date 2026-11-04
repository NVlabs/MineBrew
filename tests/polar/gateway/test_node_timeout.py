import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from polar.gateway.node import GatewayNodeManager
from polar.rollout.timer import StageTimer
from polar.trajectory.models import EvalResult, Trace, Trajectory


def _trace(reward=None):
    return Trace(prompt_ids=[1, 2], response_ids=[3, 4], loss_mask=[1, 1], response_logprobs=[-0.1, -0.2], reward=reward)


def test_apply_timeout_reward_marks_every_trace_as_a_failure() -> None:
    trajectory = Trajectory(status="COMPLETED", metadata={"builder": "prefix_merging"}, traces=[_trace(), _trace(0.9)])

    result = GatewayNodeManager._apply_timeout_reward(trajectory, 0.0, "session execution timeout")

    assert result.status == "TIMEOUT"
    assert result.error == "session execution timeout"
    assert [trace.reward for trace in result.traces] == [0.0, 0.0]
    assert result.metadata["builder"] == "prefix_merging"
    assert result.metadata["evaluation"] == {"strategy": "timeout_reward", "outcome_reward": 0.0, "trace_rewards": None}


def test_grant_postrun_budget_lifts_an_exhausted_deadline_but_keeps_a_larger_one() -> None:
    manager = GatewayNodeManager.__new__(GatewayNodeManager)
    manager.postrun_grace_seconds = 300.0

    async def run() -> tuple[float, float, float]:
        now = asyncio.get_running_loop().time()
        exhausted = SimpleNamespace(execution_deadline=now - 5.0)
        generous = SimpleNamespace(execution_deadline=now + 1000.0)
        manager._grant_postrun_budget(exhausted)
        manager._grant_postrun_budget(generous)
        return now, exhausted.execution_deadline, generous.execution_deadline

    now, lifted, kept = asyncio.run(run())
    assert 299.0 <= lifted - now <= 301.0
    assert kept - now == 1000.0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "agent_status,outcome,drop_timeouts,status,rewards",
    [
        ("timeout", 1.0, False, "TIMEOUT", [1.0]),  # graded on its final state, as in Harbor
        ("timeout", 1.0, True, "TIMEOUT", []),  # dropped: no trajectory, no sample
        ("completed", TimeoutError, False, "TIMEOUT", [0.0]),  # an eval past its budget scores 0
        ("completed", TimeoutError, True, "TIMEOUT", [None]),
        ("completed", RuntimeError, False, "ERROR", [None]),
    ],
)
async def test_timeout_policy_grades_or_drops_sessions(tmp_path, agent_status, outcome, drop_timeouts, status, rewards):
    manager = GatewayNodeManager.__new__(GatewayNodeManager)
    manager.drop_timeouts = drop_timeouts
    manager.gateway_url = "http://gateway-test:8000"
    manager._build_trajectory = lambda managed: Trajectory(status="COMPLETED", traces=[_trace()])
    if isinstance(outcome, float):
        evaluate = AsyncMock(return_value=EvalResult(outcome_reward=outcome))
    else:
        evaluate = AsyncMock(side_effect=outcome("evaluation stopped"))
    manager.evaluators = SimpleNamespace(create=lambda spec: SimpleNamespace(evaluate=evaluate))
    request = SimpleNamespace(
        task_id="task-test",
        builder=SimpleNamespace(strategy="prefix_merging"),
        evaluator=SimpleNamespace(strategy="harbor", config={}, env={}, refresh_runtime=False),
        runtime=None,
        metadata={},
    )
    managed = SimpleNamespace(
        session_id="session-test",
        request=request,
        agent_result=SimpleNamespace(status=agent_status, error="session execution timeout" if agent_status == "timeout" else None),
        timer=StageTimer(),
        runtime=object(),
        session_dir=tmp_path,
        artifacts_dir=tmp_path / "artifacts",
        execution_deadline=asyncio.get_running_loop().time() + 30,
    )

    result = await manager._build_session_result(managed)

    assert result.status == status
    assert [trace.reward for trace in result.trajectory.traces] == rewards
    assert result.error
