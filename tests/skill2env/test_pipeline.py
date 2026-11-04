# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Docker-free tests: fake planner/creator runner and fake Oracle/NOP auditor."""

from __future__ import annotations

import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from skill2env.axes import EXPERTISE, sample_axes
from skill2env.batch import BatchConfig, BatchRunner, create_batch_tracker, discover_skills
from skill2env.buildaudit import BuildAuditReport, PolarTrialRunner
from skill2env.bundle import load_skill_bundle
from skill2env.generator import CreationRun, GeneratorError
from skill2env.models import ContractError, Plan, Proposal
from skill2env.prompts import creator_prompt, planner_prompt
from skill2env.task_config import TaskConfigError, dumps_toml, read_task_toml, write_task_toml
from skill2env.validation import TaskPostChecker

INSTRUCTION = "Fix the flaky test. The suite must pass in any order.\n"
RUBRIC = """## Good Signals
- Reproduces the failure before changing code.

## Negative Signals
- Patches the symptom in the test instead of the cause.
"""


def proposal_dict(index: int) -> dict:
    return {
        "id": f"Problem {index}",
        "title": f"Problem {index}",
        "user": "a maintainer whose CI went red overnight",
        "capability": "root-cause tracing",
        "environment": "a small repository with a flaky test",
        "artifacts": [
            {"url": "https://github.com/example/repo", "revision": "abc", "description": "repo"},
            {"description": "malformed lead without url or path"},
        ],
        "request": "find the polluting test",
        "pitfall": "the failure surfaces far from its cause",
        "success_criteria": ["the suite passes in any order"],
        "skill_approach": "bisect the test order",
        "good_behaviors": ["reproduces first"],
        "bad_behaviors": ["adds sleeps"],
    }


class FakeRunner:
    def __init__(self, proposals: int, *, fail_variant: int | None = None):
        self.proposals = proposals
        self.fail_variant = fail_variant
        self.created: list[tuple[str, str]] = []

    def plan(self, bundle, *, count, state_dir):
        data = {"proposals": [proposal_dict(i % 2) for i in range(self.proposals)]}
        return Plan.from_dict(data)

    def create(self, bundle, *, task_name, variant_index, state_dir, proposal, axes):
        if variant_index == self.fail_variant:
            raise GeneratorError("codex_failed", "boom")
        self.created.append((proposal.id, axes.expertise))
        workspace = Path(state_dir) / "workspaces" / task_name
        task = workspace / task_name
        for sub in ("environment", "tests", "solution"):
            (task / sub).mkdir(parents=True, exist_ok=True)
        (task / "instruction.md").write_text(INSTRUCTION)
        (task / "environment" / "Dockerfile").write_text("FROM python:3.12-slim-bookworm\n")
        (task / "tests" / "test.sh").write_text("#!/bin/bash\necho 1 > /logs/verifier/reward.txt\n")
        (task / "tests" / "rubric.md").write_text(RUBRIC)
        (task / "solution" / "solve.sh").write_text("#!/bin/bash\ntrue\n")
        return CreationRun(workspace, task, transcript="", prompt="prompt")


class FakeAuditor:
    def audit(self, task_dir, *, audit_dir):
        return BuildAuditReport(status="accepted", task_digest="d" * 64)


def make_skill(root: Path) -> Path:
    skill = root / "skills" / "debugging"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: debugging\ndescription: debug\n---\nBody\n")
    return root / "skills"


def run_batch(tmp_path: Path, runner: FakeRunner, tasks: int):
    source = make_skill(tmp_path)
    out, run_dir = tmp_path / "out", tmp_path / "run"
    specs = discover_skills(source, out, run_dir)
    config = BatchConfig(
        input_root=source,
        output_root=out,
        run_dir=run_dir,
        model="m",
        reasoning_effort="high",
        codex_version="0",
        generator_image="img",
        tasks_per_skill=tasks,
        max_parallel_workers=2,
    )
    tracker = create_batch_tracker(config, specs)
    batch = BatchRunner(config, specs, runner, tracker)
    batch.auditor = FakeAuditor()
    return batch.run(), out, tracker


