#!/usr/bin/env python3
"""Materialize the skill2env web-design tasks as Molt RL prompt records for group FlashREINFORCE.

The tasks sit under ``tasks/<skill>/<task>/`` in Harbor layout: ``task.toml``, ``instruction.md``, ``tests/test.sh``,
``environment/Dockerfile``, plus the source skill in ``skill/``, kept out of the image. Every record pairs the
instruction with its complete Polar task specification: an Apptainer or Docker image of the task environment, the pi
harness against the Molt gateway with the task's skill loaded, the ``prefix_merging_exclude_compaction_pi`` trajectory
builder, and the ``harbor`` evaluator, which runs the task's own verifier in the agent's runtime and trains on its raw
reward.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from polar.agent import AgentSpec, create_harness
from polar.rollout.models import TaskSpec

RUNTIME_LAYER = """

USER root
RUN unset LD_PRELOAD FAKETIME FAKETIME_DONT_FAKE_MONOTONIC FAKETIME_NO_CACHE \\
    && if ! test -x /usr/bin/curl || ! test -x /usr/bin/git; then \\
         export DEBIAN_FRONTEND=noninteractive; \\
         apt-get update; \\
         apt-get install -y --no-install-recommends ca-certificates curl git; \\
         rm -rf /var/lib/apt/lists/*; \\
       fi
ENV PATH="/root/.local/bin:${PATH}"
"""
SKILLS_DIR = "/opt/skills"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "tasks",
        help="skill2env output: one folder per skill, each holding Harbor task directories.",
    )
    parser.add_argument(
        "--runtime",
        choices=("apptainer", "docker"),
        default="apptainer",
        help="Task runtime. docker keeps each image in the local Docker store and needs no --image-dir.",
    )
    parser.add_argument("--image-dir", type=Path, help="Directory of the per-task Apptainer SIFs.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-tasks", type=int, default=-1, help="Task cap in stable path order; -1 selects all.")
    parser.add_argument("--task", action="append", default=[], help="Select a task directory name; repeatable.")
    parser.add_argument(
        "--context-window",
        type=int,
        default=73728,
        help="pi context window. pi compacts at window - 16384 (its reserveTokens), here ~56k, so a compacted segment plus "
        "its last turn rarely exceeds the 64k training cap. Keep it <= data.max_len - rollout.max_new_tokens so vLLM never "
        "left-truncates a prompt (the gateway sets truncate_prompt_tokens to that difference).",
    )
    parser.add_argument(
        "--thinking",
        default="medium",
        help="pi thinking level, sent to vLLM as reasoning_effort for the policy's chat template (Qwen3.8 accepts "
        "low|medium|xhigh). At the template default xhigh, reasoning is ~70%% of generated tokens and sessions often run "
        "past an hour.",
    )
    parser.add_argument("--build-missing", action="store_true", help="Build missing task images.")
    parser.add_argument("--force", action="store_true", help="Rebuild selected task images.")
    parser.add_argument("--skip-image-check", action="store_true", help="Skip the task image preflight.")
    parser.add_argument(
        "--memory-mb",
        type=int,
        default=16384,
        help="Host-RAM cap for tasks whose task.toml sets no [environment].memory_mb; one uncapped agent process "
        "once grew to 1.4 TB.",
    )
    args = parser.parse_args()

    use_docker = args.runtime == "docker"
    if not use_docker and args.image_dir is None:
        raise SystemExit("--image-dir is required for the apptainer runtime")
    dataset_dir = args.dataset_dir.expanduser().resolve()
    if not dataset_dir.is_dir():
        raise SystemExit(f"Harbor dataset directory not found: {dataset_dir}")
    task_files = sorted(dataset_dir.glob("*/*/task.toml"))
    if args.task:
        wanted = set(args.task)
        task_files = [path for path in task_files if path.parent.name in wanted]
        missing = sorted(wanted - {path.parent.name for path in task_files})
        if missing:
            raise SystemExit(f"Unknown task(s): {', '.join(missing)}")
    elif args.max_tasks > 0:
        task_files = task_files[: args.max_tasks]
    if not task_files:
        raise SystemExit(f"No Harbor tasks selected under {dataset_dir}")

    docker = shutil.which("docker")
    apptainer = shutil.which("apptainer") or shutil.which("singularity")
    if not use_docker and (args.build_missing or not args.skip_image_check) and not apptainer:
        raise SystemExit("Apptainer is required to build or preflight task images")
    if (use_docker or args.build_missing) and not docker:
        raise SystemExit("Docker is required to build or find task images")

    agent = AgentSpec(
        harness="pi",
        model_name="openai/policy",
        skills_path=SKILLS_DIR,
        settings={"context_window": args.context_window, "thinking": args.thinking},
    )
    # Task clock shims can invalidate package-server certificates during the install.
    install = f"unset LD_PRELOAD\n{create_harness(agent).install_command()}"
    rows = []
    if not use_docker:
        image_dir = args.image_dir.expanduser().resolve()
        image_dir.mkdir(parents=True, exist_ok=True)
    for index, task_file in enumerate(task_files, 1):
        task_dir = task_file.parent
        name = task_dir.name
        config = tomllib.loads(task_file.read_text())
        environment = config.get("environment", {})
        docker_image = environment.get("docker_image")
        instruction_file = task_dir / "instruction.md"
        tests_dir = task_dir / "tests"
        dockerfile = task_dir / "environment" / "Dockerfile"
        for required in (instruction_file, tests_dir / "test.sh", *([] if docker_image else [dockerfile])):
            if not required.exists():
                raise SystemExit(f"Incomplete Harbor task {name}: missing {required}")

        dockerfile_source = dockerfile.read_text() if dockerfile.exists() else ""
        workdirs = re.findall(r"^\s*WORKDIR\s+(.+?)\s*$", dockerfile_source, re.IGNORECASE | re.MULTILINE)
        workdir = environment.get("workdir") or (workdirs[-1].strip("\"'") if workdirs else "/")
        normalized = re.sub(r"[^a-z0-9_.-]+", "-", name.lower().replace("__", "--")).strip("-")
        # Like Harbor, prefer the prebuilt image over the task's Dockerfile. The agent is baked in last, so its
        # INIT install below finds it and does nothing; a new agent pin names a new image.
        source = (
            (f"FROM {docker_image}\n" if docker_image else dockerfile_source).rstrip()
            + "\n"
            + RUNTIME_LAYER.lstrip()
            + f"RUN <<'POLAR'\n{install}\nPOLAR\n"
        )
        digest = hashlib.sha256(source.encode()).hexdigest()[:8]
        if use_docker:
            image = f"minebrew-harbor/{normalized}:{digest}"
            found = (
                subprocess.run([docker, "image", "inspect", image], check=False, capture_output=True).returncode == 0
            )
        else:
            image = image_dir / f"{normalized}-{digest}.sif"
            found = image.is_file() and image.stat().st_size > 0
        if args.force or not found:
            if not args.build_missing:
                raise SystemExit(f"Missing image {image}; rerun with --build-missing")
            image_ref = image if use_docker else f"minebrew-harbor/{normalized}:sif-build"
            context = task_dir if docker_image else dockerfile.parent
            print(f"[{index}/{len(task_files)}] build {name}", flush=True)
            subprocess.run(
                [docker, "build", "--tag", image_ref, "--file", "-", str(context)],
                input=source,
                text=True,
                check=True,
            )
            if not use_docker:
                temporary = image.with_name(f".{image.name}.tmp-{os.getpid()}")
                temporary.unlink(missing_ok=True)
                try:
                    subprocess.run(
                        [apptainer, "build", "--force", str(temporary), f"docker-daemon://{image_ref}"],
                        check=True,
                    )
                    temporary.replace(image)
                    subprocess.run([docker, "image", "rm", image_ref], check=False)
                finally:
                    temporary.unlink(missing_ok=True)
        else:
            print(f"[{index}/{len(task_files)}] reuse {image}")

        if not args.skip_image_check:
            # Read-only and offline, so only a baked agent passes: a missing one fails here, not in every session.
            # Apptainer mounts as the rollout runtime does: the launcher's $HOME would hide a workdir under /root.
            runner = (
                [docker, "run", "--rm", "--read-only", "--network=none", "--user=root", "--entrypoint=sh", image]
                if use_docker
                else [apptainer, "exec", "--no-mount", "home,cwd,tmp", str(image), "sh"]
            )
            subprocess.run([*runner, "-lc", f"test -d {shlex.quote(workdir)} || exit 1\n{install}"], check=True)

        verifier = config.get("verifier", {})
        # Harbor runs the healthcheck before setting up the agent; datasets use it for one-time task setup.
        healthcheck = environment.get("healthcheck")
        setup = [{"type": "exec", "command": healthcheck["command"], "cwd": workdir}] if healthcheck else []
        # The agent trains with the skill the task was built from. pi finds a skill by its folder, which the
        # Agent Skills spec names after the skill; it is uploaded at prepare time, so the image stays skill-free.
        skill_dir = task_dir / config.get("metadata", {}).get("skill_dir", "skill")
        skill_name = re.search(r"^name:\s*['\"]?([\w.-]+)", (skill_dir / "SKILL.md").read_text(), re.MULTILINE)
        if skill_name is None:
            raise SystemExit(f"{skill_dir / 'SKILL.md'} has no frontmatter name")
        setup.append({"type": "upload_dir", "source": str(skill_dir.resolve()), "target": f"{SKILLS_DIR}/{skill_name[1]}"})
        spec = TaskSpec.model_validate(
            {
                "runtime": {
                    "backend": args.runtime,
                    "image": str(image),
                    "prepare": [*setup, {"type": "exec", "command": install}],
                    "env": {**environment.get("env", {}), "HOME": "/root"},
                    # Own network namespace with NAT: concurrent tasks reuse fixed localhost ports (8765, 8080, ...).
                    # Apptainer uses ptp, not bridge: a /32 address routes everything via one gateway, so an agent
                    # scanning its subnet cannot flood the kernel's host-wide ARP table, whose overflow stalls every
                    # connection on the node. Docker only offers its shared bridge.
                    "network": "bridge" if use_docker else "ptp",
                    "allow_internet": True,
                    "workdir": workdir,
                    "memory_mb": environment.get("memory_mb", args.memory_mb),
                    "cpus": environment.get("cpus"),
                },
                "agent": agent,
                "builder": {"strategy": "prefix_merging_exclude_compaction_pi"},
                "evaluator": {
                    "strategy": "harbor",
                    "config": {
                        "tests_dir": str(tests_dir.resolve()),
                        "verifier_timeout": float(verifier.get("timeout_sec", 600.0)),
                    },
                    "env": verifier.get("env", {}),
                    "refresh_runtime": False,
                },
                "metadata": {
                    "task_name": name,
                    "harbor_task": config.get("task", {}),
                    "harbor_metadata": config.get("metadata", {}),
                },
            }
        )
        rows.append({"prompt": instruction_file.read_text().strip(), "task": spec.model_dump_json()})

    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary_output = args.output.with_name(f".{args.output.name}.tmp-{os.getpid()}")
    temporary_output.write_text("".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows))
    temporary_output.replace(args.output)
    print(f"Wrote {len(rows)} Harbor RL records to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
