# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""What this machine has, and whether a MineBrew run can start on it.

  mbrew doctor                    a list of checks, each with its fix
  mbrew doctor --json             the facts and the checks, for a script or an agent
  mbrew doctor --path data/sif    also report the free space of a folder that task images or checkpoints go to
  mbrew doctor --harness h.toml --data d.toml --recipe r.toml [--table.key value ...]
                                  also check that this machine can run those three files, as `mbrew train` would
  mbrew doctor --harness ... --data ... --recipe ... --rollout.only
                                  check them for `mbrew rollout`, which trains nothing and takes no GPU for it
  mbrew doctor --harness ... --data ... --recipe ... --nodes 32
                                  check them for a run on 32 nodes, each taken to hold what this one does

The machine checks use only the standard library, so the file also runs before anything is installed:

  python3 minebrew/doctor.py
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import resource
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

STACK = ("minebrew", "torch", "vllm", "ray", "nemo-automodel", "transformers")
OPEN_FILES = 65536  # a run holds a socket and several pipes per session; `mbrew` raises its own limit to this
INOTIFY_INSTANCES = 1024  # some agents hold two each; the kernel default of 128 runs out near 60 sessions
NATIVE_DRIVER = 580  # the first NVIDIA driver that runs CUDA 13 without the image's compat library
CAP_SYS_ADMIN = 21  # the bit of this capability in CapEff; Apptainer needs it to start a sandbox
FREE_GB = 200  # a disk with less free space gets a warning
TASK_IMAGE_GB = 1  # room allowed per task image: half a GB is usual, a few take several
MARKS = {"ok": "✓", "warn": "!", "fail": "✗"}
# What to do where Apptainer lacks CAP_SYS_ADMIN: in a container the user starts, and in a Slurm job.
UNPRIVILEGED = 'Start the container with --privileged, or set backend = "docker" in the harness file.'
UNPRIVILEGED_JOB = (
    "This stops Apptainer in a Docker container. In a Slurm job it is untried, and the job cannot change it: "
    "the first job of docs/slurm.md shows whether sandboxes start."
)
# The launch refuses the two together, and the check of a run with it.
TWO_TASK_SOURCES = (
    "[dataset] and data.task_dataset ({}) are both set, and the tasks read from the dataset would be written over "
    "that file."
)
# The three files of a run, merged in this order: a later one wins.
FILES = {
    "harness": "the agent and the sandbox its tasks run in",
    "data": "the dataset and how its tasks are graded",
    "recipe": "the model, the algorithm, batch sizes and GPU layout",
}


def machine() -> tuple[int, int, bool, int]:
    """What a run's defaults are derived from: the GPUs here, the nodes of the Slurm job, whether Docker answers,
    and the CPU cores."""
    nodes = int(os.environ.get("SLURM_JOB_NUM_NODES") or 1)
    docker = bool(_run("docker", "version", "--format", "{{.Server.Version}}"))
    return len(_gpus()), nodes, docker, os.cpu_count() or 1


def _run(*command: str) -> str | None:
    """What a command prints, or None when it is missing or fails."""
    if not shutil.which(command[0]):
        return None
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _read(path: str) -> str:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def _free_gb(path: str | Path) -> int | None:
    """Free space where ``path`` is or will be: the nearest folder above it that exists."""
    folder = Path(path).expanduser().resolve()
    while not folder.exists():
        folder = folder.parent
    try:
        return shutil.disk_usage(folder).free // 2**30
    except OSError:
        return None


