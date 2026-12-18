"""Fixtures that more than one test file uses."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def no_container_tools(tmp_path_factory) -> Path:
    """A folder whose ``docker``, ``apptainer`` and ``buildah`` only fail: no test builds or runs a real image."""
    folder = tmp_path_factory.mktemp("no-container-tools")
    for name in ("docker", "apptainer", "buildah"):
        (folder / name).write_text(f'#!/bin/sh\necho "a test reached the real {name}: give it a fake" >&2\nexit 97\n')
        (folder / name).chmod(0o755)
    return folder


@pytest.fixture(autouse=True)
def _real_container_tools_are_out_of_reach(no_container_tools, monkeypatch):
    monkeypatch.setenv("PATH", f"{no_container_tools}:{os.environ['PATH']}")


@pytest.fixture
def docker() -> str:
    """The script of a fake ``docker``: it records what it is asked to build, check and remove."""
    return """case "$1" in
  build) cat > Dockerfile; echo "$3" >> images; shift 3; echo "$@" > context;;
  image) case "$2" in ls) cat images 2>/dev/null || true;; rm) echo "$3" > removed;; esac;;
  run) shift 6; echo "$@" > check; exit $(cat check_status 2>/dev/null || echo 0);;
esac"""


@pytest.fixture
def harbor_task(tmp_path):
    """``harbor_task(name, image)`` writes a Harbor task under ``tmp_path/data``, as the real datasets ship one."""

    def write(name: str = "fix__bug", image: str | None = "debian:12-slim") -> None:
        task = tmp_path / "data" / name
        (task / "tests").mkdir(parents=True)
        (task / "environment").mkdir()
        (task / "tests" / "test.sh").write_text("exit 0\n")
        (task / "instruction.md").write_text("Fix the bug.\n")
        (task / "environment" / "Dockerfile").write_text("FROM debian:12\nWORKDIR /app\n")
        prebuilt = f'docker_image = "{image}"\n' if image else ""  # often the image the Dockerfile was built into
        (task / "task.toml").write_text(f'[environment]\n{prebuilt}healthcheck = {{ command = "make seed" }}\n')

    return write


@pytest.fixture
def commands(tmp_path, monkeypatch, no_container_tools):
    """``commands(docker=script)`` puts fake commands first in PATH and gives the folder they record into."""

    def install(**sources: str) -> Path:
        capture, folder = tmp_path / "capture", tmp_path / "bin"
        capture.mkdir()
        folder.mkdir()
        for name, source in sources.items():
            (folder / name).write_text(f"#!/bin/sh\ncd {capture}\n{source}\n")
            (folder / name).chmod(0o755)
        monkeypatch.setenv("PATH", f"{folder}:{no_container_tools}:/usr/bin:/bin")
        return capture

    return install