def test_end_to_end_retains_every_proposal(tmp_path):
    runner = FakeRunner(proposals=3)
    summary, out, tracker = run_batch(tmp_path, runner, tasks=3)
    assert summary["retained_tasks"] == 3
    assert summary["acceptance_gate"]["passed"]
    # Duplicate planner ids are made unique.
    assert sorted(pid for pid, _ in runner.created) == ["problem-0", "problem-0-2", "problem-1"]
    assert all(level in EXPERTISE for _, level in runner.created)
    task_dirs = sorted(out.glob("debugging/task_*"))
    assert len(task_dirs) == 3
    config = read_task_toml((task_dirs[0] / "task.toml").read_text())
    assert config["metadata"]["proposal_id"].startswith("problem-")
    assert set(config["metadata"]) >= {"tone", "expertise", "personality", "capability", "skill_dir"}
    assert config["environment"]["network_mode"] == "no-network"
    # The source Skill ships next to the task, never inside its image.
    assert (task_dirs[0] / config["metadata"]["skill_dir"] / "SKILL.md").is_file()
    assert not list((task_dirs[0] / "environment").rglob("SKILL.md"))
    status = json.loads((tracker.root / "status.json").read_text())
    assert status["counts"] == {"succeeded": 4}  # planner + 3 creators


def test_fewer_proposals_and_creator_failure(tmp_path):
    runner = FakeRunner(proposals=2, fail_variant=1)
    summary, _, tracker = run_batch(tmp_path, runner, tasks=4)
    assert summary["retained_tasks"] == 1
    assert not summary["acceptance_gate"]["passed"]
    assert summary["status_counts"] == {"retained_partial": 1}
    status = json.loads((tracker.root / "status.json").read_text())
    assert status["counts"] == {"succeeded": 2, "failed": 1, "skipped": 2}


def test_more_proposals_than_asked_all_run(tmp_path):
    runner = FakeRunner(proposals=3)
    summary, _, _ = run_batch(tmp_path, runner, tasks=2)
    assert summary["retained_tasks"] == 3


def test_zero_proposals_skips_skill(tmp_path):
    summary, _, _ = run_batch(tmp_path, FakeRunner(proposals=0), tasks=2)
    assert summary["status_counts"] == {"skipped": 1}
    assert summary["retained_tasks"] == 0


def test_planner_failure_fails_skill(tmp_path):
    class BrokenPlanner(FakeRunner):
        def plan(self, bundle, *, count, state_dir):
            raise GeneratorError("planner_contract_failed", "no proposals.json")

    summary, _, _ = run_batch(tmp_path, BrokenPlanner(proposals=1), tasks=2)
    assert summary["status_counts"] == {"failed": 1}
    assert summary["failures"][0]["reason_code"] == "planner_contract_failed"


def test_plan_parsing():
    plan = Plan.from_dict({"proposals": [proposal_dict(0), {"id": "x"}]})
    assert len(plan.proposals) == 1
    assert len(plan.proposals[0].artifacts) == 1
    with pytest.raises(ContractError):
        Plan.from_dict({"proposals": [{"id": "x"}]})
    with pytest.raises(ContractError):
        Plan.from_dict({"workflows": []})


def test_sample_axes_only_instruction_dimensions():
    axes = sample_axes(6, rng=random.Random(0))
    assert len(axes) == 6
    assert set(axes[0].to_dict()) == {"tone", "expertise", "personality"}


def test_rubric_check(tmp_path):
    runner = FakeRunner(proposals=1)
    source = make_skill(tmp_path)
    bundle = load_skill_bundle(source / "debugging")
    proposal = Plan.from_dict({"proposals": [proposal_dict(0)]}).proposals[0]
    run = runner.create(
        bundle, task_name="task_x", variant_index=0, state_dir=tmp_path,
        proposal=proposal, axes=sample_axes(1)[0],
    )
    axes = sample_axes(1)[0]
    write_task_toml(run.task_dir, task_name="task_x", bundle=bundle, proposal=proposal, axes=axes)
    checker = TaskPostChecker()
    assert checker.check(run.task_dir, bundle=bundle).ok
    rubric = run.task_dir / "tests" / "rubric.md"
    rubric.write_text("## Must-do\n- x\n")
    report = checker.check(run.task_dir, bundle=bundle)
    assert not report.checks["rubric"]
    rubric.write_text("## Good Signals\n\n## Negative Signals\n- y\n")
    assert any("no bullet" in e for e in checker.check(run.task_dir, bundle=bundle).errors)


def test_prompts_render(tmp_path):
    bundle = load_skill_bundle(make_skill(tmp_path) / "debugging")
    assert "Write exactly 4 proposals" in planner_prompt(bundle=bundle, count=4)
    proposal = Proposal.from_dict(proposal_dict(0))
    text = creator_prompt(
        bundle=bundle, task_name="task_x", proposal=proposal, axes=sample_axes(1)[0]
    )
    assert "## Good Signals" in text and '"capability": "root-cause tracing"' in text
    assert '"pitfall": "the failure surfaces far from its cause"' in text
    assert "{" not in text.split("## User request proposal")[0]  # no unformatted placeholders
    assert "Never name the Skill" in text


