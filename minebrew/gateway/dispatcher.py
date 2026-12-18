# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Session dispatcher for gateway execution.

A session passes through three stages, INIT, RUNNING and POSTRUN, each with a worker pool of its own. Between
INIT and RUNNING it waits for a run slot (READY). The evaluator's fresh runtime is prepared by a background task
of the session handler, with no stage of its own.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Awaitable, Callable

from minebrew.gateway import session_label
from minebrew.gateway.timer import StageTimer
from minebrew.harness.models import AgentRunResult
from minebrew.runtime.base import BaseRuntime
from minebrew.task import SessionResult, TaskRequest

logger = logging.getLogger(__name__)

StageCallback = Callable[["ManagedSession"], Awaitable[None]]


class SessionStage(str, Enum):
    INIT = "INIT"
    RUNNING = "RUNNING"
    POSTRUN = "POSTRUN"


def _new_future() -> asyncio.Future[SessionResult]:
    return asyncio.get_running_loop().create_future()


@dataclass(slots=True)
class ManagedSession:
    """Per-session state flowing through the gateway dispatcher."""

    session_id: str
    request: TaskRequest
    timer: StageTimer
    session_dir: Path
    artifacts_dir: Path
    done: asyncio.Future[SessionResult] = field(default_factory=_new_future)
    runtime: BaseRuntime | None = None
    agent_result: AgentRunResult | None = None
    final_result: SessionResult | None = None
    eval_prewarm_task: asyncio.Task | None = None
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    execution_deadline: float | None = None


