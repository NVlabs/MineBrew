# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Run a Harbor task's verifier in the agent's sandbox or a fresh one.

The verifier reads the final workspace by default. For a separate verifier, run the
collect hooks in the agent's sandbox and transfer the declared artifacts and
``/logs/artifacts``. Strip device files, setuid bits and links outside each artifact.

``reward.json`` takes precedence over ``reward.txt``. Use its ``reward`` field or the
mean of its values. A timeout or missing finite score yields zero. For custom scoring
see ``examples/skill2env/rewards.py``.
"""

from __future__ import annotations

import asyncio
import json
import math
import shlex
import tarfile
import tempfile
from pathlib import Path
from typing import Any

from minebrew.runtime.base import BaseRuntime
from minebrew.trajectory.evaluator.base import BaseTrajectoryEvaluator, EvalContext
from minebrew.trajectory.models import EvalResult, Trajectory

AGENT_ARTIFACTS = "/logs/artifacts"  # what the agent's side publishes for a separate verifier, listed or not


class HarborEvaluator(BaseTrajectoryEvaluator):
    """Grade a rollout by running a Harbor ``tests/test.sh``, in the agent's runtime or a separate verifier's."""

    def __init__(
        self,
        *,
        tests_dir: str,
        verifier_timeout: float = 120.0,
        tests_target: str = "/tests",
        verifier_dir: str = "/logs/verifier",
        test_command: str = "/tests/test.sh",
        collect: list[dict] | None = None,
        artifacts: list[dict] | None = None,
        upload_tests: bool = True,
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
        self.collect = collect or []
        self.artifacts = artifacts or []
        self.upload_tests = upload_tests

    async def evaluate(self, trajectory: Trajectory, context: EvalContext) -> EvalResult:
        agent = context.runtime
        rt = context.fresh_runtime or agent  # a separate verifier grades in a runtime of its own
        eval_env, cap = context.env, context.timeout_seconds

        # A non-root task user needs the verifier directories created for it.
        fresh = f"{self.verifier_dir} {self.tests_target}" if self.upload_tests else self.verifier_dir
        await rt.exec(
            f"rm -rf {fresh} && mkdir -p {fresh} && chmod 777 {self.verifier_dir}", env=eval_env, root=True
        )
        if rt is not agent:
            await self._hand_over(agent, rt, eval_env, cap)
        if self.upload_tests:
            await rt.upload_dir(self.tests_dir, self.tests_target)
            await rt.exec(f"chmod -R +x {self.tests_target}", env=eval_env, root=True)

        result = await rt.exec(self.test_command, env=eval_env, timeout_sec=min(self.verifier_timeout, cap))
        test_output = (result.stdout or "") + (result.stderr or "")
        test_output_path = context.artifacts_dir / "verifier.stdout.log"
        test_output_path.write_text(test_output)

        reward = 0.0 if result.return_code == -1 else await self._read_reward(rt, eval_env)

        metadata: dict[str, Any] = {
            "resolved": reward >= 1.0,
            "reward": reward,
            "verifier_exit_code": result.return_code,
            "verifier_timeout": result.return_code == -1,
            "test_output_path": str(test_output_path),  # gone with the session folder, unless sessions are kept
            "output_tail": test_output[-2000:],
        }
        return EvalResult(outcome_reward=reward, metadata=metadata)

    async def _hand_over(self, agent: BaseRuntime, verifier: BaseRuntime, env: dict[str, str], cap: float) -> None:
        """Give a separate verifier what the agent left: run the collect hooks, then copy the artifacts over."""
        for hook in self.collect:  # like Harbor, best effort: a hook that fails leaves its artifact out
            await agent.exec(hook["command"], env=env, timeout_sec=min(float(hook.get("timeout_sec", 60.0)), cap))

        packed, unpacked = "/tmp/minebrew-artifact.tar", "/tmp/minebrew-artifacts.tar"
        with tempfile.TemporaryDirectory(prefix="minebrew-artifacts-") as scratch:
            root = Path(scratch, "root")
            archive, clean = Path(scratch, Path(packed).name), Path(scratch, Path(unpacked).name)
            root.mkdir()
            for artifact in [{"source": AGENT_ARTIFACTS}, *self.artifacts]:
                source = shlex.quote(artifact["source"].lstrip("/"))
                excludes = " ".join(f"--exclude={shlex.quote(pattern)}" for pattern in artifact.get("exclude", []))
                pack = f"cd / && test -e {source} && {{ tar -cf {packed} {excludes} {source}; test -f {packed}; }}"
                if (await agent.exec(pack, env=env, root=True)).return_code != 0:
                    continue  # the agent left nothing there
                await agent.download_file(packed, str(archive))
                await agent.exec(f"rm -f {packed}", env=env, root=True)
                await asyncio.to_thread(_unpack, archive, root)
            await asyncio.to_thread(_pack, root, clean)
            await verifier.upload_file(str(clean), unpacked)
        placed = await verifier.exec(
            f"tar -xf {unpacked} --no-same-owner -C / && rm -f {unpacked}", env=env, root=True
        )
        if placed.return_code != 0:
            raise RuntimeError(f"the verifier could not take the agent's artifacts: {placed.stderr or placed.stdout}")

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
                    if isinstance(data, dict) and "reward" in data:
                        values = [data["reward"]]
                    if not values or not all(isinstance(v, (int, float)) for v in values):
                        return 0.0
                    reward = sum(values) / len(values)
            except ValueError:
                return 0.0
            return reward if math.isfinite(reward) else 0.0
        return 0.0


def _unpack(archive: Path, root: Path) -> None:
    """Extract an archive the agent's container made, leaving out whatever could act against the verifier."""
    with tarfile.open(archive) as tar:
        tar.errorlevel = 0  # a member the filter refuses is skipped, the rest still arrives
        tar.extractall(root, filter="data")


def _pack(root: Path, archive: Path) -> None:
    with tarfile.open(archive, "w") as tar:
        for entry in sorted(root.iterdir()):
            tar.add(entry, arcname=entry.name)
