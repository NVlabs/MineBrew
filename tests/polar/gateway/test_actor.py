from __future__ import annotations

import asyncio
import json
from typing import ClassVar

import httpx
import pytest

from polar.gateway.actor import GatewayActor
from polar.rollout.models import TaskRequest
from polar.runtime.base import BaseRuntime
from polar.runtime.models import ExecResult
from polar.trajectory.evaluator import BaseTrajectoryEvaluator


class FakeRuntime(BaseRuntime):
    """A sandbox whose agent makes one chat turn against its gateway, as a real agent would."""

    instances: ClassVar[list[FakeRuntime]] = []
    gate: ClassVar[asyncio.Event | None] = None  # when set, starting a runtime waits on it, like a slow docker create

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.started = self.stopped = False
        FakeRuntime.instances.append(self)

    @property
    def runtime_id(self) -> str:
        return self.session_id

    async def start(self) -> None:
        if FakeRuntime.gate is not None:
            await FakeRuntime.gate.wait()
        assert not self.stopped, "a runtime was torn down while it was still being created"
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def exec(self, command, *, cwd=None, env=None, timeout_sec=None) -> ExecResult:
        if command == "agent":
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{env['OPENAI_BASE_URL']}/chat/completions",
                    json={"model": "openai/policy", "messages": [{"role": "user", "content": "Fix it."}]},
                    headers={"authorization": f"Bearer {env['OPENAI_API_KEY']}"},
                )
            return ExecResult(stdout=response.text, return_code=0 if response.is_success else 1)
        return ExecResult(return_code=0)

    async def upload_file(self, local_path, remote_path) -> None: ...

    async def upload_dir(self, local_path, remote_path) -> None: ...

    async def download_file(self, remote_path, local_path) -> None: ...

    async def download_dir(self, remote_path, local_path) -> None: ...


@pytest.fixture(autouse=True)
def _fresh_runtimes():
    FakeRuntime.instances, FakeRuntime.gate = [], None


