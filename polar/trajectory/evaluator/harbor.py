"""``harbor`` evaluator — score a rollout with a Harbor task's programmatic verifier.

Harbor tasks (any ``*-Harbor`` dataset on the hub — TMax-15K, Terminal-Bench,
TB-Lite, …) ship their verifier *alongside* but deliberately *outside* the task
image: a ``tests/`` directory holding ``test.sh`` (plus whatever it drives, e.g.
``pytest test_final_state.py``). Harbor grades every task the same way — inject
that directory into the container the agent just used, execute ``/tests/test.sh``
(which writes ``/logs/verifier/reward.json`` or ``reward.txt``), then read it back.

This evaluator reproduces that contract against Polar's live runtime, so the
score matches what Harbor computes. Unlike the SWE-bench / ``test_on_output``
evaluators it does **not** extract or replay a git diff: a Harbor verifier
inspects the *final state* of the container, so grading must run in the same
runtime the agent operated in. Submit with ``refresh_runtime: false`` (the
default) so the agent's runtime is handed to ``evaluate`` as ``runtime``.

Scoring follows Harbor's verifier: ``reward.json`` wins over ``reward.txt``, values are
not clamped, and a verifier that times out or leaves no finite reward scores 0. A
multi-key ``reward.json`` (Harbor keeps the dict) trains on the mean of its values.

``harbor_square`` takes the same config and trains on the squared reward, which
favors fully passing a task over partially passing its tests.

Config schema (:class:`~polar.trajectory.models.EvaluatorSpec.config`)
----------------------------------------------------------------------
- ``tests_dir`` *(str, required)* — host path to this task's ``tests/`` directory
  (``<dataset>/<task>/tests``); uploaded into ``tests_target`` in the runtime.
- ``verifier_timeout`` *(float, default 120)* — seconds for ``test_command``,
  clamped to the session-wide budget. Matches Harbor's ``[verifier].timeout_sec``.
- ``tests_target`` *(str, default ``/tests``)* — where the verifier is injected.
- ``verifier_dir`` *(str, default ``/logs/verifier``)* — where ``test.sh`` writes.
- ``test_command`` *(str, default ``/tests/test.sh``)* — verifier entrypoint, run via its shebang.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from polar.runtime.base import BaseRuntime
from polar.trajectory.evaluator.base import BaseTrajectoryEvaluator
from polar.trajectory.models import EvalResult, Trajectory


class HarborEvaluator(BaseTrajectoryEvaluator):
    """Grade a rollout by running a Harbor ``tests/test.sh`` in the live runtime."""

    MODE = "harbor"

    def __init__(
        self,
        *,
        tests_dir: str,
        verifier_timeout: float = 120.0,
        tests_target: str = "/tests",
        verifier_dir: str = "/logs/verifier",
        test_command: str = "/tests/test.sh",
    ) -> None:
        self.tests_dir = str(tests_dir).strip()
        if not self.tests_dir:
            raise ValueError("harbor evaluator requires a non-empty 'tests_dir'")
        if not Path(self.tests_dir).is_dir():
            raise FileNotFoundError(f"harbor evaluator tests_dir does not exist: {self.tests_dir}")
        self.verifier_timeout = float(verifier_timeout)
        if self.verifier_timeout <= 0:
            raise ValueError("verifier_timeout must be greater than 0")
        self.tests_target = tests_target.rstrip("/") or "/tests"
        self.verifier_dir = verifier_dir.rstrip("/") or "/logs/verifier"
        self.test_command = test_command.strip()
        if not self.test_command:
            raise ValueError("harbor evaluator requires a non-empty 'test_command'")

    async def evaluate(self, trajectory: Trajectory, **runtime: Any) -> EvalResult:
        rt = runtime.get("runtime")
        if not isinstance(rt, BaseRuntime):
            raise RuntimeError(
                "harbor evaluator requires a live runtime; submit with "
                "refresh_runtime=false so the agent's runtime reaches the evaluator"
            )

        artifacts_dir = Path(runtime["artifacts_dir"])
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        env = runtime.get("env")
        eval_env = env if isinstance(env, dict) else {}
        cap = runtime.get("timeout_seconds")
        test_timeout = self.verifier_timeout if cap is None else min(self.verifier_timeout, float(cap))

        # 1. Inject the verifier into the container the agent just used. Like Harbor, as root: a task image with a
        #    non-root user can neither create these directories nor chmod what it does not own.
        await rt.exec(
            f"rm -rf {self.tests_target} {self.verifier_dir} && "
            f"mkdir -p {self.tests_target} {self.verifier_dir} && chmod 777 {self.verifier_dir}",
            env=eval_env,
            root=True,
        )
        await rt.upload_dir(self.tests_dir, self.tests_target)
        await rt.exec(f"chmod -R +x {self.tests_target}", env=eval_env, root=True)

        # 2. Run the verifier as the task's user (writes reward.json or reward.txt, the Harbor contract).
        result = await rt.exec(self.test_command, env=eval_env, timeout_sec=test_timeout)
        test_output = (result.stdout or "") + (result.stderr or "")
        test_output_path = artifacts_dir / "verifier.stdout.log"
        test_output_path.write_text(test_output)

        # 3. Read the reward back; a timed-out verifier scores 0 whatever it left behind.
        reward = 0.0 if result.return_code == -1 else await self._read_reward(rt, eval_env)

        metadata: dict[str, Any] = {
            "mode": self.MODE,
            "resolved": reward >= 1.0,
            "reward": reward,
            "verifier_exit_code": result.return_code,
            "verifier_timeout": result.return_code == -1,
            "test_output_path": str(test_output_path),
        }
        return EvalResult(outcome_reward=reward, metadata=metadata)

    async def _read_reward(self, rt: BaseRuntime, env: dict[str, str]) -> float:
        for name in ("reward.json", "reward.txt"):
            out = await rt.exec(f"cat {self.verifier_dir}/{name} 2>/dev/null", env=env)
            if out.return_code != 0:
                continue  # file absent; an empty or malformed one scores 0 below, as in Harbor
            try:
                if name == "reward.txt":
                    reward = float(out.stdout or "")
                else:
                    data = json.loads(out.stdout or "")
                    values = list(data.values()) if isinstance(data, dict) else [data]
                    if not values or not all(isinstance(v, (int, float)) for v in values):
                        return 0.0
                    reward = sum(values) / len(values)
            except ValueError:
                return 0.0
            return reward if math.isfinite(reward) else 0.0
        return 0.0


class HarborSquareEvaluator(HarborEvaluator):
    """Train on the squared Harbor reward so partial passes earn far less than a full pass."""

    MODE = "harbor_square"

    async def evaluate(self, trajectory: Trajectory, **runtime: Any) -> EvalResult:
        result = await super().evaluate(trajectory, **runtime)
        # outcome_reward stays the raw verifier score for monitoring; traces train on its square.
        result.trace_rewards = [result.outcome_reward**2] * len(trajectory.traces)
        return result
