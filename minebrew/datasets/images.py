# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Task images with the agent baked in.

A reader names what each task's environment is built from: a Dockerfile, or a published image. ``plan`` adds the
task's agent to it, or every agent of its pool, and names the image that results. ``build`` builds the ones the
run's store lacks: the local Docker store, or a folder of Apptainer SIF files. An image is named by a hash of what
builds it, so one that exists is up to date, and tasks with the same environment share one. Missing images are
built ``workers`` at a time; a task whose image cannot be built is left out.

Only the ``docker`` and ``apptainer`` backends have a store. Any other backend brings its own images: each task
names one, and nothing is built.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from minebrew.harness import AgentSpec, create_harness
from minebrew.task import TaskSpec

Planned = list[tuple[TaskSpec, list["Image"]]]
# Every command of a session runs with bash, so an image without it is stopped at its check.
NEEDS_BASH = (
    "command -v bash >/dev/null || { echo 'No bash in the image. MineBrew runs every command with bash.'; exit 1; }"
)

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


@dataclass
class Environment:
    """What a task's image is built from, before the agent is added."""

    name: str  # labels the image in the store
    dockerfile: str  # Dockerfile text
    context: Path | None = None  # Docker build context; a Dockerfile that copies nothing needs none
    verifier: Environment | None = None  # the image a separate verifier grades in, when the task ships one

    @classmethod
    def published(cls, image: str) -> Environment:
        """An image that Docker can pull, named after its repository."""
        return cls(re.split("[:@]", image.rsplit("/", 1)[-1])[0], f"FROM {image}\n")


@dataclass
class Image:
    """A task image and what builds it."""

    name: str  # ends in a hash of `source`, so an image that exists under this name is up to date
    source: str  # Dockerfile text
    context: Path | None  # Docker build context
    check: str  # shell that passes only in a usable image: it has bash and the workdir, and the agent is baked in


def last_workdir(dockerfile: str) -> str | None:
    """Where a Dockerfile leaves its commands: its last ``WORKDIR``, or None when it names none."""
    workdirs = re.findall(r"^\s*WORKDIR\s+(.+?)\s*$", dockerfile, re.IGNORECASE | re.MULTILINE)
    return workdirs[-1].strip("\"'") if workdirs else None


def open_store(
    backend: str | None, image_dir: str | None, builder: str = "docker", mirror: str | None = None
) -> DockerStore | SifStore | None:
    """Where the images of a run with this ``[runtime]`` are kept, and what builds them.

    None for a backend other than docker and apptainer: it brings its own images.
    """
    if backend not in ("docker", "apptainer"):
        return None
    if backend == "apptainer" and not image_dir:
        raise SystemExit("The apptainer runtime needs runtime.image_dir for its SIF files")
    if builder not in ("docker", "buildah") or (backend, builder) == ("docker", "buildah"):
        raise SystemExit(f"runtime.image_builder is docker, or buildah for apptainer; not {builder!r} for {backend}")
    if mirror and builder != "buildah":
        raise SystemExit("runtime.registry_mirror is read by the buildah builder; a Docker daemon is set up with its own")
    return DockerStore() if backend == "docker" else SifStore(image_dir, builder, mirror)


