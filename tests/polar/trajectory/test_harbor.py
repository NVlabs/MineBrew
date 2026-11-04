from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from polar.gateway.node import GatewayNodeManager
from polar.runtime.base import BaseRuntime
from polar.runtime.models import ExecResult, RuntimeSpec
from polar.trajectory.evaluator.harbor import HarborEvaluator
from polar.trajectory.models import EvaluatorSpec, StrategySpec, Trace, Trajectory
from polar.trajectory.registry import default_evaluator_registry


class FakeRuntime(BaseRuntime):
    """Runtime whose verifier leaves ``files`` in /logs/verifier and exits with ``test_rc``."""

    def __init__(self, tmp_path: Path, files: dict[str, str], test_rc: int = 0) -> None:
        super().__init__(RuntimeSpec(image="fake"), "session", tmp_path / "session", "run-test", "http://gateway")
        self.files = files
        self.test_rc = test_rc
        self.commands: list[tuple[str, bool]] = []
        self.uploads: list[tuple[str, str]] = []

    @property
    def runtime_id(self) -> str:
        return "fake"

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def exec(self, command: str, *, root: bool = False, **kwargs) -> ExecResult:
        self.commands.append((command, root))
        if command.startswith("cat /logs/verifier/"):
            name = command.split()[1].rsplit("/", 1)[-1]
            return ExecResult(stdout=self.files.get(name, ""), return_code=0 if name in self.files else 1)
        if command == "/tests/test.sh":
            return ExecResult(stdout="verifier ran\n", return_code=self.test_rc)
        return ExecResult(stdout="", return_code=0)

    async def upload_file(self, local_path: str, remote_path: str) -> None: ...

    async def upload_dir(self, local_path: str, remote_path: str) -> None:
        self.uploads.append((local_path, remote_path))

    async def download_file(self, local_path: str, remote_path: str) -> None: ...

    async def download_dir(self, local_path: str, remote_path: str) -> None: ...


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"reward.txt": "1"}, 1.0),
        ({"reward.txt": "0.25"}, 0.25),
        ({"reward.txt": "3"}, 3.0),  # Harbor does not clamp
        ({"reward.json": '{"a": 1, "b": 0}', "reward.txt": "0"}, 0.5),  # reward.json wins
        ({"reward.json": "", "reward.txt": "1"}, 0.0),  # an empty reward.json scores 0
        ({"reward.json": '{"a": "1"}'}, 0.0),
        ({"reward.txt": "nan"}, 0.0),
        ({}, 0.0),
    ],
)
def test_plain_harbor_reads_rewards_like_harbor(tmp_path: Path, files: dict[str, str], expected: float) -> None:
    tests_dir = tmp_path / "task" / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test.sh").write_text("#!/bin/bash\n")
    runtime = FakeRuntime(tmp_path, files)
    evaluator = HarborEvaluator(tests_dir=str(tests_dir), verifier_timeout=600)
    trajectory = Trajectory(status="COMPLETED", traces=[Trace(), Trace()])

    result = asyncio.run(
        evaluator.evaluate(
            trajectory,
            runtime=runtime,
            artifacts_dir=tmp_path / "artifacts",
            env={},
            timeout_seconds=30,
        )
    )

    assert result.outcome_reward == expected
    assert result.trace_rewards is None
    assert runtime.uploads == [(str(tests_dir), "/tests")]
    # Like Harbor: the set-up runs as root, so a non-root task image can take the verifier; test.sh runs as the task user.
    assert [root for command, root in runtime.commands if not command.startswith("cat ")] == [True, True, False]
    assert ("/tests/test.sh", False) in runtime.commands
    assert (tmp_path / "artifacts" / "verifier.stdout.log").read_text() == "verifier ran\n"

    merged = GatewayNodeManager._merge_eval_result(
        trajectory,
        result,
        EvaluatorSpec(strategy="harbor", refresh_runtime=False),
    )
    assert [trace.reward for trace in merged.traces] == [expected, expected]
    assert merged.metadata["evaluation"]["strategy"] == "harbor"


def test_harbor_square_trains_on_squared_reward_and_keeps_raw_outcome(tmp_path: Path) -> None:
    tests_dir = tmp_path / "task" / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test.sh").write_text("#!/bin/bash\n")
    evaluator = default_evaluator_registry().create(
        StrategySpec(strategy="harbor_square", config={"tests_dir": str(tests_dir)})
    )
    trajectory = Trajectory(status="COMPLETED", traces=[Trace(), Trace()])

    result = asyncio.run(
        evaluator.evaluate(
            trajectory,
            runtime=FakeRuntime(tmp_path, {"reward.txt": "0.5"}),
            artifacts_dir=tmp_path / "artifacts",
            env={},
        )
    )

    assert result.outcome_reward == 0.5
    assert result.metadata["mode"] == "harbor_square"
    merged = GatewayNodeManager._merge_eval_result(
        trajectory, result, EvaluatorSpec(strategy="harbor_square", refresh_runtime=False)
    )
    assert [trace.reward for trace in merged.traces] == [0.25, 0.25]


def test_timed_out_verifier_scores_zero_whatever_it_wrote(tmp_path: Path) -> None:
    tests_dir = tmp_path / "task" / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test.sh").write_text("#!/bin/bash\n")
    evaluator = HarborEvaluator(tests_dir=str(tests_dir), verifier_timeout=600)

    result = asyncio.run(
        evaluator.evaluate(
            Trajectory(status="COMPLETED", traces=[Trace()]),
            runtime=FakeRuntime(tmp_path, {"reward.txt": "1"}, test_rc=-1),
            artifacts_dir=tmp_path / "artifacts",
            env={},
        )
    )

    assert result.outcome_reward == 0.0
    assert result.metadata["verifier_timeout"] is True
