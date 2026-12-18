"""The reward template of the ``minebrew-reward`` skill, as a project copies it."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from minebrew.runtime.models import ExecResult
from minebrew.trajectory import EVALUATORS, Trajectory

TEMPLATE = Path(__file__).parents[2] / "skills/minebrew-reward/assets/reward.py"


class Sandbox:
    def __init__(self) -> None:
        self.calls, self.uploads = [], []

    async def exec(self, command: str, **options) -> ExecResult:
        self.calls.append((command, options))
        return ExecResult(stdout="..F.\n1 failed, 3 passed in 0.12s\n", return_code=1)

    async def upload_dir(self, local_path: str, remote_path: str) -> None:
        self.uploads.append((local_path, remote_path))


@pytest.mark.parametrize(("left", "timeout"), [(30.0, 30.0), (900.0, 600.0)])
def test_the_template_scores_the_share_of_its_hidden_tests_that_passed(tmp_path, eval_context, left, timeout) -> None:
    sandbox = Sandbox()
    evaluator = EVALUATORS.resolve(f"{TEMPLATE}:HiddenTests")(tests_dir=str(tmp_path))
    context = eval_context(sandbox, env={"CI": "1"}, timeout_seconds=left)

    result = asyncio.run(evaluator.evaluate(Trajectory(status="COMPLETED"), context))

    assert result.outcome_reward == 0.75
    assert result.metadata["metrics"] == {"tests_failed": 1.0}
    assert sandbox.uploads == [(str(tmp_path), "/tests")]
    # The tests run with what is left of the session's time when that is less than their own timeout.
    assert sandbox.calls[-1] == ("python -m pytest -q /tests", {"env": {"CI": "1"}, "timeout_sec": timeout})
    assert (context.artifacts_dir / "tests.log").read_text() == "..F.\n1 failed, 3 passed in 0.12s\n"
