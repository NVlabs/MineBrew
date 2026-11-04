"""Gateway-node execution lifecycle for rollout sessions."""

from __future__ import annotations

import asyncio
import logging
import shutil
from contextlib import suppress
from pathlib import Path
from tempfile import mkdtemp

from polar.agent.base import BaseHarness
from polar.agent.factory import create_harness
from polar.agent.models import AgentRunResult
from polar.gateway.dispatcher import ManagedSession, SessionDispatcher
from polar.gateway.storage import SessionStore
from polar.rollout.models import SessionResult, TaskRequest
from polar.rollout.timer import StageTimer
from polar.runtime.base import BaseRuntime
from polar.runtime.factory import create_runtime
from polar.runtime.models import ExecInput, PrepareAction
from polar.trajectory.models import EvalResult, EvaluatorSpec, StrategySpec, Trajectory
from polar.trajectory.registry import StrategyRegistry

logger = logging.getLogger(__name__)


class GatewayExecutionTimeout(TimeoutError):
    """Raised when a session exhausts its shared gateway execution budget."""


class GatewayNodeManager:
    """Run the INIT/READY/RUN/POST_RUN lifecycle on one gateway node."""

    def __init__(
        self,
        *,
        max_init_workers: int,
        max_run_workers: int,
        max_postrun_workers: int,
        storage: SessionStore,
        builders: StrategyRegistry,
        evaluators: StrategyRegistry,
        session_base_dir: Path,
        postrun_grace_seconds: float,
        drop_timeouts: bool,
        run_id: str,
    ) -> None:
        self.gateway_url = ""
        self.postrun_grace_seconds = postrun_grace_seconds
        self.drop_timeouts = drop_timeouts
        self.run_id = run_id
        self.storage = storage
        self.builders = builders
        self.evaluators = evaluators
        self._session_base_dir = session_base_dir
        self._dispatcher = SessionDispatcher(
            max_init_workers=max_init_workers,
            max_run_workers=max_run_workers,
            max_postrun_workers=max_postrun_workers,
        )
        self._dispatcher.on_init = self._handle_init
        self._dispatcher.on_run = self._handle_run
        self._dispatcher.on_postrun = self._handle_postrun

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
        session_dir = Path(mkdtemp(prefix=f"session-{session_id[:8]}-", dir=self._session_base_dir))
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

    # ------------------------------------------------------------------
    # INIT stage
    # ------------------------------------------------------------------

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
            if managed.cancel_requested:
                logger.info("Initialization cancelled for session %s", managed.session_id)
            else:
                logger.exception("Initialization failed for session %s", managed.session_id)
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
            if managed.cancel_requested:
                return
            if action.type == "upload_file":
                await runtime.upload_file(action.source, action.target)
            elif action.type == "upload_dir":
                await runtime.upload_dir(action.source, action.target)
            elif action.type == "exec":
                merged_env = {**base_env, **(action.env or {})}
                effective_cwd = action.cwd or runtime.runtime_session_dir
                result = await runtime.exec(
                    action.command,
                    cwd=effective_cwd,
                    env=merged_env,
                    timeout_sec=self._remaining_budget(managed),
                )
                log_dir = managed.session_dir / "logs"
                log_dir.mkdir(parents=True, exist_ok=True)
                self._write_exec_log(
                    log_dir, f"{log_prefix}.{i:02d}", result.stdout, result.stderr
                )
                if result.return_code == -1:
                    raise RuntimeError(f"{log_prefix} action {i} timed out")
                if result.return_code != 0:
                    raise RuntimeError(
                        f"{log_prefix} action {i} failed with exit code {result.return_code}"
                    )

    # ------------------------------------------------------------------
    # RUN stage
    # ------------------------------------------------------------------

    async def _handle_run(self, managed: ManagedSession) -> None:
        request = managed.request
        if managed.final_result is not None or managed.cancel_requested:
            return
        managed.timer.mark("run", "started")

        harness: BaseHarness | None = None
        try:
            runtime = managed.runtime
            if runtime is None:
                raise RuntimeError("runtime is required for execution")

            self._start_eval_prewarm(managed)
            harness = create_harness(request.agent)

            # Setup
            await self._await_with_budget(harness.setup(runtime), managed)

            # Run
            steps = harness.run_steps(request.instruction)
            env = self._runtime_env(managed, include_agent_env=True)
            agent_result = await self._run_exec_inputs(runtime, steps, env, managed)

            # Postprocess always runs so harnesses can collect artifacts from
            # failed or timed-out agent runs before post-run evaluation.
            await self._await_with_budget(harness.postprocess(runtime, agent_result), managed)
            managed.agent_result = agent_result

        except GatewayExecutionTimeout as exc:
            # Don't set final_result — let _handle_postrun build a partial
            # trajectory from the completions captured so far.
            managed.agent_result = AgentRunResult(
                status="timeout", return_code=-1, error=str(exc),
            )
        except Exception as exc:
            if managed.cancel_requested:
                logger.info("Agent execution cancelled for session %s", managed.session_id)
            else:
                logger.exception("Agent execution failed for session %s", managed.session_id)
                managed.final_result = self._error_result(managed, f"agent execution failed: {exc}")
        finally:
            if harness is not None:
                managed.postrun_steps = harness.postrun_steps()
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
        log_dir.mkdir(parents=True, exist_ok=True)

        for i, step in enumerate(steps):
            if managed.cancel_requested:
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
                    metadata=self._step_metadata(log_dir, i, managed),
                )
            if result.return_code != 0:
                return AgentRunResult(
                    status="failed",
                    return_code=result.return_code,
                    error=f"step {i} exited with code {result.return_code}",
                    metadata=self._step_metadata(log_dir, i, managed),
                )

        return AgentRunResult(
            status="completed",
            return_code=0,
            metadata=self._step_metadata(log_dir, len(steps) - 1, managed),
        )

    # ------------------------------------------------------------------
    # Evaluator runtime prewarm
    # ------------------------------------------------------------------

    def _start_eval_prewarm(self, managed: ManagedSession) -> None:
        """Spawn a background task to prewarm a fresh evaluator runtime."""
        if not managed.request.evaluator.refresh_runtime:
            return
        if managed.eval_prewarm_task is not None:
            return
        managed.eval_prewarm_task = asyncio.create_task(
            self._prepare_eval_runtime(managed)
        )

    async def _prepare_eval_runtime(
        self, managed: ManagedSession
    ) -> BaseRuntime | None:
        """Create and prepare a fresh runtime for the evaluator. Returns None on failure."""
        runtime_spec = managed.request.runtime
        eval_session_dir = managed.session_dir / "eval_runtime"
        eval_artifacts_dir = eval_session_dir / "artifacts"
        eval_artifacts_dir.mkdir(parents=True, exist_ok=True)

        eval_runtime = create_runtime(
            runtime_spec, f"{managed.session_id}-eval", eval_session_dir, self.run_id, self.gateway_url
        )
        try:
            await self._await_with_budget(eval_runtime.start(), managed)
            eval_actions = (
                runtime_spec.eval_prepare
                if runtime_spec.eval_prepare is not None
                else runtime_spec.prepare
            )
            await self._run_runtime_prepare(eval_runtime, eval_actions, managed, log_prefix="eval_prepare")
            return eval_runtime
        except asyncio.CancelledError:
            with suppress(Exception):
                await eval_runtime.stop()
            raise
        except Exception as exc:
            logger.warning("Eval runtime prewarm failed for session %s: %s", managed.session_id, exc)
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

    # ------------------------------------------------------------------
    # POSTRUN stage
    # ------------------------------------------------------------------

    async def _handle_postrun(self, managed: ManagedSession) -> None:
        result: SessionResult | None = managed.final_result
        managed.timer.mark("postrun", "started")
        try:
            if result is None:
                if managed.cancel_requested:
                    result = self._error_result(managed, "session cancelled")
                else:
                    self._grant_postrun_budget(managed)
                    result = await self._build_unless_cancelled(managed)
        except GatewayExecutionTimeout as exc:
            result = self._timeout_result(managed, str(exc))
        except Exception as exc:
            logger.exception("Post-run handling failed for session %s", managed.session_id)
            result = self._error_result(managed, f"post-run failed: {exc}")
        finally:
            managed.timer.mark("postrun", "finished")
            managed.timer.mark("teardown", "started")
            await self._run_postrun_steps(managed)
            stop_tasks = []
            eval_runtime = await self._drain_eval_prewarm_task(managed)
            if eval_runtime is not None:
                stop_tasks.append(self._stop_runtime_best_effort(eval_runtime, managed.session_id, "eval runtime"))
            if managed.runtime is not None:
                stop_tasks.append(self._stop_runtime_best_effort(managed.runtime, managed.session_id, "runtime"))
            if stop_tasks:
                await asyncio.gather(*stop_tasks, return_exceptions=True)
            managed.timer.mark("teardown", "finished")
            managed.timer.mark("return", "finished")

        if result is None:
            result = self._error_result(managed, "post-run finished without producing a session result")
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

        managed.timer.mark("build", "started")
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
            logger.warning("Trajectory build failed for timed-out session %s: %s", managed.session_id, exc)
            return self._timeout_result(managed, f"{agent_result.error}; trajectory build failed: {exc}")
        finally:
            managed.timer.mark("build", "finished")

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

        managed.timer.mark("eval", "started")
        try:
            trajectory = await self._run_eval(trajectory, agent_result=agent_result, managed=managed)
        except GatewayExecutionTimeout as exc:
            # Preserve the built trajectory; like a Harbor verifier timeout, it scores 0.
            logger.warning("Eval timed out for session %s: %s", managed.session_id, exc)
            if not self.drop_timeouts:
                trajectory = self._apply_timeout_reward(trajectory, 0.0, f"eval timed out: {exc}")
            elif trajectory.status not in ("TIMEOUT", "ERROR"):
                trajectory = trajectory.model_copy(
                    update={"status": "TIMEOUT", "error": f"eval timed out: {exc}"}
                )
        except Exception as exc:
            logger.exception("Eval failed for session %s", managed.session_id)
            trajectory = trajectory.model_copy(
                update={"status": "ERROR", "error": f"evaluator failed: {exc}"}
            )
        finally:
            managed.timer.mark("eval", "finished")

        error = trajectory.error or error
        return SessionResult(
            session_id=managed.session_id,
            task_id=request.task_id,
            status=trajectory.status,
            trajectory=trajectory,
            timing=managed.timer.to_session_timing(),
            node_id=self.gateway_url,
            error=error,
            metadata=dict(request.metadata),
        )

    def _build_trajectory(self, managed: ManagedSession) -> Trajectory:
        completion_session = self.storage.load_completion_session(managed.session_id)
        builder = self.builders.create(managed.request.builder)
        result = builder.build(completion_session)
        if asyncio.iscoroutine(result):
            trajectory = asyncio.run(result)
        else:
            trajectory = result
        return Trajectory.model_validate(trajectory)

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
        if live_runtime is None:
            raise RuntimeError("runtime is required for evaluation")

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

        # Convert EvaluatorSpec to StrategySpec for registry
        strategy_spec = StrategySpec(
            strategy=evaluator_spec.strategy,
            config=evaluator_spec.config,
        )

        evaluator = self.evaluators.create(strategy_spec)
        eval_result = await self._await_with_budget(
            evaluator.evaluate(
                trajectory,
                session_id=managed.session_id,
                task_id=request.task_id,
                session_dir=managed.session_dir,
                artifacts_dir=managed.artifacts_dir,
                agent_result=agent_result,
                env=dict(evaluator_spec.env),
                timeout_seconds=self._remaining_budget(managed),
                runtime=live_runtime,
                fresh_eval_runtime=fresh_eval_runtime,
                runtime_spec=request.runtime,
                refresh_runtime=evaluator_spec.refresh_runtime,
            ),
            managed,
        )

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
            # Broadcast trajectory-level reward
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

    # ------------------------------------------------------------------
    # Environment and helpers
    # ------------------------------------------------------------------

    def _runtime_env(
        self,
        managed: ManagedSession,
        *,
        include_agent_env: bool = False,
        runtime_override: BaseRuntime | None = None,
    ) -> dict[str, str]:
        runtime = runtime_override or managed.runtime
        if runtime is None:
            session_dir = str(managed.session_dir)
            artifacts_dir = str(managed.artifacts_dir)
            logs_dir = str(managed.session_dir / "logs")
            agent_log_dir = str(managed.session_dir / "logs" / "agent")
            runtime_env: dict[str, str] = {}
        else:
            session_dir = runtime.runtime_session_dir
            artifacts_dir = runtime.runtime_artifacts_dir
            logs_dir = runtime.runtime_logs_dir
            agent_log_dir = runtime.runtime_agent_log_dir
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
            "SESSION_DIR": session_dir,
            "ARTIFACTS_DIR": artifacts_dir,
            "LOGS_DIR": logs_dir,
            "AGENT_LOG_DIR": agent_log_dir,
            **{key: str(value) for key, value in runtime_env.items()},
            **{key: str(value) for key, value in agent_env.items()},
        }

    @staticmethod
    def _write_exec_log(
        log_dir: Path, prefix: str, stdout: str | None, stderr: str | None
    ) -> None:
        if stdout:
            (log_dir / f"{prefix}.stdout.log").write_text(stdout)
        if stderr:
            (log_dir / f"{prefix}.stderr.log").write_text(stderr)

    @staticmethod
    def _step_metadata(log_dir: Path, step_index: int, managed: ManagedSession) -> dict:
        return {
            "log_dir": str(log_dir),
            "last_step": step_index,
            "cwd": str(managed.session_dir),
        }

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
            timing=managed.timer.to_session_timing(),
            node_id=self.gateway_url,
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
        deadline = managed.execution_deadline
        if deadline is None:
            raise RuntimeError("session execution deadline was not initialized")
        remaining = deadline - asyncio.get_running_loop().time()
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
        if managed.execution_deadline is None or managed.execution_deadline < floor:
            managed.execution_deadline = floor

    @staticmethod
    def _start_execution_deadline(managed: ManagedSession) -> None:
        if managed.execution_deadline is not None:
            return
        managed.execution_deadline = (
            asyncio.get_running_loop().time()
            + managed.request.timeout_seconds
        )

    async def _run_postrun_steps(self, managed: ManagedSession) -> None:
        if not managed.postrun_steps or managed.runtime is None:
            return
        log_dir = managed.session_dir / "logs" / "teardown"
        log_dir.mkdir(parents=True, exist_ok=True)
        env = self._runtime_env(managed, include_agent_env=True)
        for i, step in enumerate(managed.postrun_steps):
            try:
                merged_env = {**env, **(step.env or {})}
                result = await managed.runtime.exec(
                    step.command,
                    cwd=step.cwd,
                    env=merged_env,
                    timeout_sec=self._remaining_budget(managed),
                )
                self._write_exec_log(
                    log_dir,
                    f"step.{i:02d}",
                    result.stdout,
                    result.stderr,
                )
            except Exception:
                logger.debug("Teardown step failed for session %s", managed.session_id, exc_info=True)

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
                session_id,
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
                session_id,
                exc_info=True,
            )
