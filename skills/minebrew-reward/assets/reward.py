"""A reward of your own. Name it in the data file, by its path from where `mbrew` runs:

  [evaluator]
  strategy = "plugins/reward.py:HiddenTests"
  config = { command = "python -m pytest -q /tests" }      # the keyword arguments of __init__

A task of a JSONL dataset adds its own settings in its line: "evaluator": {"config": {"tests_dir": "/abs/path"}}.
The task image must have pytest in it.
"""

import re
from pathlib import Path

from minebrew.trajectory import BaseTrajectoryEvaluator, EvalContext, EvalResult, Trajectory


class HiddenTests(BaseTrajectoryEvaluator):
    """Copy tests the agent never saw into its sandbox, run them, and score the session by the share that passed."""

    def __init__(self, *, tests_dir: str, command: str = "python -m pytest -q /tests", timeout: float = 600.0) -> None:
        if not Path(tests_dir).is_dir():  # found at launch for the first task, in the session's error for the rest
            raise FileNotFoundError(f"tests_dir is not a folder: {tests_dir}")
        self.tests_dir = tests_dir  # on the host, as an absolute path: gateways on other nodes read it too
        self.command = command
        self.timeout = timeout

    async def evaluate(self, trajectory: Trajectory, context: EvalContext) -> EvalResult:
        sandbox = context.runtime  # still up, with everything the agent left in it
        await sandbox.exec("rm -rf /tests", root=True)  # tests the agent put there would be run and counted
        await sandbox.upload_dir(self.tests_dir, "/tests")
        left = min(self.timeout, context.timeout_seconds)  # grading that runs past the session's time scores 0
        result = await sandbox.exec(self.command, env=context.env, timeout_sec=left)
        output = (result.stdout or "") + (result.stderr or "")
        (context.artifacts_dir / "tests.log").write_text(output)

        # pytest's last line, such as "1 failed, 3 passed in 0.12s". What the tests print while they run is above it.
        summary = (result.stdout or "").strip().rsplit("\n", 1)[-1]
        passed, failed = _count(summary, "passed"), _count(summary, "failed") + _count(summary, "error")
        reward = passed / (passed + failed) if passed + failed else 0.0
        return EvalResult(
            outcome_reward=reward,  # the session's score, and what every trace trains on
            # trace_rewards=[...],  # one number per trace in trajectory.traces, to train on something else
            metadata={
                "metrics": {"tests_failed": float(failed)},  # each number is a curve on the Board when training
                "output_tail": output[-2000:],  # saved in the session file, for when the reward looks wrong
            },
        )


def _count(summary: str, word: str) -> int:
    found = re.search(rf"(\d+) {word}", summary)
    return int(found.group(1)) if found else 0
