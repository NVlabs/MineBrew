from __future__ import annotations

import asyncio

import pytest

from minebrew.runtime.models import ExecResult
from minebrew.trajectory import EVALUATORS, EvalContext, Trajectory


class Sandbox:
    def __init__(self, result: ExecResult) -> None:
        self.result, self.calls = result, []

    async def exec(self, command: str, **options) -> ExecResult:
        self.calls.append((command, options))
        return self.result


def _score(eval_context, result: ExecResult, left: float = 600.0, **config):
    sandbox = Sandbox(result)
    context = eval_context(sandbox, env={"CI": "1"}, timeout_seconds=left)
    evaluator = EVALUATORS.resolve("command")(command="make test", **config)
    return asyncio.run(evaluator.evaluate(Trajectory(status="COMPLETED"), context)), sandbox, context


@pytest.mark.parametrize(("return_code", "reward"), [(0, 1.0), (1, 0.0), (-1, 0.0)])
def test_the_reward_is_whether_the_command_passed(eval_context, return_code, reward) -> None:
    result, sandbox, context = _score(
        eval_context, ExecResult(stdout="ran\n", stderr="warned\n", return_code=return_code)
    )

    assert result.outcome_reward == reward
    assert result.metadata == {"return_code": return_code, "output_tail": "ran\nwarned\n"}
    assert sandbox.calls == [("make test", {"env": {"CI": "1"}, "timeout_sec": 600.0})]
    assert (context.artifacts_dir / "command.log").read_text() == "ran\nwarned\n"


@pytest.mark.parametrize(("left", "timeout"), [(30.0, 30.0), (900.0, 120.0)])
def test_the_command_gets_its_timeout_or_what_is_left_of_the_session(eval_context, left, timeout) -> None:
    _, sandbox, _ = _score(eval_context, ExecResult(return_code=0), left, timeout=120.0)

    assert sandbox.calls[0][1]["timeout_sec"] == timeout


def test_an_evaluator_is_always_told_the_time_left(tmp_path) -> None:
    """The gateway always knows it, so no evaluator handles a context without it."""
    with pytest.raises(TypeError, match="timeout_seconds"):
        EvalContext(
            task=None,
            session_id="session",
            session_dir=tmp_path,
            artifacts_dir=tmp_path,
            agent_result=None,
            runtime=None,
        )
