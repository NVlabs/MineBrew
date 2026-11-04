"""One Polar gateway, hosted as a Ray actor: the trainer calls it over Ray, its agents over HTTP."""

from __future__ import annotations

import asyncio
import json
import logging
import socket
import uuid
from pathlib import Path

from polar.gateway.node import GatewayNodeManager
from polar.gateway.proxy import InferenceClient
from polar.gateway.server import create_app
from polar.gateway.storage import SessionStore
from polar.rollout.models import SessionResult, TaskRequest, TaskResult
from polar.trajectory.registry import default_builder_registry, default_evaluator_registry

logger = logging.getLogger(__name__)


class GatewayActor:
    """Run each task's sessions through INIT, RUN and POSTRUN, and proxy their agents' LLM calls.

    Every setting comes from the trainer, so none has a default here.
    """

    # When the server stops, every session is already cancelled and nothing an agent still awaits gets recorded.
    # Uvicorn would otherwise wait forever on those requests, e.g. from a sandbox that died without closing its socket.
    _SHUTDOWN_GRACE_SECONDS = 5.0

    def __init__(
        self,
        *,
        engine_urls: list[str],
        model_served: str,
        max_tokens: int | None,
        max_total_tokens: int,
        temperature: float,
        top_p: float,
        init_workers: int,
        run_workers: int,
        postrun_workers: int,
        postrun_grace: float,
        drop_timeouts: bool,
        save_dir: str,
        run_id: str,
        advertise_host: str | None,
        port: int,
    ) -> None:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)
        self.model_served = model_served
        self.inference = InferenceClient(
            engine_urls,
            max_tokens=max_tokens,
            max_total_tokens=max_total_tokens,
            temperature=temperature,
            top_p=top_p,
        )
        self.storage = SessionStore(artifact_root=save_dir)
        self._node = GatewayNodeManager(
            max_init_workers=init_workers,
            max_run_workers=run_workers,
            max_postrun_workers=postrun_workers,
            storage=self.storage,
            builders=default_builder_registry(),
            evaluators=default_evaluator_registry(),
            session_base_dir=Path(save_dir) / "sessions",
            postrun_grace_seconds=postrun_grace,
            drop_timeouts=drop_timeouts,
            run_id=run_id,
        )
        self._save_dir = Path(save_dir)
        self._advertise_host = advertise_host
        self._port = port
        self._server = None
        self._server_task: asyncio.Task | None = None
        self._finished = 0
        self._closing = False

    async def start(self) -> str:
        """Serve the proxy on every interface and return the URL agents reach it at."""
        import uvicorn

        sock = socket.socket()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", self._port))
        if self._advertise_host is None:
            import ray

            self._advertise_host = ray.util.get_node_ip_address()
        url = f"http://{self._advertise_host}:{sock.getsockname()[1]}"
        try:
            await self.inference.health()
        except Exception as exc:
            sock.close()
            raise RuntimeError(f"Polar gateway cannot reach the vLLM engines: {exc}") from exc

        await self._node.start(url)
        self._server = uvicorn.Server(
            uvicorn.Config(create_app(self), log_level="info", timeout_graceful_shutdown=self._SHUTDOWN_GRACE_SECONDS)
        )
        self._server_task = asyncio.create_task(self._server.serve(sockets=[sock]))
        while not self._server.started:
            if self._server_task.done():
                await self._server_task
                raise RuntimeError("Polar gateway stopped during startup")
            await asyncio.sleep(0.05)
        return url

    async def run_task(self, request: TaskRequest) -> TaskResult:
        """Run the task's sessions and return them once the last one has finished."""
        if self._closing:
            raise RuntimeError("Polar gateway is closing")
        session_ids = [f"sk-polar-{uuid.uuid4()}" for _ in range(request.num_samples)]
        for session_id in session_ids:
            self.storage.create_session(session_id, task_id=request.task_id, metadata=request.metadata)
        results = await asyncio.gather(*(self._run_session(session_id, request) for session_id in session_ids))
        logger.info("Task %s completed with %d results", request.task_id, len(results))
        return TaskResult(task_id=request.task_id, instruction=request.instruction, results=list(results))

    async def _run_session(self, session_id: str, request: TaskRequest) -> SessionResult:
        try:
            result = await self._node.run(session_id, request)
        finally:
            self.storage.delete_session(session_id)
            self._finished += 1
        await asyncio.to_thread(self._persist, result)
        return result

    def _persist(self, result: SessionResult) -> None:
        """Write the session where the board reads it; its status and error live at the top level only."""
        payload = result.model_dump(mode="json")
        payload["trajectory"].pop("status", None)
        payload["trajectory"].pop("error", None)
        path = self._save_dir / f"task_{result.task_id}" / f"ses_{result.session_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, separators=(",", ":"), default=str))

    def finished_sessions(self) -> int:
        """Sessions this gateway has finished since it started; the trainer subtracts it from what it sent."""
        return self._finished

    def pause(self) -> None:
        self.inference.pause_generation()

    def resume(self) -> None:
        self.inference.resume_generation()

    async def close(self) -> None:
        """Refuse new tasks, tear down every session's runtimes, then stop serving."""
        self._closing = True
        await self._node.close()
        if self._server is not None:
            self._server.should_exit = True
            await asyncio.gather(self._server_task, return_exceptions=True)
        await self.inference.close()
        self.storage.close()
