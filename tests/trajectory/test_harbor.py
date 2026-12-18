from __future__ import annotations

import asyncio
import re
import tarfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from minebrew.gateway import node
from minebrew.gateway.node import GatewayNodeManager
from minebrew.runtime.base import BaseRuntime
from minebrew.runtime.models import ExecResult, RuntimeSpec
from minebrew.trajectory import EVALUATORS
from minebrew.trajectory.evaluator.harbor import HarborEvaluator
from minebrew.trajectory.models import EvaluatorSpec, Trace, Trajectory

REWARDS = Path(__file__).parents[2] / "examples/skill2env/rewards.py"


class FakeRuntime(BaseRuntime):
    """Runtime whose verifier leaves ``files`` in /logs/verifier and exits with ``test_rc``."""

    def __init__(self, tmp_path: Path, files: dict[str, str], test_rc: int = 0) -> None:
        super().__init__(RuntimeSpec(image="fake"), "session", tmp_path / "session", "run-test", "http://gateway")
        self.files = files
        self.test_rc = test_rc
        self.commands: list[tuple[str, bool]] = []
        self.uploads: list[tuple[str, str]] = []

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

    async def download_file(self, remote_path: str, local_path: str) -> None: ...


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"reward.txt": "1"}, 1.0),
        ({"reward.txt": "0.25"}, 0.25),
        ({"reward.txt": "3"}, 3.0),  # Harbor does not clamp
        ({"reward.json": '{"a": 1, "b": 0}', "reward.txt": "0"}, 0.5),  # reward.json wins
        ({"reward.json": '{"reward": 1, "f2p_total": 60, "p2p_passed": 964}'}, 1.0),  # counts are not rewards
        ({"reward.json": "", "reward.txt": "1"}, 0.0),  # an empty reward.json scores 0
        ({"reward.json": '{"a": "1"}'}, 0.0),
        ({"reward.txt": "nan"}, 0.0),
        ({}, 0.0),
    ],
)
def test_plain_harbor_reads_rewards_like_harbor(
    tmp_path: Path, eval_context, files: dict[str, str], expected: float
) -> None:
    tests_dir = tmp_path / "task" / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test.sh").write_text("#!/bin/bash\n")
    runtime = FakeRuntime(tmp_path, files)
    evaluator = HarborEvaluator(tests_dir=str(tests_dir), verifier_timeout=600)
    trajectory = Trajectory(status="COMPLETED", traces=[Trace(), Trace()])

    context = eval_context(runtime, timeout_seconds=30)
    result = asyncio.run(evaluator.evaluate(trajectory, context))

    assert result.outcome_reward == expected
    assert result.trace_rewards is None
    assert runtime.uploads == [(str(tests_dir), "/tests")]
    # Like Harbor: the set-up runs as root, so a non-root task image can take the verifier; test.sh runs as the task user.
    assert [root for command, root in runtime.commands if not command.startswith("cat ")] == [True, True, False]
    assert ("/tests/test.sh", False) in runtime.commands
    assert (context.artifacts_dir / "verifier.stdout.log").read_text() == "verifier ran\n"

    merged = GatewayNodeManager._merge_eval_result(
        trajectory,
        result,
        EvaluatorSpec(strategy="harbor", refresh_runtime=False),
    )
    assert [trace.reward for trace in merged.traces] == [expected, expected]
    assert merged.metadata["evaluation"]["strategy"] == "harbor"


def test_square_trains_on_the_squared_reward_and_keeps_the_raw_outcome(tmp_path: Path, eval_context) -> None:
    tests_dir = tmp_path / "task" / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test.sh").write_text("#!/bin/bash\n")
    evaluator = EVALUATORS.resolve(f"{REWARDS}:Square")(tests_dir=str(tests_dir))
    trajectory = Trajectory(status="COMPLETED", traces=[Trace(), Trace()])

    result = asyncio.run(evaluator.evaluate(trajectory, eval_context(FakeRuntime(tmp_path, {"reward.txt": "0.5"}))))

    assert result.outcome_reward == 0.5
    assert result.metadata["metrics"] == {"skill_used": 0.0}  # recorded, never rewarded
    merged = GatewayNodeManager._merge_eval_result(
        trajectory, result, EvaluatorSpec(strategy=f"{REWARDS}:Square", refresh_runtime=False)
    )
    assert [trace.reward for trace in merged.traces] == [0.25, 0.25]


