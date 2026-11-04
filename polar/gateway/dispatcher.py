"""Stage-isolated session dispatcher for gateway execution.

Drives four stages — INIT, READY, RUNNING, POSTRUN — each with an isolated
worker pool. Queued vs. executing within a stage is the `inflight` bool on
`ManagedSession`, so the stage enum stays small. Eval-runtime prewarm is an
ad-hoc background task owned by the session handler, not a dedicated stage.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Awaitable, Callable

from polar.agent.models import AgentRunResult
from polar.rollout.models import SessionResult, TaskRequest
from polar.rollout.timer import StageTimer
from polar.runtime.base import BaseRuntime
from polar.runtime.models import ExecInput

logger = logging.getLogger(__name__)

StageCallback = Callable[["ManagedSession"], Awaitable[None]]


class SessionStage(str, Enum):
    INIT = "INIT"
    READY = "READY"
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
    postrun_steps: list[ExecInput] = field(default_factory=list)
    eval_prewarm_task: asyncio.Task | None = None
    cancel_requested: bool = False
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    execution_deadline: float | None = None
    stage: SessionStage = SessionStage.INIT
    inflight: bool = False


class SessionDispatcher:
    """Drive INIT -> READY -> RUNNING -> POSTRUN with isolated worker pools."""

    def __init__(
        self,
        *,
        max_init_workers: int,
        max_run_workers: int,
        max_postrun_workers: int,
    ) -> None:
        if max_init_workers < 1 or max_run_workers < 1 or max_postrun_workers < 1:
            raise ValueError("all stage worker counts must be at least 1")
        self.max_init_workers = max_init_workers
        self.max_run_workers = max_run_workers
        self.max_postrun_workers = max_postrun_workers
        self.on_init: StageCallback | None = None
        self.on_run: StageCallback | None = None
        self.on_postrun: StageCallback | None = None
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
        if self._started:
            return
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
            managed.cancel_requested = True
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
            if managed.session_id in self._sessions:
                raise ValueError(f"session {managed.session_id} is already enqueued")
            self._sessions[managed.session_id] = managed
        await self._init_queue.put(managed.session_id)

    async def _wait_for(self, predicate: Callable[[], bool]) -> None:
        async with self._changed:
            await self._changed.wait_for(predicate)

    async def _notify(self) -> None:
        async with self._changed:
            self._changed.notify_all()

    # ------------------------------------------------------------------
    # Workers
    # ------------------------------------------------------------------

    async def _init_worker(self) -> None:
        while True:
            session_id = await self._init_queue.get()
            # Counted before the first await, so stop() cannot miss an INIT that is about to start.
            self._initializing += 1
            try:
                managed = await self._begin(session_id, SessionStage.INIT)
                if managed is None:
                    continue
                if self._closing:
                    managed.cancel_requested = True
                if not (managed.cancel_requested or managed.final_result is not None):
                    await self._safe_invoke(self.on_init, managed, SessionStage.INIT)
            finally:
                self._initializing -= 1
                await self._notify()
            await self._finish_init(managed)

    async def _run_worker(self) -> None:
        while True:
            session_id = await self._ready_queue.get()
            managed = await self._begin(session_id, SessionStage.RUNNING)
            if managed is None:
                continue
            if not (managed.cancel_requested or managed.final_result is not None):
                await self._safe_invoke(self.on_run, managed, SessionStage.RUNNING)
            await self._transition_to_postrun(managed)

    async def _postrun_worker(self) -> None:
        while True:
            session_id = await self._postrun_queue.get()
            managed = await self._begin(session_id, SessionStage.POSTRUN)
            if managed is None:
                continue
            await self._safe_invoke(self.on_postrun, managed, SessionStage.POSTRUN)
            if not managed.done.done():
                managed.done.set_exception(RuntimeError(f"session {session_id} ended without a result"))
            async with self._lock:
                self._sessions.pop(session_id, None)
            await self._notify()

    async def _safe_invoke(
        self, callback: StageCallback | None, managed: ManagedSession, stage: SessionStage
    ) -> None:
        if callback is None:
            logger.error("Dispatcher stage %s has no callback", stage)
            return
        try:
            await callback(managed)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "Dispatcher stage %s failed for session %s", stage, managed.session_id
            )

    async def _begin(self, session_id: str, stage: SessionStage) -> ManagedSession | None:
        """Mark the session as inflight in *stage*. Returns None if session is gone."""
        async with self._lock:
            managed = self._sessions.get(session_id)
            if managed is None:
                return None
            managed.stage = stage
            managed.inflight = True
        return managed

    async def _finish_init(self, managed: ManagedSession) -> None:
        """After INIT callback returns, move to READY (waiting a run slot) or POSTRUN."""
        if managed.cancel_requested or managed.final_result is not None:
            await self._move_to_postrun(managed)
            return

        async with self._lock:
            if managed.session_id not in self._sessions:
                return
            managed.stage = SessionStage.READY
            managed.inflight = False

        acquired = await self._acquire_ready_slot(managed)
        if not acquired:
            await self._move_to_postrun(managed, release_ready=False)
            return
        await self._ready_queue.put(managed.session_id)

    async def _transition_to_postrun(self, managed: ManagedSession) -> None:
        # The RUN callback is done (or was skipped). The ready slot is released
        # back to the pool on exit of RUNNING.
        self._ready_slots.release()
        await self._move_to_postrun(managed, release_ready=False)

    async def _move_to_postrun(
        self, managed: ManagedSession, *, release_ready: bool = True
    ) -> None:
        async with self._lock:
            if managed.session_id not in self._sessions:
                return
            if managed.stage == SessionStage.POSTRUN:
                return
            if release_ready and managed.stage == SessionStage.READY and not managed.inflight:
                self._ready_slots.release()
            managed.stage = SessionStage.POSTRUN
            managed.inflight = False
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