def test_codex_error_message_extraction():
    from skill2env.generator import _CONTENT_FLAGGED, _codex_error_message

    transcript = "\n".join([
        '{"type":"turn.started"}',
        '{"type":"error","message":"stream hiccup"}',
        '{"type":"turn.failed","error":{"message":"This content was flagged for possible cybersecurity risk."}}',
    ])
    message = _codex_error_message(transcript)
    assert message.startswith("This content was flagged")
    assert _CONTENT_FLAGGED.search(message)
    assert _codex_error_message("not json") == ""


def test_remove_tree_handles_read_only_entries(tmp_path):
    from skill2env.output import remove_tree

    workspace = tmp_path / "workspace"
    rootfs = workspace / "scratch" / "rootfs" / "opt"
    rootfs.mkdir(parents=True)
    (rootfs / "README.md").write_text("pinned\n")
    (rootfs / "README.md").chmod(0o444)
    rootfs.chmod(0o555)
    locked = workspace / "locked"
    locked.mkdir()
    (locked / "secret").write_text("x\n")
    locked.chmod(0o000)
    (workspace / "scratch").chmod(0o555)

    remove_tree(workspace, ignore_errors=True)
    assert not workspace.exists()
    remove_tree(workspace)  # missing paths are a no-op


def test_model_capacity_error_is_retryable():
    from skill2env.generator import GeneratorError, retryable_codex_error

    exc = GeneratorError("codex_failed", "Selected model is at capacity. Please try a different model.")
    assert retryable_codex_error(exc)


def test_toml_round_trip():
    config = {
        "schema_version": "1.3",
        "task": {"name": "skill2env/t", "keywords": ["a", "b"], "authors": [{"name": "x"}]},
        "metadata": {"title": 'say "hi"\nthen leave', "base_image_pins": {"python:3.12-slim": "sha256:ab"}},
        "agent": {"timeout_sec": 60.0, "allowed_hosts": []},
        "verifier": {"timeout_sec": 10.0},
        "environment": {"cpus": 2, "gpu": False},
    }
    assert read_task_toml(dumps_toml(config)) == config
    with pytest.raises(TaskConfigError):
        read_task_toml('schema_version = "1.3"\n')


def test_skill_in_environment_is_rejected(tmp_path):
    source = make_skill(tmp_path)
    bundle = load_skill_bundle(source / "debugging")
    proposal = Proposal.from_dict(proposal_dict(0))
    run = FakeRunner(proposals=1).create(
        bundle, task_name="task_x", variant_index=0, state_dir=tmp_path,
        proposal=proposal, axes=sample_axes(1)[0],
    )
    write_task_toml(run.task_dir, task_name="task_x", bundle=bundle, proposal=proposal, axes=sample_axes(1)[0])
    shutil.copy(source / "debugging" / "SKILL.md", run.task_dir / "environment" / "notes.md")
    errors = TaskPostChecker().check(run.task_dir, bundle=bundle).errors
    assert any("ships the Skill itself" in error for error in errors)
    (run.task_dir / "environment" / "notes.md").unlink()
    (run.task_dir / "skill").mkdir()
    assert any("reserved" in error for error in TaskPostChecker().check(run.task_dir, bundle=bundle).errors)


@pytest.mark.skipif(
    shutil.which("docker") is None
    or subprocess.run(["docker", "image", "inspect", "debian:12-slim"], check=False, capture_output=True).returncode != 0,
    reason="needs docker and a local debian:12-slim image",
)
def test_polar_trial_runner_oracle_and_nop(tmp_path):
    source = make_skill(tmp_path)
    bundle = load_skill_bundle(source / "debugging")
    task = tmp_path / "task_demo"
    for sub in ("environment", "tests", "solution"):
        (task / sub).mkdir(parents=True)
    (task / "environment" / "Dockerfile").write_text(
        "FROM debian:12-slim\nRUN mkdir -p /home/user/notes && echo draft > /home/user/notes/todo.txt\n"
        "WORKDIR /home/user/notes\n"
    )
    (task / "solution" / "solve.sh").write_text("#!/bin/bash\necho done > todo.txt\n")
    (task / "tests" / "test.sh").write_text(
        "#!/bin/bash\n"
        "grep -qx done /home/user/notes/todo.txt && echo 1 > /logs/verifier/reward.txt "
        "|| echo 0 > /logs/verifier/reward.txt\n"
    )
    write_task_toml(
        task, task_name="task_demo", bundle=bundle,
        proposal=Proposal.from_dict(proposal_dict(0)), axes=sample_axes(1)[0],
    )
    runner = PolarTrialRunner()
    assert runner.run(task, agent="oracle", jobs_dir=tmp_path / "audit") == 1.0
    assert runner.run(task, agent="nop", jobs_dir=tmp_path / "audit") == 0.0
    assert (tmp_path / "audit" / "oracle" / "verifier" / "reward.txt").read_text().strip() == "1"
