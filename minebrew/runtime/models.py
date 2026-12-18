# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""What configures a sandbox, and what a command run in it reports."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ExecInput(BaseModel):
    """A shell command to run in a sandbox."""

    model_config = ConfigDict(extra="forbid", use_attribute_docstrings=True)

    command: str
    """The command line, as a shell takes it."""
    cwd: str | None = None
    """Folder it runs in. Unset takes the sandbox's workdir."""
    env: dict[str, str] | None = None
    """Environment for this command, on top of the sandbox's."""


class PrepareAction(BaseModel):
    """One step of setting up a new sandbox, run before anything else in it: an upload or a command. Steps run in
    the order listed."""

    model_config = ConfigDict(extra="forbid", use_attribute_docstrings=True)

    type: Literal["upload_file", "upload_dir", "exec"]
    """``upload_file`` and ``upload_dir`` copy a host path into the sandbox. ``exec`` runs a command in it."""
    source: str | None = None
    """Uploads: the host path."""
    target: str | None = None
    """Uploads: the path in the sandbox."""
    command: str | None = None
    """``exec``: the shell command."""
    cwd: str | None = None
    """``exec``: folder it runs in. Unset is ``/minebrew/session``, the session's own folder. The sandbox's
    ``workdir`` does not apply to a prepare step."""
    env: dict[str, str] | None = None
    """``exec``: environment for this command."""

    @model_validator(mode="after")
    def _validate_fields(self) -> PrepareAction:
        if self.type in ("upload_file", "upload_dir"):
            if not self.source or not self.target:
                raise ValueError(f"{self.type} requires source and target")
            for field_name in ("command", "cwd", "env"):
                if getattr(self, field_name) is not None:
                    raise ValueError(f"{self.type} must not set {field_name}")
        elif self.type == "exec":
            if not self.command:
                raise ValueError("exec requires command")
            for field_name in ("source", "target"):
                if getattr(self, field_name) is not None:
                    raise ValueError(f"exec must not set {field_name}")
        return self


class ExecResult(BaseModel):
    """Result of a command executed inside a runtime."""

    stdout: str | None = None
    stderr: str | None = None
    return_code: int


class RuntimeSettings(BaseModel):
    """How a sandbox is run. ``[runtime]`` sets these for every task; a task may set its own, which win."""

    model_config = ConfigDict(extra="forbid", use_attribute_docstrings=True)

    backend: str = "docker"
    """``docker``, ``apptainer``, ``agentenv``, or your own ``BaseRuntime`` as ``package.module:Class`` or
    ``path/file.py:Class``."""
    prepare: list[PrepareAction] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    """Environment of the prepare steps and the agent's commands. Under ``apptainer`` and ``agentenv`` every other
    command in the sandbox gets it too, such as a harness's setup and the evaluator's commands. Under ``docker``
    those run without it."""
    network: str | None = "host"
    """The container network: ``host``, ``none``, or a network the backend knows (``ptp`` for Apptainer).
    ``none`` cuts the sandbox off from the gateway as ``allow_internet = false`` does."""
    workdir: str | None = None
    """Where the agent starts. A JSONL task built from a Dockerfile brings that file's last ``WORKDIR``. A Harbor
    task always brings one, its Dockerfile's last ``WORKDIR`` or ``/``, so a ``workdir`` in ``[runtime]`` never
    applies to it. Unset by the run and the task, it is ``/minebrew/session``."""
    skills: str | None = None
    """A host folder of Agent Skills, one per subfolder. The harness installs them into its agent."""
    cpus: int | None = None
    """CPU cores of one sandbox. Docker caps its CPU time at that many cores. Apptainer pins it to that many host
    cores. ``agentenv``, and Apptainer with ``options.rootless``, refuse a task that sets it. Unset is no limit."""
    memory_mb: int | None = None
    """Memory cap of one sandbox, in MB. Unset is no cap. ``agentenv`` refuses a task that sets it. Apptainer
    does not apply it when the launcher itself runs in an unprivileged container, as in a Slurm job."""
    gpus: int = 0
    """GPUs of one sandbox. Docker passes the count (``--gpus``). Apptainer reads only whether it is above 0
    (``--nv``). ``agentenv`` refuses a task that asks for one."""
    allow_internet: bool = True
    """False runs the sandbox without a network. Under ``docker`` and ``apptainer`` that also cuts it off from the
    gateway, so an agent in it reaches no model: there it is for a sandbox that only grades, such as a Harbor
    task's offline verifier. ``agentenv`` keeps the gateway reachable."""
    volumes: list[str] = Field(default_factory=list)
    """Host paths bound into the sandbox, each as ``source:target`` or ``source:target:ro``."""
    options: dict[str, Any] = Field(default_factory=dict)
    """Settings of one backend. Apptainer reads three. ``rootless`` (default false) runs the sandbox as an
    unprivileged host user in a user namespace, for which the launcher must provide uidmap, squashfuse, an
    ``/etc/subuid`` range and a home for that user. ``uid`` (default 1000) is that user. ``cgroup`` (default
    ``/sys/fs/cgroup/minebrew``) is the cgroup folder where a rootless sandbox's memory cap is kept."""

    @field_validator("workdir")
    @classmethod
    def _not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("workdir must not be blank")
        return value and value.strip()


class RuntimeSpec(RuntimeSettings):
    """The sandbox of one task: the settings above and the image it starts from."""

    image: str
    """A Docker tag, a SIF file or an AgentENV template, as the backend takes it."""

    @field_validator("image")
    @classmethod
    def _named(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("image must not be blank")
        return value.strip()
