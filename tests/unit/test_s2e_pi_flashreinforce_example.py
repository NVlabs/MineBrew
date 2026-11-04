from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def _executable(path: Path, source: str) -> None:
    path.write_text(source)
    path.chmod(0o755)


@pytest.mark.parametrize("group,batch,concurrency", [(None, None, None), (4, 16, 8)])
def test_launch_runs_group_flashreinforce(tmp_path, monkeypatch, group, batch, concurrency):
    commands = tmp_path / "bin"
    commands.mkdir()
    for name in ("ray", "apptainer"):
        _executable(commands / name, "#!/bin/sh\nexit 0\n")
    capture = tmp_path / "arguments.json"
    _executable(
        commands / "python3",
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "with open(os.environ['CAPTURE_ARGS'], 'w') as f: json.dump(sys.argv[1:], f)\n",
    )
    dataset = tmp_path / "tasks.jsonl"
    dataset.write_text("{}\n")
    for name, value in {
        "PATH": f"{commands}:{os.environ['PATH']}",
        "MODEL_PATH": str(tmp_path),
        "SAVE_ROOT": str(tmp_path / "output"),
        "PROMPT_DATASET": str(dataset),
        "CAPTURE_ARGS": str(capture),
    }.items():
        monkeypatch.setenv(name, value)
    if group is not None:
        monkeypatch.setenv("GROUP_SIZE", str(group))
        monkeypatch.setenv("PROMPT_BATCH_SIZE", str(batch))
        monkeypatch.setenv("MAX_CONCURRENCY", str(concurrency))
    subprocess.run(["bash", "examples/s2e_pi_flashreinforce/train_rl.sh"], check=True)
    arguments = json.loads(capture.read_text())
    for flag, expected in {
        "--rollout.n_samples_per_prompt": str(group or 16),
        "--rollout.batch_size": str(batch or 64),
        "--rollout.vllm_generate_batch_size": str(concurrency or 8),
        "--algo.advantage.estimator": "dr_grpo",
        "--algo.dynamic_filtering_range": "0",
        "--actor.loss_mode": "flashreinforce",
        "--algo.advantage.is_correction_level": "off",
        "--algo.kl.init_coef": "0",
        "--train.steps_per_rollout": "1",
        "--train.micro_batch_size": "1",
    }.items():
        assert arguments[arguments.index(flag) + 1] == expected
    assert arguments[arguments.index("--algo.dynamic_filtering_range") + 2] == "1"
    assert "--algo.dynamic_filtering_enable" in arguments
    assert arguments[arguments.index("--rollout.save_dir") + 1] == str(tmp_path / "output" / "rollouts")


def test_launch_rejects_a_group_without_a_baseline(tmp_path, monkeypatch):
    dataset = tmp_path / "tasks.jsonl"
    dataset.write_text("{}\n")
    for name, value in {
        "MODEL_PATH": str(tmp_path),
        "PROMPT_DATASET": str(dataset),
        "GROUP_SIZE": "1",
    }.items():
        monkeypatch.setenv(name, value)
    result = subprocess.run(
        ["bash", "examples/s2e_pi_flashreinforce/train_rl.sh"], check=False, capture_output=True, text=True
    )
    assert result.returncode == 1
    assert "GROUP_SIZE" in result.stdout


def _harbor_task(tmp_path: Path) -> None:
    task = tmp_path / "data" / "fix__bug"
    (task / "tests").mkdir(parents=True)
    (task / "tests" / "test.sh").write_text("exit 0\n")
    (task / "instruction.md").write_text("Fix the bug.\n")
    (task / "task.toml").write_text(
        '[environment]\ndocker_image = "debian:12-slim"\nworkdir = "/app"\n'
        'healthcheck = { command = "make seed" }\n'
    )


def test_launch_requires_the_runtime_the_tasks_name(tmp_path, monkeypatch):
    dataset = tmp_path / "tasks.jsonl"
    dataset.write_text(json.dumps({"prompt": "p", "task": json.dumps({"runtime": {"backend": "docker"}})}) + "\n")
    bash = shutil.which("bash")
    commands = tmp_path / "bin"
    commands.mkdir()
    _executable(commands / "apptainer", "#!/bin/sh\nexit 0\n")
    for tool in ("dirname", "head", "grep"):  # everything the launcher runs before its runtime check, but no docker
        (commands / tool).symlink_to(shutil.which(tool))
    for name, value in {
        "PATH": str(commands),
        "MODEL_PATH": str(tmp_path),
        "PROMPT_DATASET": str(dataset),
    }.items():
        monkeypatch.setenv(name, value)
    result = subprocess.run(
        [bash, "examples/s2e_pi_flashreinforce/train_rl.sh"], check=False, capture_output=True, text=True
    )
    assert result.returncode == 1
    assert "require docker in PATH" in result.stdout