def _call(tool: str, arguments: str) -> dict:
    return {"role": "assistant", "tool_calls": [{"type": "function", "function": {"name": tool, "arguments": arguments}}]}


@pytest.mark.parametrize(
    ("score", "calls", "reward", "skill_used", "skill_bonus"),
    [
        # A shell command or a file tool that reads from the skill's folder, wherever the agent keeps its skills.
        ("1.0", [_call("bash", '{"command": "cat /minebrew/session/pi/skills/kpi-pulse/SKILL.md"}')], 1.0, 1.0, 1.0),
        ("1.0", [_call("read", '{"path": "/root/.agents/skills/kpi-pulse/references/a.md"}')], 1.0, 1.0, 1.0),
        # A skill tool called with the skill's name, bare or behind a folder.
        ("1.0", [_call("skill", '{"name": "kpi-pulse"}')], 1.0, 1.0, 1.0),
        ("1.0", [_call("skill_view", '{"name": "analytics/kpi-pulse"}')], 1.0, 1.0, 1.0),
        # The skill was loaded: a score of 0.8 or more earns the bonus, a lower one does not.
        ("0.5", [_call("skill", '{"name": "kpi-pulse"}')], 0.225, 1.0, 0.0),
        ("0.79", [_call("skill", '{"name": "kpi-pulse"}')], 0.56169, 1.0, 0.0),
        ("0.8", [_call("skill", '{"name": "kpi-pulse"}')], 0.676, 1.0, 1.0),
        ("0.95", [_call("skill", '{"name": "kpi-pulse"}')], 0.91225, 1.0, 1.0),
        # Another skill, a longer name that starts the same, the folder without a file in it, or the name
        # in a tool that is no skill tool: none of them loads the task's skill.
        ("1.0", [_call("skill", '{"name": "senior-qa"}')], 0.9, 0.0, 0.0),
        ("1.0", [_call("bash", '{"command": "cat ~/skills/kpi-pulse-v2/SKILL.md"}')], 0.9, 0.0, 0.0),
        ("1.0", [_call("bash", '{"command": "ls ~/skills/kpi-pulse"}')], 0.9, 0.0, 0.0),
        ("1.0", [_call("bash", '{"command": "kpi-pulse"}')], 0.9, 0.0, 0.0),
        ("1.0", [], 0.9, 0.0, 0.0),
        # Arguments the model left malformed are searched as text.
        ("1.0", [_call("bash", '{"command": "cat skills/kpi-pulse/SKILL.md')], 1.0, 1.0, 1.0),
    ],
)
def test_square_encourage_skill_adds_a_bonus_for_a_pass_that_loaded_the_task_skill(
    tmp_path: Path, eval_context, score: str, calls: list[dict], reward: float, skill_used: float, skill_bonus: float
) -> None:
    tests_dir = tmp_path / "task" / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test.sh").write_text("#!/bin/bash\n")
    evaluator = EVALUATORS.resolve(f"{REWARDS}:SquareEncourageSkill")(tests_dir=str(tests_dir))
    # The agent compacted once: the call may be in either trace.
    trajectory = Trajectory(status="COMPLETED", traces=[Trace(), Trace(response_messages=calls)])
    context = eval_context(
        FakeRuntime(tmp_path, {"reward.txt": score}), metadata={"harbor_metadata": {"required_skills": ["kpi-pulse"]}}
    )

    result = asyncio.run(evaluator.evaluate(trajectory, context))

    assert result.outcome_reward == float(score)
    assert result.metadata["metrics"] == {"skill_used": skill_used, "skill_bonus": skill_bonus}
    merged = GatewayNodeManager._merge_eval_result(
        trajectory, result, EvaluatorSpec(strategy=f"{REWARDS}:SquareEncourageSkill", refresh_runtime=False)
    )
    assert [trace.reward for trace in merged.traces] == pytest.approx([reward, reward])


