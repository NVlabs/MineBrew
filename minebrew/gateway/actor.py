# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""One gateway, hosted as a Ray actor: the trainer calls it over Ray, its agents over HTTP."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import uuid
from collections.abc import Callable
from pathlib import Path

from minebrew.gateway.node import GatewayNodeManager
from minebrew.gateway.proxy import InferenceClient
from minebrew.gateway.routes import load_routes, save_routes
from minebrew.gateway.server import create_app
from minebrew.gateway.storage import SessionStore
from minebrew.task import SessionOutcome, SessionResult, SessionStatus, TaskRequest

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
        routing_replay: bool,
        reads_images: bool,
        init_workers: int,
        run_workers: int,
        postrun_workers: int,
        postrun_grace: float,
        drop_timeouts: bool,
        save_dir: str,
        session_dir: str,
        keep_sessions: bool,
        make_samples: Callable[[SessionResult, str], SessionOutcome] | None,
        keep_routes: bool,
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
            routing_replay=routing_replay,
            reads_images=reads_images,
        )
        self.storage = SessionStore(artifact_root=save_dir)
        self._node = GatewayNodeManager(
            max_init_workers=init_workers,
            max_run_workers=run_workers,
            max_postrun_workers=postrun_workers,
            storage=self.storage,
            session_base_dir=Path(session_dir),
            keep_sessions=keep_sessions,
            postrun_grace_seconds=postrun_grace,
            drop_timeouts=drop_timeouts,
            run_id=run_id,
        )
        self._save_dir = Path(save_dir)
        self._make_samples = make_samples  # None: the sessions are not trained on
        self._keep_routes = keep_routes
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
            raise RuntimeError(f"Gateway cannot reach the vLLM engines: {exc}") from exc

        await self._node.start(url)
        self._server = uvicorn.Server(
            # Some clients pass the session key in the query string.
            uvicorn.Config(
                create_app(self),
                log_level="info",
                access_log=False,
                timeout_graceful_shutdown=self._SHUTDOWN_GRACE_SECONDS,
            )
        )
        self._server_task = asyncio.create_task(self._server.serve(sockets=[sock]))
        while not self._server.started:
            if self._server_task.done():
                await self._server_task
                raise RuntimeError("Gateway stopped during startup")
            await asyncio.sleep(0.05)
        return url

    async def run_task(self, request: TaskRequest, reuse_saved: bool = False) -> list[SessionOutcome]:
        """Run the task's sessions and return how each went, with its samples, once the last one has finished.

        With ``reuse_saved`` the group is one an earlier job started: the sessions it saved count as run,
        and only the ones the group still lacks are.
        """
        if self._closing:
            raise RuntimeError("Gateway is closing")
        saved = await asyncio.to_thread(self._saved_sessions, request) if reuse_saved else []
        self._finished += len(saved)  # the trainer counts every session of the group as sent
        session_ids = [f"sk-minebrew-{uuid.uuid4()}" for _ in range(request.num_samples - len(saved))]
        for session_id in session_ids:
            self.storage.create_session(session_id, task_id=request.task_id, metadata=request.metadata)
        outcomes = await asyncio.gather(
            *(asyncio.to_thread(self._outcome, session, request.instruction) for session in saved),
            *(self._run_session(session_id, request) for session_id in session_ids),
        )
        if reuse_saved:
            logger.info(
                "Task %s: %d of %d sessions reused from disk", request.task_id, len(saved), request.num_samples
            )
        logger.info("Task %s completed with %d results", request.task_id, len(outcomes))
        return outcomes

    def _saved_sessions(self, request: TaskRequest) -> list[SessionResult]:
        """The group's sessions on disk that can stand in for running them again, oldest first.

        One is left out, and so run again, when its file does not read back as a session (a job killed
        while writing it), when it ended in ERROR (among them every session the job's end cancelled), when
        another agent ran it, or when an image or the routed experts of its traces are gone.
        """
        harness = request.agent.harness
        sessions = []
        paths = sorted((self._save_dir / f"task_{request.task_id}").glob("ses_*.json"), key=os.path.getmtime)
        for path in paths:
            try:
                payload = json.loads(path.read_text())
                payload["trajectory"].update(status=payload["status"], error=payload.get("error"))
                session = SessionResult.model_validate(payload)
                if self._keep_routes:
                    load_routes(path, session.trajectory.traces)
            except Exception as exc:
                logger.warning("Saved session %s is not reused: %s", path, str(exc)[:200])
                continue
            images = (image for trace in session.trajectory.traces for image in trace.media_paths)
            if (
                session.status == SessionStatus.ERROR
                or session.harness != harness
                or not all(os.path.exists(image) for image in images)
            ):
                continue
            sessions.append(session)
        return sessions[: request.num_samples]

    async def _run_session(self, session_id: str, request: TaskRequest) -> SessionOutcome:
        try:
            result = await self._node.run(session_id, request)
        finally:
            self.storage.delete_session(session_id)
            self._finished += 1
        await asyncio.to_thread(self._persist, result)
        return await asyncio.to_thread(self._outcome, result, request.instruction)

    def _outcome(self, session: SessionResult, instruction: str) -> SessionOutcome:
        return self._make_samples(session, instruction) if self._make_samples else SessionOutcome.of(session)

    def _persist(self, result: SessionResult) -> None:
        """Write the session where the board reads it; its status and error live at the top level only."""
        payload = result.model_dump(mode="json", exclude={"trajectory": {"traces": {"__all__": {"routed_experts"}}}})
        payload["trajectory"].pop("status", None)
        payload["trajectory"].pop("error", None)
        path = self._save_dir / f"task_{result.task_id}" / f"ses_{result.session_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        if self._keep_routes:
            save_routes(path, result.trajectory.traces)
        # Written whole or not at all: a file cut short by the job's end would be taken for a session.
        partial = path.with_name(f".{path.name}.tmp")
        partial.write_text(json.dumps(payload, separators=(",", ":"), default=str))
        os.replace(partial, path)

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
