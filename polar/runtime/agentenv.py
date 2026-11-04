"""AgentENV-backed rollout runtime: one Firecracker microVM per session, driven through the e2b SDK."""

from __future__ import annotations

import asyncio
import io
import logging
import shlex
import socket
import tarfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from uuid import uuid4

from e2b import AsyncSandbox, CommandExitException

from polar.runtime.base import RUNTIME_AGENT_LOG_DIR, RUNTIME_ARTIFACTS_DIR, BaseRuntime
from polar.runtime.models import ExecResult, RuntimeSpec

logger = logging.getLogger(__name__)

# envd runs every command in a login shell, whose /etc/profile resets PATH and drops the image's
# ENV PATH (venvs, conda, cargo, go). Any Dockerfile built as a template appends this layer last.
TEMPLATE_LAYER = """
USER root
RUN mkdir -p /etc/profile.d && printf 'export PATH="%s"\\n' "$PATH" > /etc/profile.d/zz-image-path.sh
"""

# A sandbox lives only while its gateway keeps renewing it, so a dead run leaves nothing behind.
LEASE_SEC = 300
RENEW_SEC = 60
# The API can answer before envd accepts commands; AgentENV's own tests retry the first one.
READY_ATTEMPTS = 10


class AgentEnvRuntime(BaseRuntime):
    """Remote AgentENV sandbox, warm-started from a per-task template, used across rollout stages."""

    def __init__(self, spec: RuntimeSpec, session_id: str, session_dir: Path, run_id: str, gateway_url: str) -> None:
        super().__init__(spec, session_id, session_dir, run_id, gateway_url)
        if spec.network not in (None, "host"):
            raise ValueError("runtime backend 'agentenv' does not support runtime.network")
        if spec.kwargs.get("volumes"):
            raise ValueError("runtime backend 'agentenv' cannot bind host volumes; upload them in prepare")
        self._sandbox: AsyncSandbox | None = None
        self._renew: asyncio.Task | None = None

    @property
    def runtime_id(self) -> str:
        return self._sandbox.sandbox_id if self._sandbox else ""

    @property
    def can_disable_internet(self) -> bool:
        return True

    async def start(self) -> None:
        if self._destroyed:
            raise RuntimeError("agentenv runtime was already destroyed")
        egress = {}
        if not self.spec.allow_internet:
            egress = {"allow_internet_access": False, "network": {"allow_out": [f"{await self._gateway_ip()}/32"]}}
        self._sandbox = await AsyncSandbox.create(
            template=self.spec.image,
            timeout=LEASE_SEC,
            # Without it AgentENV pauses an expired sandbox instead, and paused sandboxes are never collected.
            lifecycle={"on_timeout": "kill"},
            metadata={"polar_run": self.run_id, "polar_session": self.session_id},
            **egress,
        )
        for attempt in range(1, READY_ATTEMPTS + 1):
            try:
                await self._sandbox.commands.run(
                    f"mkdir -p {RUNTIME_ARTIFACTS_DIR} {RUNTIME_AGENT_LOG_DIR}", user="root", cwd="/"
                )
                break
            except Exception:
                if attempt == READY_ATTEMPTS:
                    raise
                await asyncio.sleep(1)
        self._renew = asyncio.create_task(self._renew_lease())

    async def stop(self) -> None:
        if self._destroyed:
            return
        self._destroyed = True
        if self._renew is not None:
            self._renew.cancel()
        if self._sandbox is not None:
            await self._sandbox.kill()

    async def exec(
        self,
        command: str,
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout_sec: float | None = None,
        root: bool = False,
    ) -> ExecResult:
        env = {**self.spec.env, **(env or {})}
        if "PATH" in env:
            # The login shell resets PATH after the process starts with it.
            command = f"export PATH={shlex.quote(env['PATH'])}; {command}"
        # In the background with no stream deadline: the timeout and the kill stay on our side.
        handle = await self._sandbox.commands.run(
            command,
            background=True,
            envs=env,
            cwd=cwd or self.spec.workdir or self.runtime_session_dir,
            user="root",
            timeout=0,
        )
        try:
            result = await asyncio.wait_for(handle.wait(), timeout_sec)
        except CommandExitException as exc:
            result = exc
        except TimeoutError:
            await handle.kill()
            await handle.disconnect()
            return ExecResult(stdout=handle.stdout or None, stderr=handle.stderr or None, return_code=-1)
        return ExecResult(stdout=result.stdout or None, stderr=result.stderr or None, return_code=result.exit_code)

    async def upload_file(self, local_path: str, remote_path: str) -> None:
        remote = PurePosixPath(remote_path)
        await self._upload_tar(local_path, remote.name, str(remote.parent))

    async def upload_dir(self, local_path: str, remote_path: str) -> None:
        await self._upload_tar(local_path, ".", remote_path)

    async def download_file(self, remote_path: str, local_path: str) -> None:
        data = await self._sandbox.files.read(remote_path, format="bytes", user="root")
        Path(local_path).parent.mkdir(parents=True, exist_ok=True)
        Path(local_path).write_bytes(data)

    async def download_dir(self, remote_path: str, local_path: str) -> None:
        archive = f"/tmp/polar-{uuid4().hex}.tar"
        await self._check(f"tar -cf {archive} -C {shlex.quote(remote_path)} .")
        data = await self._sandbox.files.read(archive, format="bytes", user="root")
        await self._check(f"rm -f {archive}")
        Path(local_path).mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(local_path, filter="data")

    async def _upload_tar(self, source: str, arcname: str, target: str) -> None:
        """Send ``source`` as one in-memory tar and unpack it under ``target``, keeping file modes."""
        archive = f"/tmp/polar-{uuid4().hex}.tar"
        await self._sandbox.files.write(archive, await asyncio.to_thread(_tar, source, arcname), user="root")
        quoted = shlex.quote(target)
        await self._check(f"mkdir -p {quoted} && tar -xf {archive} -C {quoted} && rm -f {archive}")

    async def _check(self, command: str) -> None:
        result = await self.exec(command, cwd="/")
        if result.return_code != 0:
            raise RuntimeError(f"agentenv command failed with exit code {result.return_code}: {result.stderr}")

    async def _gateway_ip(self) -> str:
        # allowOut takes IPv4 CIDRs, not hostnames.
        host = urlsplit(self.gateway_url).hostname
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, family=socket.AF_INET)
        return infos[0][4][0]

    async def _renew_lease(self) -> None:
        while True:
            await asyncio.sleep(RENEW_SEC)
            try:
                await self._sandbox.set_timeout(LEASE_SEC)
            except Exception:
                logger.warning("Lease renewal failed for sandbox %s", self.runtime_id, exc_info=True)


def _tar(source: str, arcname: str) -> bytes:
    def as_root(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.uid = info.gid = 0
        info.uname = info.gname = "root"
        return info

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        tar.add(source, arcname=arcname, filter=as_root)
    return buffer.getvalue()