def _engine(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/health":
        return httpx.Response(200)
    return httpx.Response(
        200,
        json={
            "prompt_token_ids": [1, 2],
            "choices": [
                {
                    "index": 0,
                    "token_ids": [3, 4],
                    "message": {"role": "assistant", "content": "Fixed."},
                    "finish_reason": "stop",
                    "logprobs": {"content": [{"logprob": -0.1}, {"logprob": -0.2}]},
                }
            ],
        },
    )


def _gateway(tmp_path, *, init_workers: int = 2) -> GatewayActor:
    gateway = GatewayActor(
        engine_urls=["http://engine:8000"],
        model_served="policy",
        max_tokens=16,
        max_total_tokens=64,
        temperature=1.0,
        top_p=1.0,
        init_workers=init_workers,
        run_workers=2,
        postrun_workers=2,
        postrun_grace=30.0,
        drop_timeouts=False,
        save_dir=str(tmp_path),
        run_id="run-test",
        advertise_host="127.0.0.1",
        port=0,
    )
    gateway.inference._client = httpx.AsyncClient(transport=httpx.MockTransport(_engine))
    return gateway


def _request(num_samples: int, evaluator: dict | None = None) -> TaskRequest:
    return TaskRequest(
        task_id="task-1",
        instruction="Fix it.",
        num_samples=num_samples,
        timeout_seconds=60.0,
        runtime={"image": "fake", "import_path": f"{__name__}:FakeRuntime"},
        agent={"harness": "shell", "custom_shell": {"command": "agent"}},
        evaluator=evaluator or {"strategy": "session_completed"},
        metadata={"task_name": "fix"},
    )


@pytest.mark.asyncio
async def test_run_task_returns_every_session_and_keeps_nothing_but_the_result_files(tmp_path):
    gateway = _gateway(tmp_path)
    url = await gateway.start()
    try:
        result = await gateway.run_task(_request(num_samples=3))
        async with httpx.AsyncClient() as client:
            late = await client.post(
                f"{url}/v1/chat/completions",
                json={"messages": [{"role": "user", "content": "again"}]},
                headers={"authorization": f"Bearer {result.results[0].session_id}"},
            )
    finally:
        await gateway.close()

    assert [session.status for session in result.results] == ["COMPLETED"] * 3
    for session in result.results:
        [trace] = session.trajectory.traces
        assert (trace.prompt_ids, trace.response_ids, trace.reward) == ([1, 2], [3, 4], 1.0)
        assert session.node_id == url
        saved = json.loads((tmp_path / "task_task-1" / f"ses_{session.session_id}.json").read_text())
        assert saved["status"] == "COMPLETED" and "status" not in saved["trajectory"]
        assert session.session_id not in gateway.storage
    assert len({session.session_id for session in result.results}) == 3
    assert gateway.finished_sessions() == 3
    assert late.status_code == 401  # the session is over, so its key no longer opens the proxy
    assert not any((tmp_path / "sessions").iterdir())
    assert [(runtime.run_id, runtime.started, runtime.stopped) for runtime in FakeRuntime.instances] == [
        ("run-test", True, True)
    ] * 3


@pytest.mark.asyncio
async def test_close_waits_for_inflight_init_and_leaves_no_runtime_behind(tmp_path):
    gateway = _gateway(tmp_path, init_workers=2)
    await gateway.start()
    FakeRuntime.gate = asyncio.Event()
    task = asyncio.create_task(gateway.run_task(_request(num_samples=3)))
    while len(FakeRuntime.instances) < 2:  # two INITs are creating containers, the third waits its turn
        await asyncio.sleep(0.01)

    closing = asyncio.create_task(gateway.close())
    await asyncio.sleep(0.1)
    assert not closing.done()
    FakeRuntime.gate.set()
    await asyncio.wait_for(closing, timeout=5.0)
    result = await asyncio.wait_for(task, timeout=5.0)

    assert [session.error for session in result.results] == ["session cancelled"] * 3
    assert len(FakeRuntime.instances) == 2
    assert all(runtime.started and runtime.stopped for runtime in FakeRuntime.instances)
    with pytest.raises(RuntimeError, match="closing"):
        await gateway.run_task(_request(num_samples=1))


@pytest.mark.asyncio
async def test_close_does_not_wait_on_an_inflight_turn_that_never_returns(tmp_path, monkeypatch):
    monkeypatch.setattr(GatewayActor, "_SHUTDOWN_GRACE_SECONDS", 0.5)
    reached, never = asyncio.Event(), asyncio.Event()

    async def hung_engine(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200)
        reached.set()
        await never.wait()

    gateway = _gateway(tmp_path)
    gateway.inference._client = httpx.AsyncClient(transport=httpx.MockTransport(hung_engine))
    url = await gateway.start()
    gateway.storage.create_session("sk-polar-hung", task_id="task-1", metadata={})
    async with httpx.AsyncClient(timeout=None) as client:  # an agent that holds its socket open, like a dead sandbox
        turn = asyncio.create_task(
            client.post(
                f"{url}/v1/chat/completions",
                json={"messages": [{"role": "user", "content": "Fix it."}]},
                headers={"authorization": "Bearer sk-polar-hung"},
            )
        )
        await asyncio.wait_for(reached.wait(), timeout=5.0)
        await asyncio.wait_for(gateway.close(), timeout=5.0)
        turn.cancel()
        await asyncio.gather(turn, return_exceptions=True)


class HungEvaluator(BaseTrajectoryEvaluator):
    """A grader stuck in its fresh runtime, which closing the session's own runtime does not reach."""

    reached: ClassVar[asyncio.Event]

    async def evaluate(self, trajectory, **runtime):
        assert runtime["fresh_eval_runtime"] is not None
        HungEvaluator.reached.set()
        await asyncio.Event().wait()


@pytest.mark.asyncio
async def test_close_drops_an_eval_running_in_a_fresh_runtime(tmp_path):
    HungEvaluator.reached = asyncio.Event()
    gateway = _gateway(tmp_path)
    await gateway.start()
    evaluator = {"strategy": f"{__name__}:HungEvaluator", "refresh_runtime": True}
    task = asyncio.create_task(gateway.run_task(_request(num_samples=1, evaluator=evaluator)))
    await asyncio.wait_for(HungEvaluator.reached.wait(), timeout=5.0)

    await asyncio.wait_for(gateway.close(), timeout=5.0)
    result = await asyncio.wait_for(task, timeout=5.0)

    assert [session.error for session in result.results] == ["session cancelled"]
    session_id = result.results[0].session_id
    assert [runtime.session_id for runtime in FakeRuntime.instances] == [session_id, f"{session_id}-eval"]
    assert all(runtime.stopped for runtime in FakeRuntime.instances)