def _gpus() -> list[dict]:
    """The GPUs a run would see: the ones nvidia-smi lists, less those CUDA_VISIBLE_DEVICES leaves out."""
    fields = "index,name,memory.total,driver_version"
    query = ("nvidia-smi", "--format=csv,noheader,nounits")
    # Older drivers do not know compute_cap and reject the whole query.
    listing = _run(*query, f"--query-gpu={fields},compute_cap") or _run(*query, f"--query-gpu={fields}") or ""
    gpus = []
    for line in listing.splitlines():
        index, name, memory, driver, *capability = (field.strip() for field in line.split(","))
        gpus.append(
            {
                "index": int(index),
                "name": name,
                "memory_gb": round(int(memory) / 1024),
                "driver": driver,
                "compute_capability": float(capability[0]) if capability else None,
            }
        )
    visible = os.environ.get("CUDA_VISIBLE_DEVICES")
    if visible is None:
        return gpus
    if visible in ("", "-1", "NoDevFiles"):  # the values that hide every GPU
        return []
    # Only a list of indices is read. GPUs named another way, by UUID, are all counted.
    indices = [word for word in visible.replace(" ", "").split(",") if word]
    return [gpu for gpu in gpus if str(gpu["index"]) in indices] if all(map(str.isdigit, indices)) else gpus


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _version(package: str) -> str | None:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def probe(paths: list[str] | None = None) -> dict:
    """The facts, read without changing anything."""
    docker_root = _run("docker", "info", "--format", "{{.DockerRootDir}}")
    # A folder asked for by name has to be there: the space above a missing one is another disk's.
    asked = {path: _free_gb(path) if Path(path).expanduser().is_dir() else None for path in paths or []}
    places = {".": _free_gb("."), **asked}
    if docker_root and Path(docker_root).exists():  # inside a container the daemon's folder is not visible
        places[docker_root] = _free_gb(docker_root)
    memory = _read("/proc/meminfo").split("MemTotal:")[-1].split()
    capabilities = _read("/proc/self/status").split("CapEff:")[-1].split()
    return {
        "system": {
            "os": platform.platform(),
            "arch": platform.machine(),
            "cpus": os.cpu_count(),
            "memory_gb": int(memory[0]) // 2**20 if memory else None,
            "container": Path("/.dockerenv").exists() or Path("/run/.containerenv").exists(),
            "slurm": bool(shutil.which("sbatch")),
            "slurm_job": "SLURM_JOB_ID" in os.environ,
            "slurm_job_nodes": int(os.environ.get("SLURM_JOB_NUM_NODES") or 1),
            "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
        },
        "gpus": _gpus(),
        "docker": {
            "client": bool(shutil.which("docker")),
            "daemon": _run("docker", "version", "--format", "{{.Server.Version}}"),
            "nvidia_runtime": "nvidia" in (_run("docker", "info", "--format", "{{json .Runtimes}}") or ""),
        },
        "apptainer": (_run("apptainer", "--version") or "").removeprefix("apptainer version ") or None,
        "enroot": bool(shutil.which("enroot")),
        "buildah": bool(shutil.which("buildah")),
        "limits": {
            "open_files": resource.getrlimit(resource.RLIMIT_NOFILE)[1],
            "inotify_instances": int(_read("/proc/sys/fs/inotify/max_user_instances") or 0) or None,
            "cgroup_memory_delegated": "memory" in _read("/sys/fs/cgroup/cgroup.subtree_control").split(),
            "cap_sys_admin": bool(capabilities) and bool(int(capabilities[0], 16) >> CAP_SYS_ADMIN & 1),
        },
        "free_gb": places,
        "stack": {package: _version(package) for package in STACK},
    }


