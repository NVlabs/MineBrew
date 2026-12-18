# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Harbor datasets as rollout tasks.

A Harbor task directory holds ``task.toml``, ``instruction.md``, ``tests/test.sh`` and either a prebuilt
``[environment].docker_image`` or ``environment/Dockerfile``; ``harbor download org/name -o DIR`` exports registry
datasets in this layout. ``read`` returns one task per directory: the instruction, the task's own setup and limits,
the evaluator pointed at the task's own verifier, and the environment its image is built from. ``[dataset] skills``
names a folder inside each task, such as ``environment/skills``: a task that has it gets those Agent Skills installed
into its agent.

A task whose verifier is separate, by ``[verifier] environment_mode`` or a ``[verifier.environment]`` table, is graded
in a second container, as Harbor does it: the image is ``[verifier.environment].docker_image``, else the one
``tests/Dockerfile`` builds, else a fresh copy of the agent's. That container gets no internet when the task says so.
A task that runs more than one container (``environment/docker-compose.yaml``) is left out.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from minebrew.datasets.images import Environment, last_workdir


def read(dataset: dict, limit: int | None = None) -> list[tuple[dict, Environment]]:
    """The first ``limit`` tasks under ``dataset["path"]``, in path order."""
    if not dataset.get("path"):
        raise SystemExit("[dataset] has no path. Set it to the folder that holds the Harbor task folders.")
    root = Path(dataset["path"]).expanduser().resolve()
    task_dirs = sorted(file.parent for file in root.glob("*/task.toml"))
    if not task_dirs:
        raise SystemExit(f"No Harbor tasks under {root}")
    composed = [task_dir for task_dir in task_dirs if any((task_dir / "environment").glob("docker-compose.y*ml"))]
    if len(composed) == len(task_dirs):
        raise SystemExit(f"Every Harbor task under {root} runs more than one container, so MineBrew runs none of them")
    if composed:
        names = ", ".join(task_dir.name for task_dir in composed)
        print(f"[tasks] {len(composed)} left out, each runs more than one container: {names}", flush=True)
    kept = [task_dir for task_dir in task_dirs if task_dir not in composed][:limit]
    tasks = []
    for task_dir in kept:
        try:
            tasks.append(_read(task_dir, dataset.get("skills")))
        except Exception as error:  # a file that is not UTF-8 text, or a table of task.toml in another shape
            raise SystemExit(f"Harbor task {task_dir.name}: {type(error).__name__}: {error}") from None
    return tasks


def _read(task_dir: Path, skills: str | None = None) -> tuple[dict, Environment]:
    name = task_dir.name
    tests_dir = task_dir / "tests"
    for needed in (task_dir / "instruction.md", tests_dir / "test.sh"):  # no test.sh: found at the first grading
        if not needed.exists():
            raise SystemExit(f"Incomplete Harbor task {name}: missing {needed}")
    try:
        config = tomllib.loads((task_dir / "task.toml").read_text())
    except tomllib.TOMLDecodeError as error:
        raise SystemExit(f"Harbor task {name}: task.toml does not parse: {error}") from None
    environment, verifier = config.get("environment", {}), config.get("verifier", {})
    docker_image = environment.get("docker_image")
    dockerfile = task_dir / "environment" / "Dockerfile"

    dockerfile_source = dockerfile.read_text() if dockerfile.exists() else ""
    workdir = last_workdir(dockerfile_source) or "/"
    # Harbor runs the healthcheck before setting up the agent; datasets use it for one-time task setup.
    healthcheck = environment.get("healthcheck")
    task = {
        "instruction": (task_dir / "instruction.md").read_text().strip(),
        "runtime": {
            **_only(environment, "memory_mb", "cpus"),
            "prepare": [{"type": "exec", "command": healthcheck["command"], "cwd": workdir}] if healthcheck else [],
            "env": environment.get("env", {}),
            "workdir": workdir,
            **({"skills": str(task_dir / skills)} if skills and (task_dir / skills).is_dir() else {}),
        },
        "evaluator": {
            "config": {"tests_dir": str(tests_dir), "verifier_timeout": float(verifier.get("timeout_sec", 600.0))},
            "env": verifier.get("env", {}),
        },
        "metadata": {
            "task_name": name,
            "harbor_task": config.get("task", {}),
            "harbor_metadata": config.get("metadata", {}),
        },
    }
    # Like Harbor, prefer the prebuilt image over the task's Dockerfile.
    built = Environment(name, dockerfile_source, dockerfile.parent)
    image = Environment.published(docker_image) if docker_image else built
    own = verifier.get("environment", {})
    if verifier.get("environment_mode", "separate" if own else "shared") == "separate":
        image.verifier = _separate(task, task_dir, config, own)
    return task, image


def _separate(task: dict, task_dir: Path, config: dict, own: dict) -> Environment | None:
    """Point ``task`` at a verifier container of its own; returns that container's image, if the task ships one.

    The evaluator runs the task's collect hooks in the agent's container and copies ``/logs/artifacts`` and the
    task's ``artifacts`` to the same paths in the verifier's. An image the task ships has the tests in it; a fresh
    copy of the agent's image takes them as an upload.
    """
    dockerfile = task_dir / "tests" / "Dockerfile"
    source = dockerfile.read_text() if dockerfile.exists() else ""
    if own.get("docker_image"):
        image = Environment.published(own["docker_image"])
    else:
        image = Environment(f"{task_dir.name}-verifier", source, dockerfile.parent) if source else None
    verifier, limits = config["verifier"], own or config.get("environment", {})
    # Harbor reads the verifier's network from either table: deep-swe sets it on [verifier], others on its environment.
    modes = (verifier.get("network_mode"), own.get("network_mode"))
    offline = "no-network" in modes or own.get("allow_internet") is False
    artifacts = [entry if isinstance(entry, dict) else {"source": entry} for entry in config.get("artifacts", [])]
    task["evaluator"] = {
        **task["evaluator"],
        "config": {
            **task["evaluator"]["config"],
            "collect": [_only(hook, "command", "timeout_sec") for hook in verifier.get("collect", [])],
            "artifacts": [_only(entry, "source", "exclude") for entry in artifacts],
            "upload_tests": image is None,
        },
        "refresh_runtime": True,
        "runtime": {
            **_only(limits, "memory_mb", "cpus"),
            "env": own.get("env", {}),
            "workdir": (last_workdir(source) or "/") if image else task["runtime"]["workdir"],
            **({"allow_internet": False, "network": None} if offline else {}),
        },
    }
    return image


def _only(table: dict, *keys: str) -> dict:
    return {key: table[key] for key in keys if key in table}
