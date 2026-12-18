"""The apptainer commands a sandbox is started and driven with. They are recorded, not run: no Apptainer is needed."""

import json
import os
import stat
from types import SimpleNamespace

import pytest

from minebrew.runtime import apptainer, backend, create_runtime
from minebrew.runtime.base import RUNTIME_SESSION_DIR
from minebrew.runtime.models import ExecResult, RuntimeSettings, RuntimeSpec

NAME, DROP_CAPS = "minebrew-run-7-sk-1-0f2c10bf", apptainer.ApptainerRuntime._DROP_CAPS


@pytest.fixture(autouse=True)
def _apptainer_by_name(monkeypatch):
    """The runtime prefers ``/usr/bin/apptainer`` to PATH. By name, a test that runs it gets the fake of conftest."""
    monkeypatch.setattr(apptainer.ApptainerRuntime, "_resolve_binary", staticmethod(lambda: "apptainer"))


def _runtime(tmp_path, monkeypatch, nested=False, **spec):
    """An Apptainer sandbox of session ``sk-1`` in run ``run-7``, and the commands it has issued so far."""
    monkeypatch.setattr(apptainer, "_in_user_namespace", lambda: nested)
    spec = RuntimeSpec(backend="apptainer", image="/sif/task.sif", **spec)
    runtime = create_runtime(spec, "sk-1", tmp_path, "run-7", "http://gateway")
    calls = []

    async def run(*args, **options):
        calls.append((args, options))
        listing = json.dumps({"instances": [{"instance": NAME, "pid": 4242}]})
        return 0, listing if args[1:3] == ("instance", "list") else "out", None

    monkeypatch.setattr(runtime, "_run_local_command", run)
    return runtime, calls


@pytest.mark.asyncio
async def test_a_privileged_launcher_starts_enters_and_stops_its_instance_with_these_commands(tmp_path, monkeypatch):
    volumes = ["/data:/data:ro", "/cache:/cache"]
    runtime, calls = _runtime(
        tmp_path, monkeypatch, network="ptp", gpus=1, cpus=2, memory_mb=8192, volumes=volumes, env={"TASK_VAR": "1"}
    )

    await runtime.start()
    result = await runtime.exec("make test", cwd="/app", timeout_sec=30)
    await runtime.stop()

    cores = calls[0][0][calls[0][0].index("--cpuset-cpus") + 1].split(",")
    assert len(set(cores)) == 2 and set(map(int, cores)) <= os.sched_getaffinity(0)
    assert result == ExecResult(stdout="out", stderr=None, return_code=0)
    assert calls == [
        (
            (
                "apptainer", "instance", "start", "--overlay", f"{tmp_path}/overlay", "--drop-caps", DROP_CAPS,
                # The launcher's home, folder and /tmp stay out, /proc/sys is read-only, the /etc files are copies.
                "--no-mount", "home,cwd,tmp",
                "--bind", f"{tmp_path}/tmp:/tmp", "--bind", f"{tmp_path}/var_tmp:/var/tmp",
                "--bind", "/proc/sys:/proc/sys:ro",
                "--bind", f"{tmp_path}/hosts:/etc/hosts", "--bind", f"{tmp_path}/resolv.conf:/etc/resolv.conf",
                "--bind", f"{tmp_path}/localtime:/etc/localtime",
                "--memory", "8192m", "--cpuset-cpus", ",".join(cores), "--nv", "--net", "--network", "ptp",
                "--bind", f"{tmp_path}:{RUNTIME_SESSION_DIR}", "--bind", volumes[0], "--bind", volumes[1],
                "/sif/task.sif", NAME,
            ),
            {"capture": True},
        ),
        (
            (
                "apptainer", "exec", "--drop-caps", DROP_CAPS, f"instance://{NAME}",
                "env", "TASK_VAR=1", "bash", "-c", "cd /app && make test",
            ),
            {"timeout": 30, "capture": True},
        ),
        (("apptainer", "instance", "stop", NAME), {"timeout": 30.0, "capture": True}),
    ]