def check(facts: dict) -> list[dict]:
    """What the facts mean for a run. Each finding has a level (ok, warn, fail), what was found, and a fix."""
    found = []

    def note(level: str, name: str, detail: str, fix: str = "") -> None:
        found.append({"level": level, "name": name, "detail": detail, "fix": fix})

    system, gpus, docker, limits = facts["system"], facts["gpus"], facts["docker"], facts["limits"]
    inside = system["container"] or facts["stack"]["minebrew"] is not None
    login_node = system["slurm"] and not gpus and not docker["daemon"]

    if system["arch"] == "x86_64":
        note("ok", "cpu", f"{system['cpus']} cores, {system['memory_gb']} GB memory, x86_64")
    else:
        note("fail", "cpu", f"{system['arch']}", "The image and the agent installers are built for x86_64 only.")

    if login_node:
        fix = "This looks like a Slurm login node. Run the check on a compute node, inside the image (docs/slurm.md)."
        note("fail", "gpu", "no GPU and no Docker daemon, on a machine with sbatch", fix)
    elif not gpus and system["cuda_visible_devices"] is not None:
        detail = f"none with CUDA_VISIBLE_DEVICES={system['cuda_visible_devices']!r}"
        note("fail", "gpu", detail, "Unset it, or set it to indices that nvidia-smi lists.")
    elif not gpus:
        note("fail", "gpu", "nvidia-smi lists no GPU", "Install the NVIDIA driver, or start the container with --gpus all.")
    else:
        names = sorted({gpu["name"] for gpu in gpus})
        detail = f"{len(gpus)} x {' / '.join(names)}, {min(gpu['memory_gb'] for gpu in gpus)} GB each"
        if len(gpus) < 2:
            fix = (
                "Enough for `mbrew rollout`. Training needs at least two GPUs: one serves the policy while the "
                "other trains it. A check with the three files holds a run against this."
            )
            note("warn", "gpu", detail, fix)
        else:
            note("ok", "gpu", detail)
        capability = min((gpu["compute_capability"] or 0) for gpu in gpus)
        if 0 < capability < 8:
            note("fail", "gpu architecture", f"compute capability {capability}", "The stack is built for 8.0 (A100) and newer.")
        elif 0 < capability < 9:
            note("warn", "gpu architecture", f"compute capability {capability}", "Fine for dense models. Expert-parallel MoE training needs 9.0 (H100) or newer.")
        driver = int(gpus[0]["driver"].split(".")[0])
        if driver < NATIVE_DRIVER:
            fix = (
                f"Below {NATIVE_DRIVER}, the first driver that runs CUDA 13. The image's entrypoint then switches on "
                "its CUDA compat library, made for data-center GPUs. See whether it took: "
                "python -c 'import torch; print(torch.cuda.is_available())'"
            )
            note("warn", "driver", gpus[0]["driver"], fix)
        else:
            note("ok", "driver", gpus[0]["driver"])

    if docker["daemon"]:
        note("ok", "docker", f"daemon {docker['daemon']}")
        if not inside and not docker["nvidia_runtime"]:
            fix = (
                "Install nvidia-container-toolkit, run `sudo nvidia-ctk runtime configure --runtime=docker`, "
                "restart Docker."
            )
            note("fail", "docker gpu runtime", "no nvidia runtime", fix)
    elif inside and facts["apptainer"]:
        note("warn", "docker", "no daemon reachable", "Fine under Slurm, where task images are built with buildah. Elsewhere mount /var/run/docker.sock.")
    elif not login_node and docker["client"]:
        fix = "Start Docker, or add this user to the docker group. In a container, mount /var/run/docker.sock."
        note("fail", "docker", "no daemon reachable", fix)
    elif not login_node:
        note("fail", "docker", "not installed", "Install Docker and add this user to the docker group.")

    if inside:
        if not facts["apptainer"]:
            note("warn", "apptainer", "not found", "Only the docker runtime is usable; set backend = \"docker\" in the harness file.")
        elif not limits["cap_sys_admin"]:
            detail = f"{facts['apptainer']}, and it cannot start a sandbox here: the container lacks CAP_SYS_ADMIN"
            note("warn", "apptainer", detail, UNPRIVILEGED_JOB if system["slurm_job"] else UNPRIVILEGED)
        else:
            note("ok", "apptainer", facts["apptainer"])
            if not limits["cgroup_memory_delegated"]:
                # A job cannot create cgroups, so the runtime passes Apptainer no --memory there. Elsewhere it does.
                if system["slurm_job"]:
                    fix = (
                        "In a Slurm job a sandbox runs without a memory cap. "
                        "If a node runs short of memory, lower rollout.vllm_generate_batch_size."
                    )
                else:
                    fix = (
                        "With runtime.memory_mb set, Apptainer is still asked for the cap, so a sandbox gets it or "
                        'fails to start. If sessions fail at their start, set backend = "docker" in the harness file.'
                    )
                note("warn", "task memory limits", "cgroup memory control is not delegated", fix)
        missing = [package for package, version in facts["stack"].items() if version is None]
        versions = ", ".join(f"{package} {version}" for package, version in facts["stack"].items() if version)
        if missing:
            note("fail", "stack", f"missing {', '.join(missing)}", "Run inside the MineBrew image.")
        else:
            note("ok", "stack", versions)
        # Judged here only: a host shell's limit is not what a container or a job gets.
        if limits["open_files"] < OPEN_FILES:
            fix = (
                f"Start the container with --ulimit nofile={OPEN_FILES}:{OPEN_FILES}. "
                "In a Slurm job it is the node's hard limit, which an admin raises."
            )
            note("fail", "open files", str(limits["open_files"]), fix)
        else:
            note("ok", "open files", str(limits["open_files"]))

    instances = limits["inotify_instances"]
    if instances and instances < INOTIFY_INSTANCES:
        note("warn", "inotify instances", str(instances), "Agents that watch files stop starting near 60 sessions: sudo sysctl fs.inotify.max_user_instances=8192")

    for place, free in facts["free_gb"].items():
        if free is None:
            fix = "Create it, or mount it into the container (-v), and check again."
            note("warn", f"disk {place}", "no such folder", fix)
        elif free >= FREE_GB:
            note("ok", f"disk {place}", f"{free} GB free")
        else:
            fix = (
                "The image is 46 GB, a task image about half a GB, "
                "a resumable checkpoint about six times the model's weights."
            )
            note("warn", f"disk {place}", f"{free} GB free", fix)
    return found


