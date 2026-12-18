from __future__ import annotations

import asyncio
import io
import re
import stat
import subprocess
import tarfile
from pathlib import Path
from typing import ClassVar

import pytest
from e2b import CommandExitException, CommandResult

from minebrew.runtime import agentenv, create_runtime
from minebrew.runtime.models import RuntimeSpec


class FakeHandle:
    def __init__(self, exit_code: int = 0, stdout: str = "", stderr: str = "", hang: bool = False) -> None:
        self.exit_code, self.stdout, self.stderr, self.hang = exit_code, stdout, stderr, hang
        self.killed = self.disconnected = False

    async def wait(self) -> CommandResult:
        if self.hang:
            await asyncio.Future()
        if self.exit_code:
            raise CommandExitException(stdout=self.stdout, stderr=self.stderr, exit_code=self.exit_code, error=None)
        return CommandResult(stdout=self.stdout, stderr=self.stderr, exit_code=0, error=None)

    async def kill(self) -> bool:
        self.killed = True
        return True

    async def disconnect(self) -> None:
        self.disconnected = True


class FakeSandbox:
    """Records what the runtime asks of AgentENV; ``reply`` scripts each command's outcome."""

    created: ClassVar[list[dict]] = []
    reply = staticmethod(lambda command: FakeHandle())

    def __init__(self) -> None:
        self.sandbox_id = "sbx-1"
        self.commands = self
        self.files = self
        self.runs: list[dict] = []
        self.handles: list[FakeHandle] = []
        self.written: dict[str, tuple[bytes, str]] = {}
        self.timeouts: list[int] = []
        self.kills = 0

    @classmethod
    async def create(cls, **kwargs) -> FakeSandbox:
        cls.created.append(kwargs)
        return cls()

    async def run(self, cmd, background=None, envs=None, user=None, cwd=None, timeout=60):
        self.runs.append({"cmd": cmd, "background": background, "envs": envs, "user": user, "cwd": cwd, "timeout": timeout})
        handle = type(self).reply(cmd)
        if isinstance(handle, Exception):
            raise handle
        self.handles.append(handle)
        return handle if background else await handle.wait()

    async def write(self, path, data, user=None):
        self.written[path] = (data, user)

    async def read(self, path, format="text", user=None):
        return self.written[path][0]

    async def set_timeout(self, timeout: int) -> None:
        self.timeouts.append(timeout)

    async def kill(self) -> bool:
        self.kills += 1
        return True


@pytest.fixture(autouse=True)
def fake_sdk(monkeypatch):
    FakeSandbox.created, FakeSandbox.reply = [], staticmethod(lambda command: FakeHandle())
    monkeypatch.setattr(agentenv, "AsyncSandbox", FakeSandbox)


def _runtime(tmp_path: Path, **spec) -> agentenv.AgentEnvRuntime:
    spec = RuntimeSpec.model_validate({"backend": "agentenv", "image": "mb-task-0123abcd", **spec})
    return create_runtime(spec, "sk-minebrew-1", tmp_path, "run-1", "http://127.0.0.1:18080")


async def _started(tmp_path: Path, **spec) -> agentenv.AgentEnvRuntime:
    runtime = _runtime(tmp_path, **spec)
    await runtime.start()
    return runtime


@pytest.mark.parametrize("allow_internet", [True, False])
def test_create_leases_a_template_sandbox_that_dies_on_timeout(tmp_path, allow_internet):
    async def scenario():
        runtime = await _started(tmp_path, allow_internet=allow_internet)
        await runtime.stop()
        return runtime

    runtime = asyncio.run(scenario())

    egress = {} if allow_internet else {"allow_internet_access": False, "network": {"allow_out": ["127.0.0.1/32"]}}
    assert FakeSandbox.created == [
        {
            "template": "mb-task-0123abcd",
            "timeout": 300,
            "lifecycle": {"on_timeout": "kill"},
            "metadata": {"minebrew_run": "run-1", "minebrew_session": "sk-minebrew-1"},
            **egress,
        }
    ]
    assert runtime._sandbox.sandbox_id == "sbx-1"


def test_start_creates_the_session_dirs_once_envd_answers(tmp_path):
    attempts = []

    def reply(command):
        attempts.append(command)
        return ConnectionError("envd not up") if len(attempts) == 1 else FakeHandle()

    FakeSandbox.reply = staticmethod(reply)
    runtime = asyncio.run(_started(tmp_path))

    assert attempts == ["mkdir -p /minebrew/session/artifacts /minebrew/session/logs/agent"] * 2
    assert runtime._sandbox.runs[-1]["user"] == "root"
    asyncio.run(runtime.stop())


def test_start_gives_up_when_envd_never_answers(tmp_path, monkeypatch):
    monkeypatch.setattr(agentenv, "READY_ATTEMPTS", 2)
    FakeSandbox.reply = staticmethod(lambda command: ConnectionError("envd not up"))

    with pytest.raises(ConnectionError):
        asyncio.run(_started(tmp_path))


def test_exec_runs_in_the_background_and_maps_exit_codes(tmp_path):
    async def scenario():
        runtime = await _started(tmp_path, workdir="/app", env={"HOME": "/root"})
        FakeSandbox.reply = staticmethod(
            lambda command: FakeHandle(stdout="ok\n") if command == "true" else FakeHandle(3, stderr="boom")
        )
        results = [await runtime.exec("true", env={"A": "1"}), await runtime.exec("false", cwd="/tmp")]
        await runtime.stop()
        return runtime, results

    runtime, (ok, failed) = asyncio.run(scenario())

    assert (ok.return_code, ok.stdout, ok.stderr) == (0, "ok\n", None)
    assert (failed.return_code, failed.stderr) == (3, "boom")
    first, second = runtime._sandbox.runs[-2:]
    assert first == {
        "cmd": "true", "background": True, "envs": {"HOME": "/root", "A": "1"}, "user": "root", "cwd": "/app", "timeout": 0
    }
    assert second["cwd"] == "/tmp"


