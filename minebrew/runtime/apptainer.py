# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Apptainer-backed rollout runtime."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import pwd
import shlex
import shutil
import stat
from pathlib import Path

from minebrew.runtime.base import RUNTIME_SESSION_DIR, BaseRuntime
from minebrew.runtime.models import ExecResult, RuntimeSpec

logger = logging.getLogger(__name__)

# What `apptainer exec` runs before a command: the image's own environment, here with nothing of the launcher's.
_IMAGE_ENV = 'for f in /.singularity.d/env/*.sh; do [ -f "$f" ] && . "$f"; done; exec "$@"'


def _in_user_namespace() -> bool:
    """Whether this process runs under remapped uids, as the root of an unprivileged container does."""
    try:
        return Path("/proc/self/uid_map").read_text().split() != ["0", "0", "4294967295"]
    except OSError:
        return False


class ApptainerRuntime(BaseRuntime):
    """Apptainer instance used across rollout stages."""

    OPTIONS = ("rootless", "uid", "cgroup")

    def __init__(self, spec: RuntimeSpec, session_id: str, session_dir: Path, run_id: str, gateway_url: str) -> None:
        super().__init__(spec, session_id, session_dir, run_id, gateway_url)
        # Use a hash suffix to guarantee uniqueness even when session IDs
        # share a long prefix (e.g. "sk-minebrew-...-eval" vs "sk-minebrew-...").
        short_hash = hashlib.sha256(session_id.encode()).hexdigest()[:8]
        safe_name = session_id.replace("/", "-")[:30]
        self._instance_name = f"minebrew-{run_id}-{safe_name}-{short_hash}"
        self._binary = self._resolve_binary()
        # In rootless mode, --fakeroot scopes the agent's capabilities to a user namespace.
        # The launcher supplies the sandbox user, subuid ranges, uidmap and squashfuse.
        self._rootless = bool(spec.options.get("rootless", False))
        self._sandbox_uid = int(spec.options.get("uid", 1000))
        self._sandbox_gid = self._sandbox_uid
        self._sandbox_env: dict[str, str] = {}
        if self._rootless:
            entry = pwd.getpwuid(self._sandbox_uid)
            self._sandbox_gid = entry.pw_gid
            self._sandbox_env = {"HOME": entry.pw_dir, "USER": entry.pw_name, "LOGNAME": entry.pw_name}
        # Rootless apptainer cannot apply --memory (no cgroup delegation); the gateway, which is
        # root, parks every apptainer process of this instance in a cgroup of its own instead.
        self._cgroup = (
            Path(spec.options.get("cgroup", "/sys/fs/cgroup/minebrew")) / self._instance_name
            if self._rootless and self.spec.memory_mb is not None
            else None
        )
        # Nested: the launcher is itself the root of an unprivileged container (Slurm's Pyxis), every uid mapped
        # to one host user. Apptainer starts an instance there but cannot join it (`exec instance://` fails to
        # enter the user namespace it is already in), has no cgroups, and the only network it can create is an
        # empty one (`--network none`). Commands enter the instance through nsenter instead, cpus are pinned with
        # taskset, and memory is not capped.
        self._nested = not self._rootless and _in_user_namespace()
        self._pid: int | None = None  # the instance's init
        self._cores: list[str] = []
        # A network of the instance's own, "none" or a named one. Unset, the instance shares the launcher's.
        network = spec.network if spec.allow_internet else "none"
        self._network = network if network and network != "host" else None

    @property
    def supports_gpus(self) -> bool:
        return True

    @property
    def can_disable_internet(self) -> bool:
        return True

    @property
    def supports_memory_limits(self) -> bool:
        # cgroup v2: the launcher must move its own processes out of the cgroup root and enable
        # +memory in cgroup.subtree_control; the gateway then creates one leaf per instance.
        # A nested launcher has no cgroup to give: its tasks run under the launcher's own limit.
        return True

    @property
    def supports_cpu_limits(self) -> bool:
        # Apptainer's own cpuset cgroup, or taskset when nested; the rootless leaf cgroup only carries memory.max.
        return not self._rootless

    def _unprivileged(self, argv: list[str]) -> list[str]:
        """Run ``argv`` as the sandbox user, first parking the process in the instance cgroup."""
        if not self._rootless:
            return list(argv)
        prefix = ["setpriv", f"--reuid={self._sandbox_uid}", f"--regid={self._sandbox_gid}",
                  "--clear-groups", "env", *(f"{k}={v}" for k, v in self._sandbox_env.items())]
        if self._cgroup is None:
            return [*prefix, *argv]
        # Root writes its own pid into the leaf, then drops privileges and execs apptainer; every
        # process it spawns inside the instance inherits the cgroup and its memory.max.
        return ["bash", "-c", f'echo $$ > {shlex.quote(str(self._cgroup / "cgroup.procs"))} && exec "$@"',
                "_", *prefix, *argv]

    def _exec_argv(self) -> list[str]:
        if self._nested:
            # Into the instance's mount and pid namespaces; the user namespace is already this one. Into its network
            # namespace only when it has its own: nsenter is refused the launcher's, and without -n a sandbox
            # started without a network would run every command on the node's.
            pin = ["taskset", "-c", ",".join(self._cores)] if self._cores else []
            enter = ["nsenter", "-t", str(self._pid), "-m", "-p", "-r", "-w", *(["-n"] if self._network else [])]
            return [*pin, *enter, "env", "-i", "/bin/sh", "-c", _IMAGE_ENV, "sh"]
        return self._unprivileged(
            [self._binary, "exec", "--drop-caps", self._DROP_CAPS, f"instance://{self._instance_name}"]
        )

    def _chown_tree(self, path: Path) -> None:
        if not self._rootless:
            return
        for root, dirs, files in os.walk(path):
            for name in (*dirs, *files):
                try:
                    os.chown(os.path.join(root, name), self._sandbox_uid, self._sandbox_gid, follow_symlinks=False)
                except OSError:
                    pass
        os.chown(path, self._sandbox_uid, self._sandbox_gid)

    def _setup_cgroup(self) -> None:
        assert self._cgroup is not None
        parent = self._cgroup.parent
        parent.mkdir(parents=True, exist_ok=True)
        try:
            (parent / "cgroup.subtree_control").write_text("+memory +pids\n")
        except OSError as exc:  # already enabled, or the parent holds processes
            logger.debug("cgroup subtree_control on %s: %s", parent, exc)
        self._cgroup.mkdir(exist_ok=True)
        (self._cgroup / "memory.max").write_text(f"{self.spec.memory_mb * 1024 * 1024}\n")

    def _teardown_cgroup(self) -> None:
        if self._cgroup is None:
            return
        try:
            self._cgroup.rmdir()
        except OSError as exc:  # a straggler is still exiting; the leaf is tiny, leave it
            logger.debug("cgroup rmdir %s: %s", self._cgroup, exc)

    def _copy_to_bind_mount(self, local_path: str, runtime_path: str) -> bool:
        copied = super()._copy_to_bind_mount(local_path, runtime_path)
        if copied and self._rootless:
            host_path = self.resolve_host_path(runtime_path)
            self._chown_tree(host_path) if host_path.is_dir() else os.chown(
                host_path, self._sandbox_uid, self._sandbox_gid
            )
        return copied

    async def start(self) -> None:
        if self._destroyed:
            raise RuntimeError("apptainer runtime was already destroyed")
        # Use a host-backed overlay directory instead of --writable-tmpfs
        # (default tmpfs overlay is only 64 MB, too small for most workloads).
        self._overlay_dir = self.session_dir / "overlay"
        self._overlay_dir.mkdir(parents=True, exist_ok=True)
        args = [self._binary, "instance", "start", *(["--fakeroot"] if self._rootless else []),
                "--overlay", str(self._overlay_dir), "--drop-caps", self._DROP_CAPS]
        # Apptainer normally shares the launcher's home, checkout and temporary directories.
        # Isolate them so a task cannot overwrite the checkout or Ray's working files.
        tmp_dir, var_tmp_dir = self.session_dir / "tmp", self.session_dir / "var_tmp"
        for path in (tmp_dir, var_tmp_dir):
            path.mkdir(parents=True, exist_ok=True)
        # Host sysctls must stay read-only even for root in the sandbox.
        args.extend(["--no-mount", "home,cwd,tmp",
                     "--bind", f"{tmp_dir}:/tmp", "--bind", f"{var_tmp_dir}:/var/tmp",
                     "--bind", "/proc/sys:/proc/sys:ro"])
        # Replace Apptainer's writable host binds with per-session copies.
        for name in ("hosts", "resolv.conf", "localtime"):
            shutil.copyfile(f"/etc/{name}", self.session_dir / name)
            args.extend(["--bind", f"{self.session_dir / name}:/etc/{name}"])
        if self.spec.memory_mb is not None:
            if self._cgroup is not None:
                self._setup_cgroup()
            elif not self._nested:
                args.extend(["--memory", f"{self.spec.memory_mb}m"])
        # Pin the task to `cpus` host cores: test runners and build tools size their worker pools from the
        # affinity mask (nproc, Node, Go, Rust, Java), and one worker per host core thrashes the task's memory cap.
        if self.spec.cpus is not None:
            cores = sorted(os.sched_getaffinity(0))
            first = int(hashlib.sha256(self.session_id.encode()).hexdigest(), 16) % len(cores)
            pinned = [str(cores[(first + i) % len(cores)]) for i in range(min(self.spec.cpus, len(cores)))]
            if self._nested:
                self._cores = pinned
            else:
                args.extend(["--cpuset-cpus", ",".join(pinned)])
        if self.spec.gpus > 0:
            args.append("--nv")
        if self._network:
            args.extend(["--net", "--network", self._network])
        args.extend(["--bind", f"{self.session_dir}:{RUNTIME_SESSION_DIR}"])
        for volume in self.spec.volumes:
            args.extend(["--bind", str(volume)])
        args.extend([self.spec.image, self._instance_name])
        # The sandbox user owns the session dir (bind-mounted rw) and the overlay; files the
        # gateway copies in later are re-owned in _copy_to_bind_mount.
        self._chown_tree(self.session_dir)
        rc, _, stderr = await self._run_local_command(*self._unprivileged(args), capture=True)
        if rc != 0:
            detail = (stderr or "").strip()[-2000:]
            raise RuntimeError(f"{self._binary} instance start failed with exit code {rc}: {detail}")
        if self._nested:
            listing = [self._binary, "instance", "list", "--json", self._instance_name]
            _, stdout, _ = await self._run_local_command(*listing, capture=True)
            instances = json.loads(stdout or "{}").get("instances") or []
            if not instances:
                raise RuntimeError(f"{self._binary} instance {self._instance_name} started but is not listed")
            self._pid = instances[0]["pid"]

    _STOP_TIMEOUT = 30.0
    # Root inside the instance otherwise keeps every capability of the (privileged) launcher, and
    # capabilities are not namespaced: a task agent set the host clock back 36 days mid-run
    # (CAP_SYS_TIME). Drop what a coding task never needs but the host cannot afford to lose;
    # chown/setuid/net_bind/net_raw stay so `su`, `chown` and dev servers keep working. Apptainer
    # applies the flag per process, so it goes on `instance start` and on every `exec`.
    _DROP_CAPS = ",".join((
        "CAP_SYS_TIME", "CAP_SYS_MODULE", "CAP_SYS_BOOT", "CAP_SYS_RAWIO", "CAP_SYS_ADMIN",
        "CAP_NET_ADMIN", "CAP_SYSLOG", "CAP_WAKE_ALARM", "CAP_MAC_ADMIN", "CAP_MAC_OVERRIDE",
        "CAP_LINUX_IMMUTABLE", "CAP_AUDIT_CONTROL", "CAP_AUDIT_READ", "CAP_BLOCK_SUSPEND",
        "CAP_SYS_PACCT", "CAP_SYS_TTY_CONFIG", "CAP_BPF", "CAP_PERFMON", "CAP_CHECKPOINT_RESTORE",
    ))

    async def stop(self) -> None:
        if self._destroyed:
            return
        self._destroyed = True
        rc, _, stderr = await self._run_local_command(
            *self._unprivileged([self._binary, "instance", "stop", self._instance_name]),
            timeout=self._STOP_TIMEOUT, capture=True,
        )
        if rc != 0:
            logger.warning(
                "%s instance stop failed for %s (rc=%s): %s",
                self._binary, self._instance_name, rc, stderr,
            )
        self._teardown_cgroup()

    async def exec(
        self,
        command: str,
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout_sec: float | None = None,
        root: bool = False,
    ) -> ExecResult:
        effective_env = {**self.spec.env, **(env or {})}
        effective_workdir = cwd or self.spec.workdir or RUNTIME_SESSION_DIR
        wrapped_command = f"cd {shlex.quote(effective_workdir)} && {command}"
        shell_exports = []
        for key in ("HOME", "PATH"):
            if key in effective_env:
                shell_exports.append(f"export {key}={shlex.quote(str(effective_env[key]))};")
        if shell_exports:
            wrapped_command = " ".join(shell_exports + [wrapped_command])
        args = self._exec_argv()
        if effective_env:
            args.append("env")
            args.extend(f"{key}={value}" for key, value in effective_env.items())
        # Not a login shell, as Harbor runs commands: /etc/profile resets root's PATH and drops the
        # image's ENV PATH (venvs, conda, cargo, go).
        args.extend(["bash", "-c", wrapped_command])
        rc, stdout, stderr = await self._run_local_command(
            *args, timeout=timeout_sec, capture=True
        )
        return ExecResult(stdout=stdout, stderr=stderr, return_code=rc)

    async def upload_file(self, local_path: str, remote_path: str) -> None:
        if self._copy_to_bind_mount(local_path, remote_path):
            return
        # A folder is copied whole, as `docker cp` and the copy into the session folder do.
        if Path(local_path).is_dir():
            return await self.upload_dir(local_path, remote_path)
        parent = str(Path(remote_path).parent)
        result = await self.exec(f"mkdir -p {shlex.quote(parent)}")
        if result.return_code != 0:
            raise RuntimeError(f"failed to create directory {parent} in runtime")
        mode = stat.S_IMODE(os.stat(local_path).st_mode)
        write = [*self._exec_argv(), "bash", "-c", f'cat > "$1" && chmod {mode:o} "$1"', "_", remote_path]
        rc, _, _ = await self._run_local_command("bash", "-c", f"{shlex.join(write)} < {shlex.quote(local_path)}")
        if rc != 0:
            raise RuntimeError(f"apptainer upload_file failed with exit code {rc}")

    async def upload_dir(self, local_path: str, remote_path: str) -> None:
        if self._copy_to_bind_mount(local_path, remote_path):
            return
        result = await self.exec(f"mkdir -p {shlex.quote(remote_path)}")
        if result.return_code != 0:
            raise RuntimeError(
                f"failed to create directory {remote_path} in runtime"
            )
        rc, _, _ = await self._run_local_command(
            "bash",
            "-c",
            f"tar -cf - -C {shlex.quote(local_path)} . | "
            f"{shlex.join(self._exec_argv())} "
            f"tar -xf - -C {shlex.quote(remote_path)}",
            capture=False,
        )
        if rc != 0:
            raise RuntimeError(f"apptainer upload_dir failed with exit code {rc}")

    async def download_file(self, remote_path: str, local_path: str) -> None:
        if self._copy_from_bind_mount(remote_path, Path(local_path)):
            return
        Path(local_path).parent.mkdir(parents=True, exist_ok=True)
        # The sandbox sends the file's mode on a first line, then its bytes. It sends nothing for a folder, so no
        # empty file is left here.
        send = [*self._exec_argv(), "bash", "-c", '[ -f "$1" ] && stat -L -c %a "$1" && cat "$1"', "_", remote_path]
        local = shlex.quote(local_path)
        rc, _, _ = await self._run_local_command(
            "bash",
            "-o",
            "pipefail",
            "-c",
            f'{shlex.join(send)} | {{ read -r mode && cat > {local} && chmod "$mode" {local}; }}',
        )
        if rc != 0:
            raise RuntimeError(
                f"apptainer download_file failed with exit code {rc}"
            )

    @staticmethod
    def _resolve_binary() -> str:
        for candidate in ("/usr/bin/apptainer", "/bin/apptainer"):
            if Path(candidate).is_file():
                return candidate
        resolved = shutil.which("apptainer")
        if resolved:
            return resolved
        return "apptainer"