def test_square_encourage_skill_knows_a_skill_by_the_name_its_skill_md_gives_it(
    tmp_path: Path, eval_context
) -> None:
    tests_dir = tmp_path / "task" / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test.sh").write_text("#!/bin/bash\n")
    skill = tmp_path / "task" / "environment" / "skills" / "404"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text('---\nname: "404-page-generator"\ndescription: x\n---\nname: not-this-one\n')
    evaluator = EVALUATORS.resolve(f"{REWARDS}:SquareEncourageSkill")(tests_dir=str(tests_dir))

    def metrics(name: str) -> dict:
        trajectory = Trajectory(
            status="COMPLETED", traces=[Trace(response_messages=[_call("skill", f'{{"name": "{name}"}}')])]
        )
        context = eval_context(
            FakeRuntime(tmp_path, {"reward.txt": "1.0"}),
            metadata={"harbor_metadata": {"required_skills": ["404"]}},
            skills=str(skill.parent),
        )
        return asyncio.run(evaluator.evaluate(trajectory, context)).metadata["metrics"]

    assert metrics("404-page-generator") == metrics("404") == {"skill_used": 1.0, "skill_bonus": 1.0}
    assert metrics("not-this-one") == {"skill_used": 0.0, "skill_bonus": 0.0}


def test_square_encourage_skill_gives_no_bonus_to_a_task_that_names_no_skill(tmp_path: Path, eval_context) -> None:
    tests_dir = tmp_path / "task" / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test.sh").write_text("#!/bin/bash\n")
    evaluator = EVALUATORS.resolve(f"{REWARDS}:SquareEncourageSkill")(tests_dir=str(tests_dir))
    trajectory = Trajectory(status="COMPLETED", traces=[Trace(response_messages=[_call("skill", '{"name": "a"}')])])

    result = asyncio.run(evaluator.evaluate(trajectory, eval_context(FakeRuntime(tmp_path, {"reward.txt": "1.0"}))))

    assert result.trace_rewards == pytest.approx([0.9])
    assert result.metadata["metrics"] == {"skill_used": 0.0, "skill_bonus": 0.0}


def test_timed_out_verifier_scores_zero_whatever_it_wrote(tmp_path: Path, eval_context) -> None:
    tests_dir = tmp_path / "task" / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test.sh").write_text("#!/bin/bash\n")
    evaluator = HarborEvaluator(tests_dir=str(tests_dir), verifier_timeout=600)

    result = asyncio.run(
        evaluator.evaluate(
            Trajectory(status="COMPLETED", traces=[Trace()]),
            eval_context(FakeRuntime(tmp_path, {"reward.txt": "1"}, test_rc=-1)),
        )
    )

    assert result.outcome_reward == 0.0
    assert result.metadata["verifier_timeout"] is True


def test_the_end_of_the_verifier_output_stays_with_the_result(tmp_path: Path, eval_context) -> None:
    """The output file is in the session folder, which goes when the session ends. The session file keeps the tail."""

    class Loud(FakeRuntime):
        async def exec(self, command: str, **kwargs) -> ExecResult:
            if command == "/tests/test.sh":
                return ExecResult(stdout="x" * 3000, stderr="2 failed\n", return_code=1)
            return await super().exec(command, **kwargs)

    tests_dir = tmp_path / "task" / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test.sh").write_text("#!/bin/bash\n")
    evaluator = HarborEvaluator(tests_dir=str(tests_dir))

    context = eval_context(Loud(tmp_path, {"reward.txt": "0.5"}))
    result = asyncio.run(evaluator.evaluate(Trajectory(status="COMPLETED", traces=[Trace()]), context))

    assert result.outcome_reward == 0.5
    assert result.metadata["output_tail"] == "x" * 1991 + "2 failed\n"  # the last 2000 characters, as `command` keeps
    assert (context.artifacts_dir / "verifier.stdout.log").read_text() == "x" * 3000 + "2 failed\n"


class AgentSide(FakeRuntime):
    """The agent's runtime, with ``tree`` standing for its file system: it packs and hands out what is there."""

    def __init__(self, tmp_path: Path, tree: Path) -> None:
        super().__init__(tmp_path, {})
        self.tree = tree

    async def exec(self, command: str, *, root: bool = False, **kwargs) -> ExecResult:
        self.commands.append((command, root))
        packed = re.search(r"test -e (\S+)", command)
        if packed:
            self.source = packed.group(1)
            return ExecResult(return_code=0 if (self.tree / self.source).exists() else 1)
        return ExecResult(return_code=0)

    async def download_file(self, remote_path: str, local_path: str) -> None:
        with tarfile.open(local_path, "w") as tar:
            tar.add(self.tree / self.source, arcname=self.source)


