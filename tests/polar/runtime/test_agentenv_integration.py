"""Checks against a live AgentENV cluster.

Needs E2B_API_URL, E2B_SANDBOX_URL, E2B_API_KEY and POLAR_AGENTENV_TEMPLATE, a template built with
``TEMPLATE_LAYER`` last (``_asset/smoke_docker/make_tasks.py`` builds one from python:3.12-slim).
"""

from __future__ import annotations

import asyncio
import os
import stat
import time
import uuid
from pathlib import Path

import pytest
from e2b import AsyncSandbox, SandboxQuery

from polar.runtime.agentenv import AgentEnvRuntime
from polar.runtime.models import RuntimeSpec

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (os.environ.get("E2B_API_URL") and os.environ.get("POLAR_AGENTENV_TEMPLATE")),
        reason="needs an AgentENV cluster (E2B_API_URL) and a template (POLAR_AGENTENV_TEMPLATE)",
    ),
]


def _session(tmp_path: Path, body, run_id: str | None = None):
    """Run ``body(runtime)`` in a fresh sandbox and stop it afterwards."""

    async def scenario():
        spec = RuntimeSpec(backend="agentenv", image=os.environ["POLAR_AGENTENV_TEMPLATE"])
        runtime = AgentEnvRuntime(
            spec, f"sk-polar-{uuid.uuid4()}", tmp_path, run_id or f"it-{uuid.uuid4().hex[:8]}", "http://127.0.0.1:1"
        )
        await runtime.start()
        try:
            return await body(runtime)
        finally:
            await runtime.stop()

    return asyncio.run(scenario())


def test_exec_timeout_and_upload_round_trip(tmp_path):
    source = tmp_path / "source"
    (source / "nested").mkdir(parents=True)
    (source / "run.sh").write_text("#!/bin/bash\necho ran\n")
    (source / "run.sh").chmod(0o755)
    (source / "nested" / "data.txt").write_text("payload")

    async def body(runtime):
        failed = await runtime.exec("echo out; echo err >&2; exit 3")
        started = time.monotonic()
        timed_out = await runtime.exec("sleep 60", timeout_sec=2)
        elapsed = time.monotonic() - started
        await runtime.upload_dir(str(source), "/srv/tests")
        ran = await runtime.exec("/srv/tests/run.sh")
        await runtime.upload_file(str(source / "nested" / "data.txt"), "/srv/one/copy.txt")
        await runtime.download_dir("/srv/tests", str(tmp_path / "back"))
        await runtime.download_file("/srv/one/copy.txt", str(tmp_path / "copy.txt"))
        return failed, timed_out, elapsed, ran

    failed, timed_out, elapsed, ran = _session(tmp_path, body)

    assert (failed.return_code, failed.stdout, failed.stderr) == (3, "out\n", "err\n")
    assert timed_out.return_code == -1 and elapsed < 10
    assert (ran.return_code, ran.stdout) == (0, "ran\n")
    assert (tmp_path / "back" / "nested" / "data.txt").read_text() == "payload"
    assert stat.S_IMODE((tmp_path / "back" / "run.sh").stat().st_mode) == 0o755
    assert (tmp_path / "copy.txt").read_text() == "payload"


def test_sandbox_is_created_to_die_on_timeout(tmp_path):
    async def body(runtime):
        return await AsyncSandbox.get_info(runtime.runtime_id)

    info = _session(tmp_path, body)

    assert info.lifecycle["on_timeout"] == "kill"
    assert info.metadata["polar_session"].startswith("sk-polar-")


def test_login_shell_keeps_the_image_path(tmp_path):
    async def body(runtime):
        path = await runtime.exec('echo "$PATH"')
        baked = await runtime.exec("cat /etc/profile.d/zz-image-path.sh")
        return path.stdout.strip(), baked.stdout.strip()

    path, baked = _session(tmp_path, body)

    assert baked == f'export PATH="{path}"'


def test_template_sandbox_has_free_disk(tmp_path):
    async def body(runtime):
        return (await runtime.exec("df -Pk / | tail -1")).stdout.split()

    free_mib = int(_session(tmp_path, body)[3]) // 1024
    print(f"free on / in a template sandbox: {free_mib} MiB")
    assert free_mib >= 1024


def test_stop_leaves_nothing_under_the_run(tmp_path):
    run_id = f"it-{uuid.uuid4().hex[:8]}"

    async def body(runtime):
        return runtime.runtime_id

    _session(tmp_path, body, run_id)

    async def listed():
        for _ in range(20):
            sandboxes = await AsyncSandbox.list(query=SandboxQuery(metadata={"polar_run": run_id})).next_items()
            if not sandboxes:
                return []
            await asyncio.sleep(0.5)
        return sandboxes

    assert asyncio.run(listed()) == []
