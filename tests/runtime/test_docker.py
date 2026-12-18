"""The docker commands a sandbox is created and driven with. They are recorded, not run: no Docker daemon is needed."""

import os

import pytest

from minebrew.runtime import create_runtime
from minebrew.runtime.models import ExecResult, RuntimeSpec

NAME, SESSION = "minebrew-0f2c10bf3d128c71", "/minebrew/session"


def _runtime(tmp_path, monkeypatch, **spec):
    """A Docker sandbox of session ``sk-1`` in run ``run-7``, and the commands it has issued so far."""
    runtime = create_runtime(RuntimeSpec(image="task:1", **spec), "sk-1", tmp_path, "run-7", "http://gateway")
    calls = []

    async def run(*args, **options):
        calls.append((args, options))
        return 0, str(os.getuid()) if args[-2:] == ("id", "-u") else "out", None

    monkeypatch.setattr(runtime, "_run_local_command", run)
    return runtime, calls


@pytest.mark.asyncio
async def test_create_passes_the_runs_label_and_the_tasks_network_limits_and_volumes(tmp_path, monkeypatch):
    volumes = ["/var/run/docker.sock:/var/run/docker.sock", "/data:/data:ro"]
    runtime, calls = _runtime(
        tmp_path, monkeypatch, network="bridge", gpus=2, cpus=4, memory_mb=8192, volumes=volumes, env={"TASK_VAR": "1"}
    )

    await runtime.start()

    assert [args for args, _ in calls] == [
        (
            "docker", "create", "--name", NAME, "--label", "minebrew.run=run-7",
            "--network", "bridge", "--gpus", "2", "--cpus", "4", "--memory", "8192m",
            "-v", f"{tmp_path}:{SESSION}", "-v", volumes[0], "-v", volumes[1],
            "task:1", "sleep", "infinity",
        ),
        ("docker", "start", NAME),
        ("docker", "exec", NAME, "id", "-u"),  # the image's user is the host's, so the session folder needs no chmod
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("spec", "network"),
    [
        ({}, ["--network", "host"]),
        ({"network": None}, []),
        ({"allow_internet": False}, ["--network", "none"]),
        ({"allow_internet": False, "network": None}, ["--network", "none"]),
    ],
)
async def test_a_task_without_limits_is_created_with_its_network_and_the_session_folder_only(
    tmp_path, monkeypatch, spec, network
):
    runtime, calls = _runtime(tmp_path, monkeypatch, **spec)

    await runtime.start()

    assert calls[0][0] == (
        "docker", "create", "--name", NAME, "--label", "minebrew.run=run-7", *network,
        "-v", f"{tmp_path}:{SESSION}", "task:1", "sleep", "infinity",
    )


@pytest.mark.asyncio
async def test_exec_passes_the_callers_env_cwd_timeout_and_user(tmp_path, monkeypatch):
    runtime, calls = _runtime(tmp_path, monkeypatch, workdir="/app", env={"TASK_VAR": "1"})

    result = await runtime.exec("make test", env={"A": "1", "B": "two words"}, timeout_sec=30)
    await runtime.exec("chmod +x run.sh", cwd="/tests", root=True)

    assert result == ExecResult(stdout="out", stderr=None, return_code=0)
    assert calls == [
        # The task's own env is not added here: on Docker a command gets what its caller passes.
        (
            ("docker", "exec", "-w", "/app", "-e", "A=1", "-e", "B=two words", NAME, "bash", "-c", "make test"),
            {"timeout": 30, "capture": True},
        ),
        (
            ("docker", "exec", "--user", "root", "-w", "/tests", NAME, "bash", "-c", "chmod +x run.sh"),
            {"timeout": None, "capture": True},
        ),
    ]


@pytest.mark.asyncio
async def test_exec_without_a_workdir_runs_in_the_session_folder(tmp_path, monkeypatch):
    runtime, calls = _runtime(tmp_path, monkeypatch)

    await runtime.exec("true")

    assert calls[0][0] == ("docker", "exec", "-w", SESSION, NAME, "bash", "-c", "true")