class VerifierSide(FakeRuntime):
    """The verifier's runtime: it remembers the archive of artifacts it was given."""

    async def upload_file(self, local_path: str, remote_path: str) -> None:
        with tarfile.open(local_path) as tar:
            self.received = {member.name: member for member in tar.getmembers()}


def test_a_separate_verifier_grades_what_the_agent_left_in_a_runtime_of_its_own(
    tmp_path: Path, eval_context
) -> None:
    tests_dir, tree = tmp_path / "task" / "tests", tmp_path / "agent-root"
    tests_dir.mkdir(parents=True)
    (tree / "logs/artifacts").mkdir(parents=True)
    (tree / "logs/artifacts/model.patch").write_text("diff\n")
    (tree / "app/out").mkdir(parents=True)
    (tree / "app/out/result.json").write_text("{}")
    (tree / "app/out/answer").symlink_to("/tests/solution")  # the reference answer, passed off as the agent's
    (tree / "app/out/tool").write_text("#!/bin/sh\n")
    (tree / "app/out/tool").chmod(0o4755)  # setuid: it would run as root in the verifier
    agent, verifier = AgentSide(tmp_path / "agent", tree), VerifierSide(tmp_path / "verifier", {"reward.txt": "1"})
    evaluator = HarborEvaluator(
        tests_dir=str(tests_dir),
        collect=[{"command": "make patch", "timeout_sec": 30}],
        artifacts=[{"source": "/app/out", "exclude": ["node_modules"]}, {"source": "/app/missing"}],
        upload_tests=False,
    )

    result = asyncio.run(
        evaluator.evaluate(
            Trajectory(status="COMPLETED", traces=[Trace()]),
            eval_context(agent, fresh_runtime=verifier),
        )
    )

    assert result.outcome_reward == 1.0
    agent_commands = [command for command, _ in agent.commands]
    assert agent_commands[0] == "make patch"  # the collect hook runs before anything is packed
    assert any("--exclude=node_modules app/out" in command for command in agent_commands)
    assert "/tests/test.sh" not in agent_commands
    assert {"logs/artifacts/model.patch", "app/out/result.json", "app/out/tool"} <= set(verifier.received)
    assert "app/out/answer" not in verifier.received and "app/missing" not in verifier.received
    assert not verifier.received["app/out/tool"].mode & 0o6000
    # The image has its tests baked in: nothing is uploaded over them and /tests is not wiped.
    assert verifier.uploads == []
    set_up = "rm -rf /logs/verifier && mkdir -p /logs/verifier && chmod 777 /logs/verifier"
    assert verifier.commands[0] == (set_up, True)
    assert ("/tests/test.sh", False) in verifier.commands


def test_the_fresh_runtime_is_the_one_the_evaluator_names(tmp_path: Path, monkeypatch) -> None:
    started = []
    monkeypatch.setattr(
        node, "create_runtime", lambda spec, *rest: started.append(spec) or SimpleNamespace(start=AsyncMock())
    )

    async def within_budget(work, managed):
        return await work

    manager = SimpleNamespace(
        run_id="run", gateway_url="http://gateway", _await_with_budget=within_budget, _run_runtime_prepare=AsyncMock()
    )
    agent, verifier = RuntimeSpec(image="agent"), RuntimeSpec(image="verifier", allow_internet=False, network=None)
    for own in (None, verifier):
        request = SimpleNamespace(runtime=agent, evaluator=EvaluatorSpec(strategy="harbor", runtime=own))
        managed = SimpleNamespace(request=request, session_id="session", session_dir=tmp_path)
        asyncio.run(GatewayNodeManager._prepare_eval_runtime(manager, managed))

    assert started == [agent, verifier]


WRITES_LOGS = """
from minebrew.trajectory import BaseTrajectoryEvaluator, EvalResult

class WritesLogs(BaseTrajectoryEvaluator):
    async def evaluate(self, trajectory, context):
        for folder in (context.artifacts_dir, context.fresh_runtime.artifacts_dir):
            (folder / "grading.log").write_text("graded")
        return EvalResult(outcome_reward=1.0)
"""


