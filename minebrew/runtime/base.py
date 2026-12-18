# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Runtime abstraction for container-backed rollout execution."""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
from abc import ABC, abstractmethod
from pathlib import Path
from typing import ClassVar, Final

from minebrew.runtime.models import ExecResult, RuntimeSpec

RUNTIME_SESSION_DIR: Final[str] = "/minebrew/session"
RUNTIME_SKILLS_DIR: Final[str] = f"{RUNTIME_SESSION_DIR}/skills"  # where a task's skills land before an agent takes them
RUNTIME_ARTIFACTS_DIR: Final[str] = f"{RUNTIME_SESSION_DIR}/artifacts"
RUNTIME_LOGS_DIR: Final[str] = f"{RUNTIME_SESSION_DIR}/logs"
RUNTIME_AGENT_LOG_DIR: Final[str] = f"{RUNTIME_LOGS_DIR}/agent"


class BaseRuntime(ABC):
    """Base class for long-lived per-session execution runtimes."""

    OPTIONS: ClassVar[tuple[str, ...]] = ()  # the keys of ``runtime.options`` this backend reads

    def __init__(self, spec: RuntimeSpec, session_id: str, session_dir: Path, run_id: str, gateway_url: str) -> None:
        self.spec = spec
        self.session_id = session_id
        self.session_dir = session_dir
        # The training launch this runtime belongs to; lets an operator find what a killed run left behind.
        self.run_id = run_id
        # Where the agent reaches its gateway; a remote sandbox without internet must still reach it.
        self.gateway_url = gateway_url
        self.artifacts_dir = session_dir / "artifacts"
        self._active_process: asyncio.subprocess.Process | None = None
        self._destroyed = False

    @property
    def supports_gpus(self) -> bool:
        return False

    @property
    def can_disable_internet(self) -> bool:
        return False

    @property
    def supports_cpu_limits(self) -> bool:
        return False

    @property
    def supports_memory_limits(self) -> bool:
        return False

    @abstractmethod
    async def start(self) -> None:
        """Create and start the runtime instance."""

    @abstractmethod
    async def stop(self) -> None:
        """Stop and remove the runtime instance."""

    async def cancel(self) -> None:
        """Stop any in-flight command and tear the runtime down."""
        process = self._active_process
        if process is not None and process.returncode is None:
            process.kill()
            try:
                await process.wait()
            except ProcessLookupError:
                pass
        await self.stop()

    @abstractmethod
    async def exec(
        self,
        command: str,
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout_sec: float | None = None,
        root: bool = False,
    ) -> ExecResult:
        """Execute one command inside the runtime and return captured output.

        ``env`` is laid over the sandbox's own environment. The gateway passes the task's ``runtime.env`` with
        each prepare step and each command of the agent, so a backend need not add it; Apptainer and AgentENV add
        it to every command, Docker does not. ``root`` runs the command as root rather than the image's user. Only
        Docker tells them apart; Apptainer and AgentENV run every command as root.
        """

    @abstractmethod
    async def upload_file(self, local_path: str, remote_path: str) -> None:
        """Copy one host file into the runtime. It lands at ``remote_path``, whatever its name on the host, and keeps
        its mode. Missing parent folders are made. Docker also opens it to every user when the image's user is not
        the launcher's. The built-in backends also copy a folder that is handed to it."""

    @abstractmethod
    async def upload_dir(self, local_path: str, remote_path: str) -> None:
        """Copy a directory tree from the host into the runtime."""

    @abstractmethod
    async def download_file(self, remote_path: str, local_path: str) -> None:
        """Copy one file of the runtime to the host. It lands at ``local_path``, whatever its name in the runtime.
        Missing parent folders are made. Docker and Apptainer keep its mode; AgentENV writes it with the launcher's
        default mode."""

    def resolve_host_path(self, runtime_path: str) -> Path | None:
        """Map a runtime path back to a host path via the session bind mount."""
        normalized = Path(runtime_path)
        runtime_root = Path(RUNTIME_SESSION_DIR)
        try:
            relative = normalized.relative_to(runtime_root)
        except ValueError:
            return None
        return self.session_dir / relative

    def _copy_from_bind_mount(self, runtime_path: str, local_path: Path) -> bool:
        host_path = self.resolve_host_path(runtime_path)
        if host_path is None or not host_path.exists():
            return False
        local_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(host_path, local_path)
        return True

    def _copy_to_bind_mount(self, local_path: str, runtime_path: str) -> bool:
        host_path = self.resolve_host_path(runtime_path)
        if host_path is None:
            return False
        source = Path(local_path)
        if not source.exists():
            raise FileNotFoundError(f"source path does not exist: {local_path}")
        if source.is_dir():
            if host_path.exists():
                shutil.rmtree(host_path)
            shutil.copytree(source, host_path)
        else:
            host_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, host_path)
        return True

    async def _run_local_command(
        self,
        *args: str,
        timeout: float | None = None,
        capture: bool = False,
    ) -> tuple[int, str | None, str | None]:
        """Run a local subprocess, optionally capturing stdout/stderr."""
        # Background descendants can retain extra pipe descriptors after the command exits.
        # File capture makes completion depend on the command's exit, not inherited pipe EOF.
        with tempfile.TemporaryFile() as stdout_file, tempfile.TemporaryFile() as stderr_file:
            process = await asyncio.create_subprocess_exec(
                *args,
                stdout=stdout_file if capture else asyncio.subprocess.DEVNULL,
                stderr=stderr_file if capture else asyncio.subprocess.DEVNULL,
            )
            self._active_process = process
            try:
                try:
                    await asyncio.wait_for(process.wait(), timeout=timeout)
                except asyncio.TimeoutError:
                    # Exit can race the deadline; a missing pid still counts as a timeout.
                    try:
                        process.kill()
                        await process.wait()
                    except ProcessLookupError:
                        pass
                    return -1, None, None
            finally:
                self._active_process = None
            rc = process.returncode or 0
            stdout_bytes = os.pread(stdout_file.fileno(), os.fstat(stdout_file.fileno()).st_size, 0)
            stderr_bytes = os.pread(stderr_file.fileno(), os.fstat(stderr_file.fileno()).st_size, 0)
        stdout_str = stdout_bytes.decode(errors="replace") if stdout_bytes else None
        stderr_str = stderr_bytes.decode(errors="replace") if stderr_bytes else None
        return rc, stdout_str, stderr_str