def check_run(facts: dict, files: list[str], overrides: list[str], nodes: int | None = None) -> list[dict]:
    """What a run of these three files needs, against the facts. Stops at the first thing the rest depends on.

    ``nodes`` is the number of nodes the run will have, by default those of the Slurm job this is in. Each is taken
    to hold what this one does.

    Nothing is built or started: the tasks are read and their images named, as the launch would, and the count
    of images still to build is reported. ``facts["run"]`` gets the numbers.
    """
    found = []

    def note(level: str, name: str, detail: str, fix: str = "") -> list[dict]:
        found.append({"level": level, "name": name, "detail": detail, "fix": fix})
        return found

    try:
        from minebrew import config, datasets
        from minebrew.run import gpus_needed
    except ImportError as error:
        return note("fail", "run", f"the MineBrew stack does not import: {error}", "Check a run inside the MineBrew image.")
    nodes, here = nodes or facts["system"]["slurm_job_nodes"], len(facts["gpus"])
    try:
        machine = config.Machine(here, nodes, bool(facts["docker"]["daemon"]), facts["system"]["cpus"] or 1)
        cfg = config.load(files, overrides, machine)
    except SystemExit as error:
        fix = "Correct the file or the key it names. `mbrew help <table>` lists the keys of a table."
        fix += " A recipe sized for a Slurm job is checked with --nodes N." if nodes == 1 else ""
        return note("fail", "config", str(error), fix)
    if cfg.dataset and cfg.data.task_dataset is not None:  # a check places no task file, so a set one is the user's
        return note("fail", "config", TWO_TASK_SOURCES.format(cfg.data.task_dataset), "Remove one of the two.")
    note("ok", "config", "the three files make a run")

    engines, training = gpus_needed(cfg)
    several = f" on {nodes} nodes like this one" if nodes > 1 else ""
    facts["run"] = {"nodes": nodes, "gpus": {"engines": engines, "training": training}}
    split = f"{engines} to serve the policy, {training} to train it"
    if not several and cfg.actor.num_nodes > 1:
        detail = f"{engines + training} across nodes ({split}); this node has {here}"
        note("ok", "run gpus", detail, "Add --nodes N to hold them against N nodes like this one.")
    elif engines + training > here * nodes:
        fix = "Lower vllm.num_engines or actor.num_gpus_per_node in the recipe."
        fix += "" if several else " For a run on several nodes, add --nodes N."
        note("fail", "run gpus", f"{engines + training} asked for ({split}), {here * nodes}{several or ' here'}", fix)
    else:
        note("ok", "run gpus", f"{engines + training} of {here * nodes}{several}: {split}")

    name = cfg.actor.model_name_or_path  # read as written, as the launch reads it: no ~ is expanded
    if Path(name).is_dir():
        if (Path(name) / "config.json").is_file():
            note("ok", "model", name)
        else:
            fix = "Name the folder that holds the checkpoint's config.json and weights."
            note("fail", "model", f"{name}: no config.json in it", fix)
    elif name.startswith(("/", ".", "~")):
        fix = "Set actor.model_name_or_path to the checkpoint's folder, written in full, or to its Hugging Face id."
        note("fail", "model", f"no folder {name}", fix)
    else:
        env = {**cfg.env, **os.environ}
        cache = Path(env.get("HF_HUB_CACHE") or Path(env.get("HF_HOME") or "~/.cache/huggingface", "hub")).expanduser()
        # As huggingface_hub reads them: TRANSFORMERS_OFFLINE where HF_HUB_OFFLINE is empty, and four values mean on.
        variable = "HF_HUB_OFFLINE" if env.get("HF_HUB_OFFLINE") else "TRANSFORMERS_OFFLINE"
        typo = ""
        if "/" in name and Path(name).parent.is_dir():  # without a slash the parent is the current folder
            typo = f"{Path(name).parent}/ is a folder, so this looks like a local path that is mistyped: correct it. "
        if any((cache / f"models--{name.replace('/', '--')}" / "snapshots").glob("*/config.json")):
            note("ok", "model", f"{name}, in the Hugging Face cache {cache}")
        elif env.get(variable, "").upper() in {"1", "ON", "YES", "TRUE"}:
            fix = f"Download it into that cache, or unset {variable}: with it set nothing is downloaded."
            if typo:
                fix = f"{typo}Read as a Hugging Face id, it has to be in that cache while {variable} is set."
            note("fail", "model", f"{name}, not in the Hugging Face cache {cache}, and {variable} is set", fix)
        elif typo:
            fix = f"{typo}Read as a Hugging Face id, it is downloaded at the first launch."
            note("warn", "model", f"no folder {name}, and no such model in the Hugging Face cache {cache}", fix)
        else:
            fix = "Downloaded at the first launch. A gated model needs HF_TOKEN."
            note("ok", "model", f"{name}, not in the Hugging Face cache {cache}", fix)

    try:  # about 15 seconds, and it saves a launch that fails once the engines have loaded
        with contextlib.redirect_stdout(sys.stderr):
            from vllm.reasoning import ReasoningParserManager
            from vllm.tool_parsers import ToolParserManager
        parsers = {"tool_call_parser": ToolParserManager.list_registered(), "reasoning_parser": ReasoningParserManager.list_registered()}
    except Exception:
        parsers = {}
    for key, known in parsers.items():
        chosen = getattr(cfg.vllm, key)
        if chosen and chosen not in known:
            note("fail", f"vllm.{key}", f"this vLLM has no {chosen!r}", f"It has: {', '.join(sorted(known))}")
        elif chosen:
            note("ok", f"vllm.{key}", chosen)

    if cfg.runtime.backend == "apptainer" and not facts["limits"]["cap_sys_admin"]:
        detail = "apptainer cannot start a sandbox here: the container lacks CAP_SYS_ADMIN"
        # Seen in a Docker container without --privileged. In a Slurm job nobody has tried it, so it only warns.
        if facts["system"]["slurm_job"]:
            note("warn", "runtime.backend", detail, UNPRIVILEGED_JOB)
        else:
            note("fail", "runtime.backend", detail, UNPRIVILEGED)

    count = to_build = None
    try:  # the tasks as the launch reads them; readers and plugins are the user's code and may raise anything
        with contextlib.redirect_stdout(sys.stderr):
            if cfg.dataset:
                planned, store = datasets.plan(cfg.task_tables, cfg.data.max_samples)
                images = {image.name for _, built in planned for image in built}
                to_build = sum(not store.has(image) for image in images)
                count = len(planned)
                detail = f"{_count(count, 'task')}; {to_build} of {_count(len(images), 'image')} still to build"
                facts["run"] |= {"tasks": count, "images": len(images), "images_to_build": to_build}
            elif Path(cfg.data.task_dataset or "").is_file():
                tasks = datasets.read_jsonl(cfg.data.task_dataset, cfg.data.max_samples)
                datasets.check(tasks)
                count, detail = len(tasks), f"{_count(len(tasks), 'task')} in {cfg.data.task_dataset}"
                facts["run"]["tasks"] = count
    except (SystemExit, Exception) as error:
        said = f"{type(error).__name__}: {error}"
        if isinstance(error, SystemExit):  # MineBrew stops with a message, a plugin maybe with a number or nothing
            code = error.code
            said = code if code and isinstance(code, str) else f"a reader or plugin called sys.exit({code or ''})"
        return note("fail", "tasks", said, "A launch stops on it too: correct what it names.")
    # The trainer's own count: with train.steps_per_rollout a step takes rollout.batch_size tasks, without it
    # train.batch_size sessions. A rollout has no step, and its config may hold values that training refuses.
    per_step, key = cfg.rollout.batch_size, "rollout.batch_size"
    if not cfg.train.steps_per_rollout and not cfg.rollout.only:
        per_step, key = -(-cfg.train.batch_size // cfg.rollout.n_samples_per_task), "train.batch_size"
    if count is None:
        detail = f"no file {cfg.data.task_dataset}" if cfg.data.task_dataset else "no [dataset] table"
        fix = "Add [dataset] to the data file (format and path), or point data.task_dataset at a file of tasks."
        note("fail", "tasks", detail, fix)
    elif not cfg.rollout.only and count < per_step:
        detail += f". A training step takes {_count(per_step, 'task')}, so `mbrew train` would train nothing"
        note("fail", "tasks", detail, f"Add tasks or lower {key}. For `mbrew rollout`, check with --rollout.only.")
    else:
        fix = f"Built at the first launch, {cfg.runtime.build_workers} at a time (runtime.build_workers)."
        note("ok", "tasks", detail, fix if to_build else "")
    if to_build and cfg.runtime.image_builder == "docker" and not facts["docker"]["daemon"]:
        fix = "Mount /var/run/docker.sock into the container, or set runtime.image_builder = \"buildah\"."
        note("fail", "task images", f"{to_build} to build and no Docker daemon", fix)
    elif to_build and cfg.runtime.image_builder == "buildah" and not facts["buildah"]:
        fix = 'Use a MineBrew image with buildah, or set runtime.image_builder = "docker" if a daemon is available.'
        note("fail", "task images", f"{to_build} to build and no buildah on PATH", fix)
    if cfg.dataset and cfg.runtime.backend == "apptainer" and cfg.runtime.image_dir:
        facts["free_gb"][cfg.runtime.image_dir] = free = _free_gb(cfg.runtime.image_dir)
        if free is None or free >= to_build * TASK_IMAGE_GB:
            note("ok", "task image folder", f"{cfg.runtime.image_dir}, {free} GB free")
        else:
            detail = f"{cfg.runtime.image_dir}, {free} GB free for {_count(to_build, 'image')} to build"
            need = f"Allowing {TASK_IMAGE_GB} GB an image, that is {to_build * TASK_IMAGE_GB} GB."
            note("warn", "task image folder", detail, f"{need} Point runtime.image_dir at a larger disk.")

    cap, memory = cfg.runtime.memory_mb, facts["system"]["memory_gb"]
    groups = cfg.rollout.vllm_generate_batch_size
    if count is not None:  # no more groups run at once than the run has tasks to send: each once, or once an episode
        groups = min(groups, count * (1 if cfg.rollout.only else cfg.train.num_episodes))
    facts["run"]["sandboxes_at_once"] = sandboxes = groups * cfg.rollout.n_samples_per_task
    # A task group runs whole on its gateway's node, and Ray spreads the gateways over the nodes. The share is the
    # even one: a gateway whose tasks run long holds more.
    spread = min(nodes, cfg.rollout.gateway_count)
    share = -(-groups // spread) * cfg.rollout.n_samples_per_task
    detail = f"{sandboxes} at once ({_count(groups, 'task group')} of {cfg.rollout.n_samples_per_task})"
    detail += f", about {share} on a node that runs a gateway ({spread} of {nodes} nodes)" if several else ""
    if cap and memory and share * cap / 1024 > memory:
        detail += f", up to {cap / 1024:g} GB each: {share * cap // 1024} GB against {memory} GB of memory"
        note("warn", "sandboxes", detail, "The cap is a ceiling, not what a task takes. If the host runs short, lower rollout.vllm_generate_batch_size.")
    else:
        note("ok", "sandboxes", detail + (f", up to {cap / 1024:g} GB each" if cap else ", no memory cap"))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mbrew doctor", description=__doc__, formatter_class=argparse.RawTextHelpFormatter, allow_abbrev=False
    )
    parser.add_argument("--json", action="store_true", help="print the facts and the checks as JSON")
    parser.add_argument("--path", action="append", metavar="DIR", help="a folder whose free space matters; may repeat")
    for name, content in FILES.items():
        parser.add_argument(f"--{name}", metavar="TOML", help=content)
    parser.add_argument(
        "--out", metavar="DIR", help="taken as `mbrew train` takes it and left alone: a check writes nothing"
    )
    parser.add_argument(
        "--nodes",
        type=int,
        metavar="N",
        help="the nodes the run will have, each taken to hold what this one does (default: this Slurm job's, or 1)",
    )
    args, overrides = parser.parse_known_args(argv)
    files = [getattr(args, name) for name in FILES]
    if (any(files) or args.out or args.nodes is not None) and not all(files):
        parser.error(f"a run is checked with all three files: {', '.join(f'--{name}' for name in FILES)}")
    if overrides and not all(files):
        parser.error(f"unrecognized arguments: {' '.join(overrides)}")
    if args.nodes is not None and args.nodes < 1:
        parser.error("--nodes takes the number of nodes, 1 or more")
    facts = probe(args.path)
    findings = check(facts)
    if all(files):
        findings += check_run(facts, files, overrides, args.nodes)
    failed = sum(finding["level"] == "fail" for finding in findings)
    if args.json:
        print(json.dumps({"facts": facts, "checks": findings}, indent=2))
    else:
        width = max(len(finding["name"]) for finding in findings)
        gap = f"\n    {'':<{width}}  "  # under the detail, for its further lines and the fix
        for finding in findings:
            lines = [*finding["detail"].splitlines(), *([finding["fix"]] if finding["fix"] else [])]
            print(f"  {MARKS[finding['level']]} {finding['name']:<{width}}  {gap.join(lines)}")
        print(f"\n{'Ready to brew.' if not failed else f'{failed} thing(s) to fix before a run can start.'}")
    return int(failed > 0)


if __name__ == "__main__":
    sys.exit(main())