def test_an_evaluator_finds_both_artifacts_folders_though_the_agent_removed_them(tmp_path: Path) -> None:
    """Both are inside the session folder, which the agent's sandbox mounts. Here nothing has made them."""
    (tmp_path / "reward.py").write_text(WRITES_LOGS)
    agent, fresh = FakeRuntime(tmp_path / "agent", {}), FakeRuntime(tmp_path / "fresh", {})
    evaluator = EvaluatorSpec(strategy=f"{tmp_path}/reward.py:WritesLogs", refresh_runtime=True)
    managed = SimpleNamespace(
        request=SimpleNamespace(evaluator=evaluator),
        runtime=agent,
        session_id="session",
        session_dir=agent.session_dir,
        artifacts_dir=agent.artifacts_dir,
    )

    async def within_budget(work, managed):
        return await work

    manager = SimpleNamespace(
        _acquire_prepared_eval_runtime=AsyncMock(return_value=fresh),
        _remaining_budget=lambda managed: 60.0,
        _await_with_budget=within_budget,
        _merge_eval_result=GatewayNodeManager._merge_eval_result,
    )
    graded = asyncio.run(
        GatewayNodeManager._run_eval(
            manager, Trajectory(status="COMPLETED", traces=[Trace()]), agent_result=None, managed=managed
        )
    )

    assert [trace.reward for trace in graded.traces] == [1.0]
    assert [(runtime.artifacts_dir / "grading.log").read_text() for runtime in (agent, fresh)] == ["graded"] * 2


@pytest.mark.parametrize("left", ["a file", "a dead link", "a link to a folder"])
def test_a_session_is_graded_though_the_agent_left_something_else_named_artifacts(tmp_path: Path, left: str) -> None:
    artifacts, elsewhere = tmp_path / "session" / "artifacts", tmp_path / "elsewhere"
    artifacts.parent.mkdir()
    elsewhere.mkdir()
    if left == "a file":
        artifacts.write_text("x")
    else:
        artifacts.symlink_to(elsewhere if left == "a link to a folder" else tmp_path / "nowhere")
    (tmp_path / "reward.py").write_text(WRITES_LOGS.replace(", context.fresh_runtime.artifacts_dir", ","))
    managed = SimpleNamespace(
        request=SimpleNamespace(evaluator=EvaluatorSpec(strategy=f"{tmp_path}/reward.py:WritesLogs")),
        runtime=None,
        session_id="session",
        session_dir=artifacts.parent,
        artifacts_dir=artifacts,
    )

    async def within_budget(work, managed):
        return await work

    manager = SimpleNamespace(
        _remaining_budget=lambda managed: 60.0,
        _await_with_budget=within_budget,
        _merge_eval_result=GatewayNodeManager._merge_eval_result,
    )
    graded = asyncio.run(
        GatewayNodeManager._run_eval(
            manager, Trajectory(status="COMPLETED", traces=[Trace()]), agent_result=None, managed=managed
        )
    )

    assert [trace.reward for trace in graded.traces] == [1.0]
    assert (artifacts / "grading.log").is_file() and not artifacts.is_symlink() and not list(elsewhere.iterdir())


def test_a_fresh_runtime_starts_with_the_folders_its_prepare_steps_are_told_of(
    tmp_path: Path, monkeypatch
) -> None:
    sessions, fresh = [], []
    monkeypatch.setattr(
        node,
        "create_runtime",
        lambda spec, session_id, session_dir, *rest: fresh.append(session_dir) or SimpleNamespace(start=AsyncMock()),
    )

    async def enqueue(managed) -> None:
        sessions.append(managed)
        managed.done.set_result(None)

    async def within_budget(work, managed):
        return await work

    manager = SimpleNamespace(
        run_id="run",
        gateway_url="http://gateway",
        _session_base_dir=tmp_path,
        _dispatcher=SimpleNamespace(enqueue=enqueue),
        _await_with_budget=within_budget,
        _run_runtime_prepare=AsyncMock(),
    )
    request = SimpleNamespace(runtime=RuntimeSpec(image="agent"), evaluator=EvaluatorSpec(strategy="harbor"))

    async def session() -> None:
        await GatewayNodeManager.run(manager, "session", request)
        await GatewayNodeManager._prepare_eval_runtime(manager, sessions[0])

    asyncio.run(session())

    assert (fresh[0] / "artifacts").is_dir() and (fresh[0] / "logs" / "agent").is_dir()  # the three it names
