from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

EXAMPLE = Path("examples/web_design_pi_flashreinforce")


def _executable(path: Path, source: str) -> None:
    path.write_text(source)
    path.chmod(0o755)


def test_launch_sizes_the_recipe_for_fifty_tasks(tmp_path, monkeypatch):
    commands = tmp_path / "bin"
    commands.mkdir()
    for name in ("ray", "apptainer"):
        _executable(commands / name, "#!/bin/sh\nexit 0\n")
    capture = tmp_path / "arguments.json"
    _executable(
        commands / "python3",
        f"#!{sys.executable}\nimport json, sys\njson.dump(sys.argv[1:], open({str(capture)!r}, 'w'))\n",
    )
    dataset = tmp_path / "tasks.jsonl"
    dataset.write_text("{}\n")
    monkeypatch.setenv("PATH", f"{commands}:{os.environ['PATH']}")
    monkeypatch.setenv("MODEL_PATH", str(tmp_path))
    monkeypatch.setenv("SAVE_ROOT", str(tmp_path / "output"))
    monkeypatch.setenv("PROMPT_DATASET", str(dataset))
    subprocess.run(["bash", str(EXAMPLE / "train_rl.sh")], check=True)
    arguments = json.loads(capture.read_text())
    for flag, expected in {
        "--rollout.batch_size": "8",
        "--rollout.n_samples_per_prompt": "16",
        "--rollout.vllm_generate_batch_size": "8",
        "--train.num_episodes": "10",
        "--actor.adam.lr": "2e-6",
        "--actor.lr_warmup_ratio": "0.03",
        "--train.async_queue_size": "2",
        "--actor.loss_mode": "flashreinforce",
        "--rollout.save_dir": str(tmp_path / "output" / "rollouts"),
    }.items():
        assert arguments[arguments.index(flag) + 1] == expected


def test_prepare_loads_each_tasks_skill_into_pi(tmp_path, monkeypatch):
    commands = tmp_path / "bin"
    commands.mkdir()
    _executable(commands / "docker", "#!/bin/sh\nexit 0\n")  # every image is already built
    monkeypatch.setenv("PATH", f"{commands}:/usr/bin:/bin")
    output = tmp_path / "tasks.jsonl"
    subprocess.run(
        [sys.executable, str(EXAMPLE / "prepare.py"), "--runtime", "docker", "--output", str(output)],
        check=True,
        capture_output=True,
    )

    rows = [json.loads(line) for line in output.read_text().splitlines()]
    assert len(rows) == 50
    skills = set()
    for row in rows:
        spec = json.loads(row["task"])
        upload = next(action for action in spec["runtime"]["prepare"] if action["type"] == "upload_dir")
        skill = upload["target"].removeprefix("/opt/skills/")
        assert Path(upload["source"]) == EXAMPLE.resolve() / "tasks" / skill / spec["metadata"]["task_name"] / "skill"
        assert spec["agent"]["skills_path"] == "/opt/skills"
        assert spec["runtime"]["prepare"][-1]["command"].startswith("unset LD_PRELOAD\n")
        skills.add(skill)
    assert skills == {"microinteractions", "refactoring-ui", "top-design", "ux-heuristics", "web-typography"}