def plan(task: dict, environment: Environment, store: DockerStore | SifStore | None) -> tuple[TaskSpec, list[Image]]:
    """``task`` with the images it runs on: its environment plus its agent, and its verifier's.

    Without a store the task names the image its backend starts, and there is none to build.
    """
    install = _install(json.dumps(task.get("agent", {}), sort_keys=True))
    runtime, built = task["runtime"], []
    if store:
        if not environment.dockerfile.strip():  # only a backend that brings its own images needs neither
            raise ValueError("no Dockerfile and no published image to build its image from")
        # An agent with nothing to install, one the environment already holds or a plain command, adds no layer.
        layer = f"RUN <<'MINEBREW'\n{install}\nMINEBREW\n" if install else ""
        source = environment.dockerfile.rstrip() + RUNTIME_LAYER + layer
        built.append(
            Image(
                name=store.name(_label(environment.name), hashlib.sha256(source.encode()).hexdigest()[:8]),
                source=source,
                context=environment.context,
                check=f"{NEEDS_BASH}\ntest -d {shlex.quote(runtime.get('workdir') or '/')} || exit 1\n{install}",
            )
        )
    elif not runtime.get("image"):
        raise ValueError(
            f"no runtime.image. The backend {runtime['backend']!r} brings its own images, so each task names one"
        )
    # The agent is baked in last, so its install step in every session finds it and does nothing; a new agent
    # pin names a new image. An image the backend brings may lack the agent: the step then installs it.
    runtime = {
        **runtime,
        "image": built[0].name if store else runtime["image"],
        "prepare": [*runtime.get("prepare", []), *([{"type": "exec", "command": install}] if install else [])],
        "env": {**runtime.get("env", {}), "HOME": "/root"},
    }
    evaluator = task["evaluator"]
    if "runtime" in evaluator:  # a separate verifier: its own image as it is, or a fresh copy of the agent's
        grader, verifier = evaluator["runtime"], environment.verifier
        if store and verifier:
            digest = hashlib.sha256(verifier.dockerfile.encode()).hexdigest()[:8]
            built.append(
                Image(
                    name=store.name(_label(verifier.name), digest),
                    source=verifier.dockerfile,
                    context=verifier.context,
                    check=f"{NEEDS_BASH}\ntest -d {shlex.quote(grader.get('workdir') or '/')}",
                )
            )
        image = built[-1].name if store else grader.get("image") or runtime["image"]
        evaluator = {**evaluator, "runtime": {**grader, "image": image}}
    return TaskSpec.model_validate({**task, "runtime": runtime, "evaluator": evaluator}), built


def build(tasks: Planned, store: DockerStore | SifStore | None, workers: int = 1) -> list[TaskSpec]:
    """The tasks whose images exist, after building the missing ones."""
    missing = {image.name: image for _, built in tasks for image in built if not store.has(image.name)}
    print(f"[tasks] {len(tasks)} tasks, {len(missing)} images to build", flush=True)
    failures = {}
    pool = ThreadPoolExecutor(workers)
    try:
        builds = {pool.submit(store.build, image): image for image in missing.values()}
        for count, build in enumerate(as_completed(builds), 1):
            image, error = builds[build], build.exception()
            if error:
                failures[image.name] = str(error)
            print(f"[tasks] {'failed' if error else 'built'} {count}/{len(missing)}: {image.name}", flush=True)
    finally:
        pool.shutdown(cancel_futures=True)  # on Ctrl-C the queued builds are dropped
    usable = [task for task, built in tasks if not any(image.name in failures for image in built)]
    if failures:
        # A task without an image is left out of this run; the next launch tries its build again.
        print(
            f"[tasks] {len(tasks) - len(usable)} of {len(tasks)} tasks are left out, their images failed to build: "
            f"{', '.join(sorted(failures))}\n[tasks] the first error:\n{next(iter(failures.values()))}",
            flush=True,
        )
    if not usable:
        raise SystemExit("No task image could be built")
    return usable


def _label(name: str) -> str:
    """``name`` as an image label."""
    return re.sub(r"[^a-z0-9_.-]+", "-", name.lower().replace("__", "--")).strip("-")


@cache
def _install(agent: str) -> str:
    """The shell that installs an agent, or every agent of a pool, given as JSON. Empty when none needs it."""
    agents = json.loads(agent)
    installs = set()
    for spec in map(AgentSpec.model_validate, agents if isinstance(agents, list) else [agents]):
        installs.add(create_harness(spec).install_command())
    installs.discard(None)
    # Task clock shims can invalidate package-server certificates during the install. The installs are sorted, so
    # the order a pool is listed in does not name a new image. Each one must pass: without the exit, the last
    # alone would decide whether a build and its image check succeed.
    return "unset LD_PRELOAD\n" + " || exit 1\n".join(sorted(installs)) if installs else ""


