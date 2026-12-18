import asyncio
from types import SimpleNamespace

import pytest

from minebrew.gateway.node import GatewayNodeManager
from minebrew.gateway.timer import StageTimer
from minebrew.harness import AgentRunResult
from minebrew.runtime import ExecInput, ExecResult, PrepareAction
from minebrew.trajectory import BaseTrajectoryEvaluator
from minebrew.trajectory.models import EvalResult, Trace, Trajectory


def _trace(reward=None):
    return Trace(prompt_ids=[1, 2], response_ids=[3, 4], loss_mask=[1, 1], response_logprobs=[-0.1, -0.2], reward=reward)


class StubEvaluator(BaseTrajectoryEvaluator):
    """Returns ``outcome`` as the reward, or raises it when it is an exception class."""

    def __init__(self, outcome) -> None:
        self.outcome = outcome

    async def evaluate(self, trajectory, context):
        if isinstance(self.outcome, float):
            return EvalResult(outcome_reward=self.outcome)
        raise self.outcome("evaluation stopped")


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
async def test_an_agent_that_runs_out_of_time_reports_the_session_timeout(tmp_path, monkeypatch) -> None:
    async def setup(runtime) -> None: ...

    async def out_of_time(command, *, cwd, env, timeout_sec):
        await asyncio.sleep(timeout_sec + 0.01)
        return ExecResult(return_code=-1)

    harness = SimpleNamespace(setup=setup, run_steps=lambda instruction: [ExecInput(command="agent")])
    monkeypatch.setattr("minebrew.gateway.node.create_harness", lambda spec: harness)
    manager = GatewayNodeManager.__new__(GatewayNodeManager)
    manager._runtime_env = lambda managed, **_: {}
    request = SimpleNamespace(agent=None, instruction="", evaluator=SimpleNamespace(refresh_runtime=False))
    managed = SimpleNamespace(
        session_id="session-test",
        request=request,
        timer=StageTimer(),
        runtime=SimpleNamespace(exec=out_of_time),
        session_dir=tmp_path,
        cancel_event=asyncio.Event(),
        execution_deadline=asyncio.get_running_loop().time() + 0.05,
        agent_result=None,
    )

    await manager._handle_run(managed)

    assert managed.agent_result == AgentRunResult(status="timeout", return_code=-1, error="session execution timeout")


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
    manager._build_trajectory = lambda managed: Trajectory(status="COMPLETED", traces=[_trace()])
    evaluator = f"{__name__}:StubEvaluator"
    request = SimpleNamespace(
        task_id="task-test",
        agent=SimpleNamespace(harness="pi"),
        builder=SimpleNamespace(strategy="prefix_merging"),
        evaluator=SimpleNamespace(strategy=evaluator, config={"outcome": outcome}, env={}, refresh_runtime=False),
        runtime=None,
        metadata={},
    )
    managed = SimpleNamespace(
        session_id="session-test",
        request=request,
        agent_result=SimpleNamespace(status=agent_status, error="session execution timeout" if agent_status == "timeout" else None),
        runtime=object(),
        session_dir=tmp_path,
        artifacts_dir=tmp_path / "artifacts",
        execution_deadline=asyncio.get_running_loop().time() + 30,
    )

    result = await manager._build_session_result(managed)

    assert (result.status, result.harness) == (status, "pi")
    assert [trace.reward for trace in result.trajectory.traces] == rewards
    assert result.error


@pytest.mark.asyncio
async def test_a_prepare_step_is_logged_after_the_agent_removed_the_logs_folder(tmp_path) -> None:
    async def run(command, *, cwd, env, timeout_sec):
        return ExecResult(stdout="done", return_code=0)

    manager = GatewayNodeManager.__new__(GatewayNodeManager)
    manager._runtime_env = lambda managed, **_: {}
    managed = SimpleNamespace(
        session_dir=tmp_path, cancel_event=asyncio.Event(), execution_deadline=asyncio.get_running_loop().time() + 5
    )

    step = PrepareAction(type="exec", command="true")
    await manager._run_runtime_prepare(SimpleNamespace(exec=run), [step], managed, log_prefix="eval_prepare")

    assert (tmp_path / "logs" / "eval_prepare.00.stdout.log").read_text() == "done"