@pytest.mark.asyncio
async def test_a_start_that_fails_says_what_apptainer_printed(tmp_path, monkeypatch):
    runtime, _ = _runtime(tmp_path, monkeypatch)

    async def refused(*args, **options):
        return 255, None, "FATAL:   could not open image /sif/task.sif: no such file or directory\n"

    monkeypatch.setattr(runtime, "_run_local_command", refused)

    with pytest.raises(RuntimeError) as failed:
        await runtime.start()

    assert str(failed.value) == (
        "apptainer instance start failed with exit code 255: "
        "FATAL:   could not open image /sif/task.sif: no such file or directory"
    )


@pytest.mark.asyncio
async def test_a_launcher_inside_an_unprivileged_container_enters_its_instance_with_nsenter(tmp_path, monkeypatch):
    """Under Slurm's Pyxis: no cgroup flags at start, and every command through nsenter, pinned with taskset."""
    runtime, calls = _runtime(tmp_path, monkeypatch, nested=True, cpus=2, memory_mb=4096, env={"HOME": "/root"})

    await runtime.start()
    result = await runtime.exec("make test", cwd="/app")

    start, command = calls[0][0], calls[-1][0]
    assert start[:3] == ("apptainer", "instance", "start")
    assert not {"--memory", "--cpuset-cpus", "--net"} & set(start)
    cores = command[2].split(",")
    assert command[:2] == ("taskset", "-c") and len(cores) == 2 and set(map(int, cores)) <= os.sched_getaffinity(0)
    assert command[3:10] == ("nsenter", "-t", "4242", "-m", "-p", "-r", "-w")
    assert command[10:15] == ("env", "-i", "/bin/sh", "-c", apptainer._IMAGE_ENV)  # the image's environment only
    assert command[-5:] == ("env", "HOME=/root", "bash", "-c", "export HOME=/root; cd /app && make test")
    assert result.stdout == "out"


@pytest.mark.asyncio
async def test_a_nested_sandbox_without_internet_runs_its_commands_in_its_own_network(tmp_path, monkeypatch):
    """Its instance has a network namespace of its own, and a command that does not enter it has the node's."""
    runtime, calls = _runtime(tmp_path, monkeypatch, nested=True, allow_internet=False)

    await runtime.start()
    await runtime.exec("make test")

    start, command = calls[0][0], calls[-1][0]
    assert start[start.index("--net") :][:3] == ("--net", "--network", "none")
    assert command[:9] == ("nsenter", "-t", "4242", "-m", "-p", "-r", "-w", "-n", "env")


def test_a_privileged_launcher_keeps_apptainers_own_exec(tmp_path, monkeypatch):
    monkeypatch.setattr(apptainer, "_in_user_namespace", lambda: False)
    spec = RuntimeSpec(backend="apptainer", image="x.sif")
    runtime = apptainer.ApptainerRuntime(spec, "sk-1", tmp_path, "run", "")
    argv = runtime._exec_argv()

    assert argv[:2] == ["apptainer", "exec"] and argv[-1] == f"instance://{runtime._instance_name}"


@pytest.mark.asyncio
@pytest.mark.parametrize("rootless", [False, True])
async def test_an_uploaded_file_is_handed_to_the_sandbox_user_only_when_rootless(tmp_path, monkeypatch, rootless):
    owners = []
    monkeypatch.setattr(apptainer.os, "chown", lambda path, uid, gid, **_: owners.append((uid, gid)))
    sandbox_user = SimpleNamespace(pw_gid=7, pw_dir="/home/agent", pw_name="agent")
    monkeypatch.setattr(apptainer.pwd, "getpwuid", lambda uid: sandbox_user)
    options = {"rootless": rootless, "uid": 1234}
    spec = RuntimeSpec(backend="apptainer", image="x.sif", options=options)
    runtime = apptainer.ApptainerRuntime(spec, "sk-1", tmp_path / "session", "run", "")
    source = tmp_path / "notes.txt"
    source.write_text("notes")

    await runtime.upload_file(str(source), f"{RUNTIME_SESSION_DIR}/notes.txt")

    assert (tmp_path / "session" / "notes.txt").read_text() == "notes"
    assert owners == ([(1234, 7)] if rootless else [])