def test_prepare_bakes_the_agent_and_keeps_its_install_as_an_init_step(tmp_path, monkeypatch):
    _harbor_task(tmp_path)
    capture = tmp_path / "capture"
    capture.mkdir()
    commands = tmp_path / "bin"
    commands.mkdir()
    _executable(commands / "docker", f'#!/bin/sh\n[ "$1" = build ] && cat > {capture}/Dockerfile\nexit 0\n')
    _executable(
        commands / "apptainer",
        f'#!/bin/sh\ncase "$1" in build) echo sif > "$3";; exec) printf %s "$7" > {capture}/preflight;; esac\n',
    )
    monkeypatch.setenv("PATH", f"{commands}:{os.environ['PATH']}")
    output = tmp_path / "tasks.jsonl"
    prepare = [
        sys.executable, "examples/s2e_pi_flashreinforce/prepare.py",
        "--dataset-dir", str(tmp_path / "data"), "--image-dir", str(tmp_path / "sif"), "--output", str(output),
    ]

    subprocess.run([*prepare, "--build-missing"], check=True, capture_output=True)
    dockerfile = (capture / "Dockerfile").read_text()
    (capture / "Dockerfile").unlink()
    subprocess.run(prepare, check=True, capture_output=True)  # the baked image is found again by its name

    spec = json.loads(json.loads(output.read_text())["task"])
    healthcheck, install = spec["runtime"]["prepare"]
    assert (healthcheck["command"], healthcheck["cwd"]) == ("make seed", "/app")
    assert install["command"].startswith("unset LD_PRELOAD\nP=/opt/polar/pi-1.4.0\n")
    assert dockerfile.startswith("FROM debian:12-slim\nUSER root\n")
    assert dockerfile.endswith(f"RUN <<'POLAR'\n{install['command']}\nPOLAR\n")
    digest = hashlib.sha256(dockerfile.encode()).hexdigest()[:8]
    assert spec["runtime"]["image"] == str(tmp_path / "sif" / f"fix--bug-{digest}.sif")
    assert (capture / "preflight").read_text() == f"test -d /app || exit 1\n{install['command']}"
    assert not (capture / "Dockerfile").exists()


def test_prepare_keeps_docker_images_in_the_docker_store(tmp_path, monkeypatch):
    _harbor_task(tmp_path)
    capture = tmp_path / "capture"
    capture.mkdir()
    commands = tmp_path / "bin"
    commands.mkdir()
    _executable(
        commands / "docker",
        f"""#!/bin/sh
case "$1" in
  build) cat > {capture}/Dockerfile; echo "$3" > {capture}/image;;
  image) grep -qx "$3" {capture}/image 2>/dev/null;;
  run) shift 6; echo "$@" > {capture}/preflight;;
esac
""",
    )
    monkeypatch.setenv("PATH", f"{commands}:/usr/bin:/bin")  # no apptainer
    output = tmp_path / "tasks.jsonl"
    prepare = [
        sys.executable, "examples/s2e_pi_flashreinforce/prepare.py",
        "--runtime", "docker", "--dataset-dir", str(tmp_path / "data"), "--output", str(output),
    ]

    subprocess.run([*prepare, "--build-missing"], check=True, capture_output=True)
    dockerfile = (capture / "Dockerfile").read_text()
    (capture / "Dockerfile").unlink()
    subprocess.run(prepare, check=True, capture_output=True)  # the built image is found again by its tag

    runtime = json.loads(json.loads(output.read_text())["task"])["runtime"]
    digest = hashlib.sha256(dockerfile.encode()).hexdigest()[:8]
    assert (runtime["backend"], runtime["network"]) == ("docker", "bridge")
    assert runtime["image"] == f"minebrew-harbor/fix--bug:{digest}"
    assert (capture / "preflight").read_text().startswith(f"{runtime['image']} -lc test -d /app || exit 1")
    assert not (capture / "Dockerfile").exists()
