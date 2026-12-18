# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Gateway-node execution lifecycle for rollout sessions."""

from __future__ import annotations

import asyncio
import logging
import shutil
from contextlib import suppress
from pathlib import Path
from tempfile import mkdtemp

from minebrew.gateway import session_label
from minebrew.gateway.dispatcher import ManagedSession, SessionDispatcher
from minebrew.gateway.storage import SessionStore
from minebrew.gateway.timer import StageTimer
from minebrew.harness import AgentRunResult, create_harness
from minebrew.runtime import BaseRuntime, ExecInput, PrepareAction, create_runtime
from minebrew.runtime.base import RUNTIME_AGENT_LOG_DIR, RUNTIME_ARTIFACTS_DIR, RUNTIME_LOGS_DIR, RUNTIME_SESSION_DIR
from minebrew.task import SessionResult, TaskRequest
from minebrew.trajectory import BUILDERS, EVALUATORS, EvalContext, EvalResult, EvaluatorSpec, Trajectory

logger = logging.getLogger(__name__)


class GatewayExecutionTimeout(TimeoutError):
    """Raised when a session exhausts its shared gateway execution budget."""


class GatewayNodeManager:
    """Run each session's INIT, RUN and POSTRUN stages on one gateway node."""

    def __init__(
        self,
        *,
        max_init_workers: int,
        max_run_workers: int,
        max_postrun_workers: int,
        storage: SessionStore,
        session_base_dir: Path,
        keep_sessions: bool,
        postrun_grace_seconds: float,
        drop_timeouts: bool,
        run_id: str,
    ) -> None:
        self.gateway_url = ""
        self.postrun_grace_seconds = postrun_grace_seconds
        self.drop_timeouts = drop_timeouts
        self.run_id = run_id
        self.storage = storage
        self._session_base_dir = session_base_dir
        self._keep_sessions = keep_sessions
        self._dispatcher = SessionDispatcher(
            max_init_workers=max_init_workers,
            max_run_workers=max_run_workers,
            max_postrun_workers=max_postrun_workers,
            on_init=self._handle_init,
            on_run=self._handle_run,
            on_postrun=self._handle_postrun,
        )

    async def start(self, gateway_url: str) -> None:
        """Serve sessions whose agents reach this gateway at ``gateway_url``."""
        self.gateway_url = gateway_url
        self._session_base_dir.mkdir(parents=True, exist_ok=True)
        await self._dispatcher.start()

    async def close(self) -> None:
        await self._dispatcher.stop()

    async def run(self, session_id: str, request: TaskRequest) -> SessionResult:
        """Run one session through INIT, RUN and POSTRUN and return its result."""
        timer = StageTimer()
        timer.mark("dispatch", "started")
        # The whole id, as in the session's file (ses_<id>.json), so a kept folder can be matched to it.
        session_dir = Path(mkdtemp(prefix=f"session-{session_id}-", dir=self._session_base_dir))
        artifacts_dir = session_dir / "artifacts"
        artifacts_dir.mkdir()
        (session_dir / "logs" / "agent").mkdir(parents=True)
        managed = ManagedSession(
            session_id=session_id,
            request=request,
            timer=timer,
            session_dir=session_dir,
            artifacts_dir=artifacts_dir,
        )
        try:
            await self._dispatcher.enqueue(managed)
        except Exception:
            await self._remove_session_dir_best_effort(session_dir, session_id)
            raise
        return await managed.done

    async def _handle_init(self, managed: ManagedSession) -> None:
        request = managed.request
        self._start_execution_deadline(managed)
        managed.timer.mark("init", "started")
        try:
            runtime = create_runtime(
                request.runtime, managed.session_id, managed.session_dir, self.run_id, self.gateway_url
            )
            managed.runtime = runtime
            await self._await_with_budget(runtime.start(), managed)
            await self._run_runtime_prepare(runtime, request.runtime.prepare, managed)
        except GatewayExecutionTimeout as exc:
            managed.final_result = self._timeout_result(managed, str(exc))
        except Exception as exc:
            if managed.cancel_event.is_set():
                logger.info("Initialization cancelled for session %s", session_label(managed.session_id))
            else:
                logger.exception("Initialization failed for session %s", session_label(managed.session_id))
                managed.final_result = self._error_result(managed, f"runtime initialization failed: {exc}")
        finally:
            managed.timer.mark("init", "finished")

    async def _run_runtime_prepare(
        self,
        runtime: BaseRuntime,
        steps: list[PrepareAction],
        managed: ManagedSession,
        *,
        log_prefix: str = "prepare",
    ) -> None:
        """Execute an ordered prepare action list."""
        base_env = self._runtime_env(managed, runtime_override=runtime)
        for i, action in enumerate(steps):
            if managed.cancel_event.is_set():
                return
            if action.type == "upload_file":
                await runtime.upload_file(action.source, action.target)
            elif action.type == "upload_dir":
                await runtime.upload_dir(action.source, action.target)
            elif action.type == "exec":
                merged_env = {**base_env, **(action.env or {})}
                effective_cwd = action.cwd or RUNTIME_SESSION_DIR
                result = await runtime.exec(
                    action.command,
                    cwd=effective_cwd,
                    env=merged_env,
                    timeout_sec=self._remaining_budget(managed),
                )
                self._write_exec_log(
                    managed.session_dir / "logs", f"{log_prefix}.{i:02d}", result.stdout, result.stderr
                )
                if result.return_code == -1:
                    raise RuntimeError(f"{log_prefix} action {i} timed out")
                if result.return_code != 0:
                    raise RuntimeError(
                        f"{log_prefix} action {i} failed with exit code {result.return_code}"
                    )

    async def _handle_run(self, managed: ManagedSession) -> None:
        request = managed.request
        managed.timer.mark("run", "started")

        try:
            runtime = managed.runtime

            self._start_eval_prewarm(managed)
            harness = create_harness(request.agent)

            # Setup
            await self._await_with_budget(harness.setup(runtime), managed)

            # Run
            steps = harness.run_steps(request.instruction)
            env = self._runtime_env(managed, include_agent_env=True)
            agent_result = await self._run_exec_inputs(runtime, steps, env, managed)
            # Raises once the budget is spent, so an agent that ran out of time reports the session timeout.
            self._remaining_budget(managed)
            managed.agent_result = agent_result

        except GatewayExecutionTimeout as exc:
            # Don't set final_result: let _handle_postrun build a partial
            # trajectory from the completions captured so far.
            managed.agent_result = AgentRunResult(
                status="timeout", return_code=-1, error=str(exc),
            )
        except Exception as exc:
            if managed.cancel_event.is_set():
                logger.info("Agent execution cancelled for session %s", session_label(managed.session_id))
            else:
                logger.exception("Agent execution failed for session %s", session_label(managed.session_id))
                managed.final_result = self._error_result(managed, f"agent execution failed: {exc}")
        finally:
            managed.timer.mark("run", "finished")

    async def _run_exec_inputs(
        self,
        runtime: BaseRuntime,
        steps: list[ExecInput],
        env: dict[str, str],
        managed: ManagedSession,
    ) -> AgentRunResult:
        """Execute a list of ExecInput steps and return an AgentRunResult."""
        log_dir = managed.session_dir / "logs" / "agent"

        for i, step in enumerate(steps):
            if managed.cancel_event.is_set():
                return AgentRunResult(
                    status="failed", return_code=-1, error="cancelled"
                )
            merged_env = {**env, **(step.env or {})}
            result = await runtime.exec(
                step.command,
                cwd=step.cwd,
                env=merged_env,
                timeout_sec=self._remaining_budget(managed),
            )
            self._write_exec_log(
                log_dir, f"step.{i:02d}", result.stdout, result.stderr
            )
            if result.return_code == -1:
                return AgentRunResult(
                    status="timeout",
                    return_code=-1,
                    error=f"step {i} timed out",
                )
            if result.return_code != 0:
                return AgentRunResult(
                    status="failed",
                    return_code=result.return_code,
                    error=f"step {i} exited with code {result.return_code}",
                )

        return AgentRunResult(
            status="completed",
            return_code=0,
        )

    def _start_eval_prewarm(self, managed: ManagedSession) -> None:
        """Spawn a background task to prewarm a fresh evaluator runtime."""
        if not managed.request.evaluator.refresh_runtime:
            return
        managed.eval_prewarm_task = asyncio.create_task(
            self._prepare_eval_runtime(managed)
        )

    async def _prepare_eval_runtime(
        self, managed: ManagedSession
    ) -> BaseRuntime | None:
        """Create and prepare a fresh runtime for the evaluator. Returns None on failure.

        It is a copy of the agent's runtime unless the evaluator names its own, as a separate verifier does.
        """
        runtime_spec = managed.request.evaluator.runtime or managed.request.runtime
        eval_session_dir = managed.session_dir / "eval_runtime"
        # ARTIFACTS_DIR, LOGS_DIR and AGENT_LOG_DIR of the prepare steps that run there.
        for folder in ("artifacts", "logs/agent"):
            (eval_session_dir / folder).mkdir(parents=True, exist_ok=True)

        eval_runtime = create_runtime(
            runtime_spec, f"{managed.session_id}-eval", eval_session_dir, self.run_id, self.gateway_url
        )
        try:
            await self._await_with_budget(eval_runtime.start(), managed)
            await self._run_runtime_prepare(eval_runtime, runtime_spec.prepare, managed, log_prefix="eval_prepare")
            return eval_runtime
        except asyncio.CancelledError:
            with suppress(Exception):
                await eval_runtime.stop()
            raise
        except Exception as exc:
            logger.warning("Eval runtime prewarm failed for session %s: %s", session_label(managed.session_id), exc)
            with suppress(Exception):
                await eval_runtime.stop()
            return None

    async def _acquire_prepared_eval_runtime(
        self, managed: ManagedSession
    ) -> BaseRuntime | None:
        """Await the prewarm task and return its runtime, if any."""
        task = managed.eval_prewarm_task
        if task is None:
            return None
        try:
            return await asyncio.wait_for(
                asyncio.shield(task), timeout=self._remaining_budget(managed)
            )
        except asyncio.TimeoutError as exc:
            raise GatewayExecutionTimeout(
                "timed out waiting for a fresh evaluator runtime"
            ) from exc

    async def _drain_eval_prewarm_task(
        self, managed: ManagedSession
    ) -> BaseRuntime | None:
        """Resolve the prewarm task during teardown. Cancel if still running."""
        task = managed.eval_prewarm_task
        if task is None:
            return None
        if not task.done():
            task.cancel()
        try:
            return await task
        except (asyncio.CancelledError, Exception):
            return None

    async def _handle_postrun(self, managed: ManagedSession) -> None:
        result: SessionResult | None = managed.final_result
        managed.timer.mark("postrun", "started")
        try:
            if result is None:
                if managed.cancel_event.is_set():
                    result = self._error_result(managed, "session cancelled")
                else:
                    self._grant_postrun_budget(managed)
                    result = await self._build_unless_cancelled(managed)
        except GatewayExecutionTimeout as exc:
            result = self._timeout_result(managed, str(exc))
        except Exception as exc:
            logger.exception("Post-run handling failed for session %s", session_label(managed.session_id))
            result = self._error_result(managed, f"post-run failed: {exc}")
        finally:
            managed.timer.mark("postrun", "finished")
            managed.timer.mark("teardown", "started")
            stop_tasks = []
            eval_runtime = await self._drain_eval_prewarm_task(managed)
            if eval_runtime is not None:
                stop_tasks.append(self._stop_runtime_best_effort(eval_runtime, managed.session_id, "eval runtime"))
            if managed.runtime is not None:
                stop_tasks.append(self._stop_runtime_best_effort(managed.runtime, managed.session_id, "runtime"))
            if stop_tasks:
                await asyncio.gather(*stop_tasks, return_exceptions=True)
            managed.timer.mark("teardown", "finished")

        try:
            managed.done.set_result(
                result.model_copy(
                    update={
                        "timing": managed.timer.to_session_timing(),
                        "node_id": self.gateway_url,
                        "error": result.error or result.trajectory.error,
                    }
                )
            )
        finally:
            if not self._keep_sessions:
                await self._remove_session_dir_best_effort(managed.session_dir, managed.session_id)

    async def _build_unless_cancelled(self, managed: ManagedSession) -> SessionResult:
        """Build and grade the session, or drop both once the gateway closes, since nobody awaits the result then.

        Cancelling the session's runtime does not stop an eval that runs in a fresh one (refresh_runtime).
        """
        build = asyncio.ensure_future(self._build_session_result(managed))
        cancelled = asyncio.ensure_future(managed.cancel_event.wait())
        try:
            await asyncio.wait({build, cancelled}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            cancelled.cancel()
            if not build.done():
                build.cancel()
                await asyncio.gather(build, return_exceptions=True)
        if build.cancelled():
            return self._error_result(managed, "session cancelled")
        return build.result()

    async def _build_session_result(self, managed: ManagedSession) -> SessionResult:
        request = managed.request
        agent_result = managed.agent_result
        if agent_result is None:
            return self._error_result(managed, "session did not produce an agent result")

        timed_out = agent_result.status == "timeout"
        if timed_out and self.drop_timeouts:
            return self._timeout_result(managed, agent_result.error or "session execution timeout")

        try:
            trajectory = await self._await_with_budget(
                asyncio.to_thread(self._build_trajectory, managed),
                managed,
            )
        except GatewayExecutionTimeout:
            raise
        except Exception as exc:
            if not timed_out:
                raise
            # A session killed mid-turn can leave completions the builder rejects; the sample is
            # lost either way, but the session must still report as a timeout, not a build error.
            logger.warning("Trajectory build failed for timed-out session %s: %s", session_label(managed.session_id), exc)
            return self._timeout_result(managed, f"{agent_result.error}; trajectory build failed: {exc}")

        error = trajectory.error
        if timed_out:
            # Like Harbor, a session that ran out of time is still graded on its final workspace.
            trajectory = trajectory.model_copy(
                update={"status": "TIMEOUT", "error": agent_result.error or error}
            )
        elif agent_result.status == "failed":
            trajectory = trajectory.model_copy(
                update={"status": "ERROR", "error": agent_result.error or error}
            )

        try:
            trajectory = await self._run_eval(trajectory, agent_result=agent_result, managed=managed)
        except GatewayExecutionTimeout as exc:
            # Preserve the built trajectory; like a Harbor verifier timeout, it scores 0.
            logger.warning("Eval timed out for session %s: %s", session_label(managed.session_id), exc)
            if not self.drop_timeouts:
                trajectory = self._apply_timeout_reward(trajectory, 0.0, f"eval timed out: {exc}")
            elif trajectory.status not in ("TIMEOUT", "ERROR"):
                trajectory = trajectory.model_copy(
                    update={"status": "TIMEOUT", "error": f"eval timed out: {exc}"}
                )
        except Exception as exc:
            logger.exception("Eval failed for session %s", session_label(managed.session_id))
            trajectory = trajectory.model_copy(
                update={"status": "ERROR", "error": f"evaluator failed: {exc}"}
            )

        error = trajectory.error or error
        return SessionResult(
            session_id=managed.session_id,
            task_id=request.task_id,
            status=trajectory.status,
            trajectory=trajectory,
            harness=request.agent.harness,
            error=error,
            metadata=dict(request.metadata),
        )

    def _build_trajectory(self, managed: ManagedSession) -> Trajectory:
        completion_session = self.storage.load_completion_session(managed.session_id)
        spec = managed.request.builder
        builder = BUILDERS.resolve(spec.strategy)(**spec.config)
        result = builder.build(completion_session)  # a user's builder may define `build` without `async`
        return Trajectory.model_validate(asyncio.run(result) if asyncio.iscoroutine(result) else result)

    async def _run_eval(
        self,
        trajectory: Trajectory,
        *,
        agent_result: AgentRunResult,
        managed: ManagedSession,
    ) -> Trajectory:
        request = managed.request
        evaluator_spec = request.evaluator
        live_runtime = managed.runtime

        fresh_eval_runtime: BaseRuntime | None = None
        if evaluator_spec.refresh_runtime:
            fresh_eval_runtime = await self._acquire_prepared_eval_runtime(managed)
            if fresh_eval_runtime is None:
                return trajectory.model_copy(
                    update={
                        "status": "ERROR",
                        "error": "refresh_runtime=true requires a fresh runtime: eval runtime prewarm did not produce a usable runtime",
                    }
                )

        evaluator = EVALUATORS.resolve(evaluator_spec.strategy)(**evaluator_spec.config)
        # Both folders are inside the session folder, which the agent's sandbox mounts: it may have removed them,
        # or left a file or a link under the name.
        for folder in (managed.artifacts_dir, *([fresh_eval_runtime.artifacts_dir] if fresh_eval_runtime else [])):
            if folder.is_symlink() or not folder.is_dir():
                folder.unlink(missing_ok=True)
            folder.mkdir(parents=True, exist_ok=True)
        context = EvalContext(
            task=request,
            session_id=managed.session_id,
            session_dir=managed.session_dir,
            artifacts_dir=managed.artifacts_dir,
            agent_result=agent_result,
            runtime=live_runtime,
            fresh_runtime=fresh_eval_runtime,
            timeout_seconds=self._remaining_budget(managed),
        )
        eval_result = await self._await_with_budget(evaluator.evaluate(trajectory, context), managed)

        return self._merge_eval_result(trajectory, eval_result, evaluator_spec)

    @staticmethod
    def _merge_eval_result(
        trajectory: Trajectory,
        eval_result: EvalResult,
        evaluator_spec: EvaluatorSpec,
    ) -> Trajectory:
        """Apply rewards from EvalResult to trajectory traces."""
        traces = list(trajectory.traces)

        if eval_result.trace_rewards is not None:
            if len(eval_result.trace_rewards) != len(traces):
                return trajectory.model_copy(
                    update={
                        "status": "ERROR",
                        "error": (
                            f"evaluator returned {len(eval_result.trace_rewards)} "
                            f"trace_rewards but trajectory has {len(traces)} traces"
                        ),
                    }
                )
            traces = [
                trace.model_copy(update={"reward": reward})
                for trace, reward in zip(traces, eval_result.trace_rewards)
            ]
        elif eval_result.outcome_reward is not None and traces:
            traces = [
                trace.model_copy(update={"reward": eval_result.outcome_reward})
                for trace in traces
            ]

        eval_metadata = {
            "strategy": evaluator_spec.strategy,
            "outcome_reward": eval_result.outcome_reward,
            "trace_rewards": eval_result.trace_rewards,
            **eval_result.metadata,
        }
        metadata = {**trajectory.metadata, "evaluation": eval_metadata}
        return trajectory.model_copy(update={"traces": traces, "metadata": metadata})

    def _runtime_env(
        self,
        managed: ManagedSession,
        *,
        include_agent_env: bool = False,
        runtime_override: BaseRuntime | None = None,
    ) -> dict[str, str]:
        runtime = runtime_override or managed.runtime
        runtime_env = dict(runtime.spec.env)
        agent_env = dict(managed.request.agent.env) if include_agent_env else {}
        return {
            "ANTHROPIC_BASE_URL": self.gateway_url,
            "ANTHROPIC_API_KEY": managed.session_id,
            "OPENAI_BASE_URL": f"{self.gateway_url}/v1",
            "OPENAI_API_KEY": managed.session_id,
            "GOOGLE_API_URL": self.gateway_url,
            "GOOGLE_API_KEY": managed.session_id,
            "SESSION_ID": managed.session_id,
            "TASK_ID": managed.request.task_id,
            "SESSION_DIR": RUNTIME_SESSION_DIR,
            "ARTIFACTS_DIR": RUNTIME_ARTIFACTS_DIR,
            "LOGS_DIR": RUNTIME_LOGS_DIR,
            "AGENT_LOG_DIR": RUNTIME_AGENT_LOG_DIR,
            **{key: str(value) for key, value in runtime_env.items()},
            **{key: str(value) for key, value in agent_env.items()},
        }

    @staticmethod
    def _write_exec_log(
        log_dir: Path, prefix: str, stdout: str | None, stderr: str | None
    ) -> None:
        log_dir.mkdir(parents=True, exist_ok=True)  # the agent's sandbox mounts it and may have removed it
        if stdout:
            (log_dir / f"{prefix}.stdout.log").write_text(stdout)
        if stderr:
            (log_dir / f"{prefix}.stderr.log").write_text(stderr)

    def _error_result(self, managed: ManagedSession, error: str) -> SessionResult:
        return self._failed_result(managed, "ERROR", error)

    def _timeout_result(self, managed: ManagedSession, error: str) -> SessionResult:
        return self._failed_result(managed, "TIMEOUT", error)

    def _failed_result(self, managed: ManagedSession, status: str, error: str) -> SessionResult:
        request = managed.request
        return SessionResult(
            session_id=managed.session_id,
            task_id=request.task_id,
            status=status,
            trajectory=Trajectory(
                status=status,
                metadata={
                    "builder": request.builder.strategy,
                    "record_count": 0,
                    "task_metadata": dict(request.metadata),
                },
                traces=[],
                error=error,
            ),
            harness=request.agent.harness,
            error=error,
            metadata=dict(request.metadata),
        )

    @staticmethod
    def _apply_timeout_reward(trajectory: Trajectory, reward: float, error: str | None) -> Trajectory:
        traces = [trace.model_copy(update={"reward": reward}) for trace in trajectory.traces]
        evaluation = {"strategy": "timeout_reward", "outcome_reward": reward, "trace_rewards": None}
        return trajectory.model_copy(
            update={
                "status": "TIMEOUT",
                "error": error,
                "traces": traces,
                "metadata": {**trajectory.metadata, "evaluation": evaluation},
            }
        )

    def _remaining_budget(self, managed: ManagedSession) -> float:
        remaining = managed.execution_deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise GatewayExecutionTimeout("session execution timeout")
        return remaining

    async def _await_with_budget(
        self,
        awaitable,
        managed: ManagedSession,
    ):
        try:
            return await asyncio.wait_for(
                awaitable,
                timeout=self._remaining_budget(managed),
            )
        except asyncio.TimeoutError as exc:
            raise GatewayExecutionTimeout("session execution timeout") from exc

    def _grant_postrun_budget(self, managed: ManagedSession) -> None:
        """Give build + eval at least postrun_grace_seconds, however the agent phase spent its budget.

        The agent phase and the postrun shared one deadline, so a timed-out session reached
        _build_session_result with nothing left and _remaining_budget raised before the trajectory
        was built: no traces, no evaluation, sample dropped, though its completions were on disk.
        """
        floor = asyncio.get_running_loop().time() + self.postrun_grace_seconds
        managed.execution_deadline = max(managed.execution_deadline, floor)

    @staticmethod
    def _start_execution_deadline(managed: ManagedSession) -> None:
        managed.execution_deadline = (
            asyncio.get_running_loop().time()
            + managed.request.timeout_seconds
        )

    async def _stop_runtime_best_effort(
        self,
        runtime: BaseRuntime,
        session_id: str,
        label: str,
    ) -> None:
        try:
            await runtime.stop()
        except Exception:
            logger.warning(
                "Failed to stop %s for session %s",
                label,
                session_label(session_id),
                exc_info=True,
            )

    async def _remove_session_dir_best_effort(
        self,
        session_dir: Path,
        session_id: str,
    ) -> None:
        try:
            await asyncio.to_thread(shutil.rmtree, session_dir)
        except FileNotFoundError:
            return
        except Exception:
            logger.warning(
                "Failed to remove session directory for session %s",
                session_label(session_id),
                exc_info=True,
            )