def test_exec_sets_path_again_inside_the_login_shell(tmp_path):
    async def scenario():
        runtime = await _started(tmp_path)
        await runtime.exec("pi --version", env={"PATH": "/opt/node/bin:/usr/bin"})
        return runtime

    runtime = asyncio.run(scenario())

    assert runtime._sandbox.runs[-1]["cmd"] == "export PATH=/opt/node/bin:/usr/bin; pi --version"
    assert runtime._sandbox.runs[-1]["cwd"] == "/minebrew/session"


def test_exec_timeout_kills_the_command_and_returns_minus_one(tmp_path):
    async def scenario():
        runtime = await _started(tmp_path)
        FakeSandbox.reply = staticmethod(lambda command: FakeHandle(stdout="partial", hang=True))
        return runtime, await runtime.exec("sleep 9999", timeout_sec=0.05)

    runtime, result = asyncio.run(scenario())

    assert (result.return_code, result.stdout) == (-1, "partial")
    assert runtime._sandbox.handles[-1].killed and runtime._sandbox.handles[-1].disconnected


def test_upload_dir_sends_one_tar_and_unpacks_it_at_the_target(tmp_path):
    source = tmp_path / "tests"
    (source / "data").mkdir(parents=True)
    (source / "test.sh").write_text("#!/bin/bash\n")
    (source / "test.sh").chmod(0o755)
    (source / "data" / "case.json").write_text("{}")

    async def scenario():
        runtime = await _started(tmp_path)
        await runtime.upload_dir(str(source), "/tests")
        await runtime.upload_file(str(source / "test.sh"), "/app/run.sh")
        return runtime

    sandbox = asyncio.run(scenario())._sandbox

    (dir_archive, (dir_tar, user)), (file_archive, (file_tar, _)) = sandbox.written.items()
    assert user == "root"
    with tarfile.open(fileobj=io.BytesIO(dir_tar)) as tar:
        members = {member.name: member for member in tar.getmembers()}
    assert sorted(members) == [".", "./data", "./data/case.json", "./test.sh"]
    assert stat.S_IMODE(members["./test.sh"].mode) == 0o755
    assert {(member.uid, member.gid) for member in members.values()} == {(0, 0)}
    with tarfile.open(fileobj=io.BytesIO(file_tar)) as tar:
        assert tar.getnames() == ["run.sh"]
    commands = [run["cmd"] for run in sandbox.runs[-2:]]
    assert commands == [
        f"mkdir -p /tests && tar -xf {dir_archive} -C /tests && rm -f {dir_archive}",
        f"mkdir -p /app && tar -xf {file_archive} -C /app && rm -f {file_archive}",
    ]


def test_upload_fails_loudly_when_the_tar_does_not_unpack(tmp_path):
    async def scenario():
        runtime = await _started(tmp_path)
        FakeSandbox.reply = staticmethod(lambda command: FakeHandle(2, stderr="tar: not found"))
        await runtime.upload_file(__file__, "/app/x.py")

    with pytest.raises(RuntimeError, match="tar: not found"):
        asyncio.run(scenario())


def test_lease_is_renewed_until_stop_which_kills_the_sandbox_once(tmp_path, monkeypatch):
    monkeypatch.setattr(agentenv, "RENEW_SEC", 0.01)

    async def scenario():
        runtime = await _started(tmp_path)
        await asyncio.sleep(0.05)
        await runtime.stop()
        renewed = len(runtime._sandbox.timeouts)
        await asyncio.sleep(0.05)
        await runtime.cancel()
        return runtime, renewed

    runtime, renewed = asyncio.run(scenario())

    assert renewed >= 2 and set(runtime._sandbox.timeouts) == {300}
    assert len(runtime._sandbox.timeouts) == renewed
    assert runtime._renew.cancelled()
    assert runtime._sandbox.kills == 1


@pytest.mark.parametrize(
    "spec, message",
    [
        ({"cpus": 2}, "CPU limits"),
        ({"memory_mb": 4096}, "memory limits"),
        ({"gpus": 1}, "GPUs"),
        ({"network": "ptp"}, "runtime.network"),
        ({"volumes": ["/data:/data:ro"]}, "upload them"),
    ],
)
def test_local_container_settings_are_rejected(tmp_path, spec, message):
    with pytest.raises(ValueError, match=message):
        _runtime(tmp_path, **spec)


def test_the_template_layer_copied_from_the_module_writes_a_path_file_a_shell_can_read(tmp_path):
    [layer] = re.findall(r"^ +RUN (mkdir -p /etc/profile\.d .+)$", Path(agentenv.__file__).read_text(), re.MULTILINE)
    path = "/opt/venv/bin:/usr/bin:/bin"

    subprocess.run(["sh", "-c", layer.replace("/etc/profile.d", str(tmp_path))], env={"PATH": path}, check=True)

    assert (tmp_path / "zz-image-path.sh").read_text() == f'export PATH="{path}"\n'
    assert layer in agentenv.__doc__  # `help()` shows the same line as the file