def _local_runtime(tmp_path, monkeypatch, enter=("env",)):
    """A sandbox whose commands run on this machine in place of the instance. ``enter`` stands for entering it."""
    spec = RuntimeSpec(backend="apptainer", image="x.sif", workdir=str(tmp_path))
    runtime = apptainer.ApptainerRuntime(spec, "sk-1", tmp_path / "session", "run", "")
    monkeypatch.setattr(runtime, "_exec_argv", lambda: list(enter))
    return runtime


@pytest.mark.asyncio
async def test_a_file_copied_outside_the_session_folder_lands_at_the_path_given_with_its_mode(tmp_path, monkeypatch):
    """``sandbox`` stands for the root of the instance."""
    runtime = _local_runtime(tmp_path, monkeypatch)
    content = b"#!/bin/sh\nexit 0\n" + bytes(range(256))
    source, uploaded = tmp_path / "host/check.sh", tmp_path / "sandbox/opt/verify.sh"
    downloaded = tmp_path / "out/run.sh"
    source.parent.mkdir()
    source.write_bytes(content)
    source.chmod(0o750)

    await runtime.upload_file(str(source), str(uploaded))
    await runtime.download_file(str(uploaded), str(downloaded))

    for copy in (uploaded, downloaded):
        assert list(copy.parent.iterdir()) == [copy]  # under the name asked for, and no other
        assert (copy.read_bytes(), stat.S_IMODE(copy.stat().st_mode)) == (content, 0o750)


@pytest.mark.asyncio
async def test_a_folder_handed_to_upload_file_outside_the_session_folder_is_copied_whole(tmp_path, monkeypatch):
    """As ``docker cp`` copies one, and as the copy into the session folder does."""
    runtime = _local_runtime(tmp_path, monkeypatch)
    source, uploaded = tmp_path / "host/fixtures", tmp_path / "sandbox/opt/data"
    (source / "deep").mkdir(parents=True)
    (source / "deep/one.txt").write_text("one")

    await runtime.upload_file(str(source), str(uploaded))

    assert list(uploaded.parent.iterdir()) == [uploaded]  # under the name asked for, and no other
    assert (uploaded / "deep/one.txt").read_text() == "one"


@pytest.mark.asyncio
async def test_a_download_of_a_folder_is_refused_and_leaves_nothing_on_the_host(tmp_path, monkeypatch):
    runtime = _local_runtime(tmp_path, monkeypatch)
    (tmp_path / "sandbox/logs").mkdir(parents=True)

    with pytest.raises(RuntimeError, match="download_file failed with exit code 1"):
        await runtime.download_file(str(tmp_path / "sandbox/logs"), str(tmp_path / "out/logs"))

    assert not (tmp_path / "out/logs").exists()


@pytest.mark.asyncio
async def test_a_download_through_a_link_takes_the_mode_of_the_file_it_points_at(tmp_path, monkeypatch):
    runtime = _local_runtime(tmp_path, monkeypatch)
    target, link = tmp_path / "sandbox/reward.json", tmp_path / "sandbox/latest.json"
    target.parent.mkdir()
    target.write_text("{}")
    target.chmod(0o640)
    link.symlink_to(target.name)

    await runtime.download_file(str(link), str(tmp_path / "out/latest.json"))

    assert stat.S_IMODE((tmp_path / "out/latest.json").stat().st_mode) == 0o640


@pytest.mark.asyncio
async def test_a_download_whose_sandbox_command_fails_midway_is_an_error(tmp_path, monkeypatch):
    """The half that arrived must not count as the file: an evaluator may score what it downloads."""
    runtime = _local_runtime(tmp_path, monkeypatch, enter=("bash", "-c", "echo 644; echo half; exit 3", "_"))

    with pytest.raises(RuntimeError, match="download_file failed with exit code 3"):
        await runtime.download_file("/opt/verify.sh", str(tmp_path / "out/verify.sh"))


def test_apptainer_is_found_by_the_runtime_and_no_option_names_it():
    with pytest.raises(ValueError) as refused:
        backend(RuntimeSettings(backend="apptainer", options={"binary": "/opt/apptainer/bin/apptainer"}))

    assert str(refused.value) == "runtime.options of 'apptainer' has no binary. It reads: rootless, uid, cgroup"
    described = RuntimeSettings.model_fields["options"].description
    assert all(f"``{option}``" in described for option in apptainer.ApptainerRuntime.OPTIONS)