def _tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise SystemExit(f"{name} is not in PATH")
    return path


def _run(command: list[str], failure: str, input: str | None = None) -> None:
    """Run one build step quietly. If it fails, the error is ``failure`` and the end of what the step printed."""
    step = subprocess.run(
        command, input=input, text=True, check=False, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    if step.returncode:
        # A builder repeats the command of the step that failed; a long one would be all that is left of the end.
        lines = (line if len(line) < 400 else f"{line[:200]} ... {line[-100:]}" for line in step.stdout.splitlines())
        raise RuntimeError(f"{failure}\n{chr(10).join(lines)[-2000:].rstrip()}")


def _docker_build(tag: str, image: Image) -> None:
    context = ["--file", "-", str(image.context)] if image.context else ["-"]
    _run([_tool("docker"), "build", "--tag", tag, *context], f"docker build of {tag} failed", input=image.source)


# apt drops to its own user to download, which a single-uid mapping does not allow; enroot sets the same for itself.
_APT_AS_ROOT = (
    'RUN if [ -d /etc/apt/apt.conf.d ]; then echo \'APT::Sandbox::User "root";\' '
    "> /etc/apt/apt.conf.d/99minebrew-sandbox; fi\n"
)
_BUILDAH = ("--storage-driver", "vfs")  # the one storage driver that mounts nothing


def _for_buildah(source: str) -> str:
    """``source`` as buildah 1.33 builds it under a single-uid mapping: no heredoc ``RUN``, and apt runs as root."""

    def script(heredoc: re.Match) -> str:
        # `RUN <<'EOF'` is a shell script. `RUN mkdir -p /x && python - <<'PY'` feeds the text to python, the
        # command the heredoc is written on: `<&3` lands there, and the commands before it read nothing. The
        # group is in parentheses: in braces, dash and busybox drop the `<&3` of a reader that is itself in
        # parentheses. A backslash that ends the last line before the heredoc continues onto nothing here.
        reader = re.sub(r"(\\\n\s*)+$", "", heredoc.group(1)).strip() or "sh"
        text = base64.b64encode(heredoc.group(3).encode()).decode()
        return f"RUN echo {text} | base64 -d | ( {reader} <&3 ) 3<&0 < /dev/null\n"

    # The command before the heredoc may run over several lines, each ending in a backslash.
    heredoc_run = r"(?ms)^RUN ((?:\\\n|[^\n<])*)<<'(\w+)'\n(.*?\n)\2\n"
    lines, continued = [], False
    for line in re.sub(heredoc_run, script, source).splitlines(keepends=True):
        lines.append(line)
        if not continued and re.match(r"\s*FROM\s", line, re.IGNORECASE):
            lines.append(_APT_AS_ROOT)
        continued = line.rstrip().endswith("\\")
    return "".join(lines)


def _registries(mirror: str | None) -> str:
    """buildah's registries: as Docker does, an image name without a registry is one of Docker Hub."""
    conf = 'unqualified-search-registries = ["docker.io"]\n'
    if mirror:
        # Docker Hub limits how often an address may pull. The mirror is asked first, the hub for what it lacks.
        conf += f'[[registry]]\nlocation = "docker.io"\n[[registry.mirror]]\nlocation = "{mirror}"\n'
    return conf


def _buildah_build(tag: str, image: Image, archive: Path, mirror: str | None = None) -> None:
    """Build ``image`` without a Docker daemon and save it as an OCI archive, which Apptainer converts.

    For a launcher that is the root of an unprivileged container, as under Slurm's Pyxis, where no daemon runs.
    Each build has a store of its own, gone with it: builds that share one wait for its lock while another copies
    a layer, so they run one at a time.
    """
    with tempfile.TemporaryDirectory(prefix="minebrew-build-") as scratch:
        buildah = [_tool("buildah"), *_BUILDAH, "--root", f"{scratch}/root", "--runroot", f"{scratch}/run"]
        dockerfile, context = Path(scratch, "Dockerfile"), image.context or Path(scratch, "context")
        dockerfile.write_text(_for_buildah(image.source))
        context.mkdir(exist_ok=True)
        registries = Path(scratch, "registries.conf")
        registries.write_text(_registries(mirror))
        build = ["build", "--isolation", "chroot", "--layers=false", "--tag", tag, "--file", str(dockerfile)]
        _run([*buildah, "--registries-conf", str(registries), *build, str(context)], f"buildah build of {tag} failed")
        _run([*buildah, "push", tag, f"oci-archive:{archive}"], f"buildah push of {tag} failed")


class DockerStore:
    """Task images as tags in the local Docker store."""

    def __init__(self) -> None:
        self.docker = _tool("docker")
        listing = [self.docker, "image", "ls", "--format", "{{.Repository}}:{{.Tag}}", "--filter"]
        found = subprocess.run([*listing, "reference=minebrew-task/*"], capture_output=True, text=True)
        if found.returncode:
            raise SystemExit(f"Docker lists no images, so none can be built: {found.stderr.strip()}")
        self.tags = set(found.stdout.split())

    def name(self, label: str, digest: str) -> str:
        return f"minebrew-task/{label}:{digest}"

    def has(self, name: str) -> bool:
        return name in self.tags

    def build(self, image: Image) -> None:
        _docker_build(image.name, image)
        # Read-only and offline, so only a baked agent passes: a missing one fails here, not in every session.
        check = ["run", "--rm", "--read-only", "--network=none", "--user=root", "--entrypoint=sh", image.name]
        try:
            _run([self.docker, *check, "-lc", image.check], f"The new image {image.name} failed its check")
        except RuntimeError:
            subprocess.run([self.docker, "image", "rm", image.name], check=False, capture_output=True)
            raise


class SifStore:
    """Task images as Apptainer SIF files in one directory, each converted from a Docker or buildah build."""

    def __init__(self, directory: str, builder: str = "docker", mirror: str | None = None) -> None:
        self.apptainer = _tool("apptainer")
        self.buildah, self.mirror = builder == "buildah", mirror
        self.directory = Path(directory).expanduser().resolve()

    def name(self, label: str, digest: str) -> str:
        return str(self.directory / f"{label}-{digest}.sif")

    def has(self, name: str) -> bool:
        return Path(name).is_file() and Path(name).stat().st_size > 0

    def build(self, image: Image) -> None:
        sif = Path(image.name)
        sif.parent.mkdir(parents=True, exist_ok=True)
        tag = f"minebrew-task/{sif.stem}:sif-build"
        temporary = sif.with_name(f".{sif.name}.tmp-{os.getpid()}")
        archive = Path(tempfile.gettempdir(), f"{sif.stem}-{os.getpid()}.oci.tar")  # only buildah writes it
        try:
            if self.buildah:
                _buildah_build(tag, image, archive, self.mirror)
            else:
                _docker_build(tag, image)
            built = f"oci-archive://{archive}" if self.buildah else f"docker-daemon://{tag}"
            # No cache: an image is converted once, and the cache would keep a second copy of each under $HOME.
            convert = ["build", "--force", "--disable-cache", str(temporary), built]
            _run([self.apptainer, *convert], f"apptainer build of {sif} failed")
            # A SIF is read-only, so only a baked agent passes: an install with work left to do cannot write.
            # The network is not cut. Mounts as the rollout runtime does: the launcher's $HOME would hide a
            # workdir under /root. It starts at the root: the launcher's folder is not in the image, and a
            # failed check would print Apptainer's warning about it first.
            check = ["exec", "--no-mount", "home,cwd,tmp", "--pwd", "/", str(temporary), "sh", "-lc", image.check]
            _run([self.apptainer, *check], f"The new image {sif} failed its check")
            temporary.replace(sif)
        finally:
            temporary.unlink(missing_ok=True)
            archive.unlink(missing_ok=True)
            if not self.buildah:  # a buildah build leaves nothing behind
                subprocess.run([_tool("docker"), "image", "rm", tag], check=False, capture_output=True)