class SessionDispatcher:
    """Drive each session through INIT, RUNNING and POSTRUN, one worker pool per stage."""

    def __init__(
        self,
        *,
        max_init_workers: int,
        max_run_workers: int,
        max_postrun_workers: int,
        on_init: StageCallback,
        on_run: StageCallback,
        on_postrun: StageCallback,
    ) -> None:
        if max_init_workers < 1 or max_run_workers < 1 or max_postrun_workers < 1:
            raise ValueError("all stage worker counts must be at least 1")
        self.max_init_workers = max_init_workers
        self.max_run_workers = max_run_workers
        self.max_postrun_workers = max_postrun_workers
        self.on_init = on_init
        self.on_run = on_run
        self.on_postrun = on_postrun
        self._init_queue: asyncio.Queue[str] = asyncio.Queue()
        self._ready_queue: asyncio.Queue[str] = asyncio.Queue()
        self._postrun_queue: asyncio.Queue[str] = asyncio.Queue()
        self._ready_slots = asyncio.Semaphore(max_run_workers)
        self._sessions: dict[str, ManagedSession] = {}
        self._lock = asyncio.Lock()
        self._workers: list[asyncio.Task[None]] = []
        self._started = False
        self._closing = False
        self._initializing = 0
        self._changed = asyncio.Condition()

    async def start(self) -> None:
        self._workers = [
            *(asyncio.create_task(self._init_worker()) for _ in range(self.max_init_workers)),
            *(asyncio.create_task(self._run_worker()) for _ in range(self.max_run_workers)),
            *(asyncio.create_task(self._postrun_worker()) for _ in range(self.max_postrun_workers)),
        ]
        self._started = True

    async def stop(self) -> None:
        """Cancel every session and return once each has torn its runtimes down.

        A runtime is attached to its session before it starts, and stopping one while its
        container is still being created leaves the container behind. So INIT takes no new
        sessions, the runtimes are torn down only once the in-flight INITs have returned, and
        every cancelled session still passes through POSTRUN, which tears down the rest.
        """
        if not self._started:
            return
        self._closing = True
        async with self._lock:
            sessions = list(self._sessions.values())
        for managed in sessions:
            managed.cancel_event.set()
        await self._wait_for(lambda: self._initializing == 0)
        await asyncio.gather(
            *(managed.runtime.cancel() for managed in sessions if managed.runtime is not None),
            return_exceptions=True,
        )
        await self._wait_for(lambda: not self._sessions)
        for task in self._workers:
            task.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()
        self._started = False

    async def enqueue(self, managed: ManagedSession) -> None:
        if not self._started or self._closing:
            raise RuntimeError("dispatcher is not accepting sessions")
        async with self._lock:
            self._sessions[managed.session_id] = managed
        await self._init_queue.put(managed.session_id)

    async def _wait_for(self, predicate: Callable[[], bool]) -> None:
        async with self._changed:
            await self._changed.wait_for(predicate)

    async def _notify(self) -> None:
        async with self._changed:
            self._changed.notify_all()

    async def _init_worker(self) -> None:
        while True:
            session_id = await self._init_queue.get()
            # Counted before the first await, so stop() cannot miss an INIT that is about to start.
            self._initializing += 1
            try:
                managed = await self._begin(session_id)
                if not (managed.cancel_event.is_set() or managed.final_result is not None):
                    await self._safe_invoke(self.on_init, managed, SessionStage.INIT)
            finally:
                self._initializing -= 1
                await self._notify()
            await self._finish_init(managed)

    async def _run_worker(self) -> None:
        while True:
            session_id = await self._ready_queue.get()
            managed = await self._begin(session_id)
            if not (managed.cancel_event.is_set() or managed.final_result is not None):
                await self._safe_invoke(self.on_run, managed, SessionStage.RUNNING)
            await self._transition_to_postrun(managed)

    async def _postrun_worker(self) -> None:
        while True:
            session_id = await self._postrun_queue.get()
            managed = await self._begin(session_id)
            await self._safe_invoke(self.on_postrun, managed, SessionStage.POSTRUN)
            if not managed.done.done():
                managed.done.set_exception(RuntimeError(f"session {session_label(session_id)} ended without a result"))
            async with self._lock:
                self._sessions.pop(session_id, None)
            await self._notify()

    async def _safe_invoke(self, callback: StageCallback, managed: ManagedSession, stage: SessionStage) -> None:
        try:
            await callback(managed)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "Dispatcher stage %s failed for session %s", stage, session_label(managed.session_id)
            )

    async def _begin(self, session_id: str) -> ManagedSession:
        """The session a worker took from its queue."""
        async with self._lock:
            return self._sessions[session_id]

    async def _finish_init(self, managed: ManagedSession) -> None:
        """After INIT callback returns, move to READY (waiting a run slot) or POSTRUN."""
        if managed.cancel_event.is_set() or managed.final_result is not None:
            await self._move_to_postrun(managed)
            return

        acquired = await self._acquire_ready_slot(managed)
        if not acquired:
            await self._move_to_postrun(managed)
            return
        await self._ready_queue.put(managed.session_id)

    async def _transition_to_postrun(self, managed: ManagedSession) -> None:
        # The RUN callback is done (or was skipped). The ready slot is released
        # back to the pool on exit of RUNNING.
        self._ready_slots.release()
        await self._move_to_postrun(managed)

    async def _move_to_postrun(self, managed: ManagedSession) -> None:
        await self._postrun_queue.put(managed.session_id)

    async def _acquire_ready_slot(self, managed: ManagedSession) -> bool:
        """Race the semaphore against session cancellation. Returns True on acquire."""
        if managed.cancel_event.is_set() or managed.final_result is not None:
            return False
        acquire_task = asyncio.create_task(self._ready_slots.acquire())
        cancel_task = asyncio.create_task(managed.cancel_event.wait())
        try:
            done, _ = await asyncio.wait(
                {acquire_task, cancel_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            cancel_task.cancel()
            if not acquire_task.done():
                acquire_task.cancel()
        # If we managed to acquire the semaphore despite cancellation, release it
        # so it doesn't leak to a later session.
        acquired = acquire_task in done and not acquire_task.cancelled() and acquire_task.exception() is None
        if managed.cancel_event.is_set() or managed.final_result is not None:
            if acquired:
                self._ready_slots.release()
            return False
        return acquired
