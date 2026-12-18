# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""``python -m minebrew.board.mock ROOT``: write two synthetic agentic RL runs under ROOT, serve ROOT, keep one live.

``mock_done`` finished three hours ago; ``mock_live`` keeps logging. Every board file is produced through the
writer API (metrics, prompt-group samples whose rollouts point at session files in the gateway's format, and GPU polls of a
two-node train/rollout split), so the whole board can be developed and tested without a GPU.
"""

import argparse
import json
import math
import os
import random
import time
import uuid
from pathlib import Path

from minebrew import board

STEP_S = 40 * 60  # simulated wall time of one training step
POLL_S = 60
TASKS = [
    "Fix the flaky integration test in tests/test_sync.py so it passes ten runs in a row.",
    "Add a --dry-run flag to the deploy script that prints the plan without touching servers.",
    "Promote the confirmed Bun-only convention from auto-memory into the root CLAUDE.md.",
    "Migrate the settings loader from configparser to tomllib and keep every default.",
    "Find why the nightly export drops rows with unicode names and fix the encoder.",
    "Split the 900-line utils.py into cohesive modules without changing the public API.",
    "Make the HTTP client retry idempotent requests on 503 with jittered backoff.",
    "Write a migration that backfills the created_at column for legacy orders.",
]
GPUS = [("10.0.0.1", i, "train" if i < 2 else "rollout") for i in range(8)] + [
    ("10.0.0.2", i, "rollout") for i in range(8)
]


def _metrics(rng: random.Random, step: int, steps: int) -> dict:
    p = step / steps
    noise = lambda scale: rng.gauss(0, scale)
    reward = 0.18 + 0.32 * (1 - math.exp(-3 * p)) + noise(0.025)
    step_time = STEP_S * (1 + noise(0.08))
    return {
        "rollout/reward_mean": reward,
        "rollout/raw_reward": 0.6 * reward + noise(0.01),
        "context_length": 14000 + 9000 * p + noise(800),
        "rollout/response_length_mean": 6000 + 3000 * p + noise(300),
        "rollout/truncated_rate": max(0.0, 0.08 - 0.05 * p + noise(0.01)),
        "rollout/num_rollouts": 512,
        "policy_loss": noise(0.01),
        "actor_grad_norm": 0.08 + abs(noise(0.02)),
        "actor_lr": 5e-6,
        "rollout_entropy": 0.62 - 0.2 * p + noise(0.01),
        "policy_clip_ratio": max(0.0, 0.004 + noise(0.002)),
        "rollout_abs_logratio": 0.03 + abs(noise(0.004)),
        "dynamic_filtering_pass_rate": 55 - 10 * p + noise(3),
        "timing/step_total": step_time,
        "timing/generation": 0.8 * step_time,
        "timing/policy_train": 0.55 * step_time,
        "perf/train_tokens_per_sec": 4000 + noise(150),
        "perf/mfu": 14 + noise(0.5),
        "session/run_ms": 1.4e6 + noise(1e5),
    }


def _session(rng: random.Random, task: str, session: str, prompt: str, reward: float) -> dict:
    """A session result: one trace of bash tool calls ending in a summary."""
    messages = []
    for turn in range(rng.randint(2, 5)):
        call_id = f"call-{uuid.uuid4().hex[:8]}"
        command = rng.choice(
            ["ls -la", "pytest -x -q tests", "git diff --stat", "grep -rn TODO src | head", "cat README.md | head -40"]
        )
        messages.append(
            {
                "role": "assistant",
                "content": None,
                "reasoning_content": f"Turn {turn + 1}: inspect the repo; `{command}` shows what to change.",
                "tool_calls": [
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {"name": "bash", "arguments": json.dumps({"command": command})},
                    }
                ],
            }
        )
        output = "\n".join(f"{command.split()[0]}: line {i} of simulated output" for i in range(rng.randint(1, 30)))
        messages.append({"role": "tool", "tool_call_id": call_id, "content": output})
    messages.append(
        {
            "role": "assistant",
            "content": "Done. The change is in place and the tests pass."
            if reward > 0
            else "I could not finish the task.",
        }
    )
    return {
        "session_id": session,
        "task_id": task,
        "status": "COMPLETED",
        "trajectory": {
            "metadata": {
                "builder": "prefix_merging",
                "evaluation": {"strategy": "harbor", "reward": reward, "resolved": reward == 1.0},
            },
            "traces": [
                {
                    "prompt_ids": [1] * 64,
                    "response_ids": [1] * 512,
                    "prompt_messages": [
                        {"role": "system", "content": "You are a coding agent working in /workspace.\n" * 20},
                        {"role": "user", "content": prompt},
                    ],
                    "response_messages": messages,
                    "tools": [
                        {
                            "type": "function",
                            "function": {
                                "name": "bash",
                                "description": "Run a shell command.",
                                "parameters": {"type": "object", "properties": {"command": {"type": "string"}}},
                            },
                        }
                    ],
                    "finish_reason": "stop",
                    "reward": reward,
                }
            ],
        },
        "timing": {
            "register_to_init_queue_ms": 1.0,
            "init_ms": 9000 + rng.random() * 2000,
            "run_ms": 6e5 + rng.random() * 6e5,
            "postrun_ms": 2000 + rng.random() * 3000,
        },
        "node_id": f"gateway-{rng.randrange(8)}",
        "error": None,
        "metadata": {},
    }


def _step(run_dir: Path, rng: random.Random, step: int, steps: int, at: float, groups: int, samples: int) -> None:
    metrics = _metrics(rng, step, steps)
    turns = 0
    snapshot = []
    for prompt in rng.sample(TASKS, groups):
        task = uuid.uuid4().hex
        rollouts = []
        for _ in range(samples):
            session = f"sk-minebrew-{uuid.uuid4()}"
            reward = rng.choice([0.25, 1.0, 1.0]) if rng.random() < metrics["rollout/reward_mean"] else 0.0
            path = run_dir / "rollouts" / f"task_{task}" / f"ses_{session}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            result = _session(rng, task, session, prompt, reward)
            turns += sum(
                message["role"] == "assistant"
                for trace in result["trajectory"]["traces"]
                for message in trace["response_messages"]
            )
            path.write_text(json.dumps(result))
            rollouts.append({"session": session, "reward": reward, "tokens": rng.randint(2000, 20000)})
        snapshot.append({"task": task, "prompt": prompt, "rollouts": rollouts})
    board.log_samples(run_dir, step, snapshot)
    if groups and samples:
        metrics["avg_turns"] = turns / (groups * samples)
    board.log(run_dir, step, metrics, time=at)


def _poll(run_dir: Path, rng: random.Random, at: float, training: bool) -> None:
    gpus = []
    for node, index, role in GPUS:
        busy = training if role == "train" else True
        util = min(100.0, max(0.0, (93 if busy else 4) + rng.gauss(0, 4)))
        mem = (152 if role == "train" else 166) + rng.gauss(0, 2)
        gpus.append({"node": node, "index": index, "role": role, "util": util, "mem": mem, "total": 179.1})
    board.log_hardware(run_dir, gpus, time=at)


def write(
    run_dir, steps: int = 40, groups: int = 6, samples: int = 8, seed: int = 0, end: float | None = None
) -> Path:
    """Write ``steps`` finished steps that end at ``end`` (default now); returns the run directory."""
    rng = random.Random(seed)
    end = end or time.time()
    start = end - steps * STEP_S
    config = {
        "actor": {"model_name_or_path": "Qwen/Qwen3.8-27B", "num_gpus_per_node": 2},
        "rollout": {"batch_size": 32, "n_samples_per_task": 16},
        "algo": {"advantage": {"estimator": "dr_grpo"}},
    }
    run_dir = board.init(run_dir, kind="rl", config=config, rollouts=Path(run_dir) / "rollouts", start=start)
    for at in range(int(start), int(end), POLL_S):
        _poll(run_dir, rng, at, training=(at - start) % STEP_S > 0.7 * STEP_S)
    for step in range(1, steps + 1):
        _step(run_dir, rng, step, steps, start + step * STEP_S, groups, samples)
    for name in ("run.json", "metrics.jsonl", "hardware.jsonl"):
        os.utime(run_dir / name, (end, end))  # the board tells live from idle by file times
    return run_dir


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m minebrew.board.mock", description=__doc__)
    parser.add_argument("root", help="folder to write the two runs into")
    parser.add_argument("--steps", type=int, default=40)
    parser.add_argument("--port", type=int, default=6006)
    parser.add_argument(
        "--interval", type=float, default=5.0, help="seconds between live GPU polls; a step lands every 6"
    )
    args = parser.parse_args()
    write(Path(args.root) / "mock_done", steps=args.steps, seed=1, end=time.time() - 3 * 3600)
    run_dir = write(Path(args.root) / "mock_live", steps=args.steps)
    print(f"[board] mock runs in {run_dir.parent}, serving {board.serve([args.root], port=args.port)}", flush=True)
    rng, step, polls = random.Random(2), args.steps, 0
    while True:
        time.sleep(args.interval)
        polls += 1
        _poll(run_dir, rng, time.time(), training=polls % 6 == 5)
        if polls % 6 == 0:
            step += 1
            _step(run_dir, rng, step, args.steps, time.time(), 6, 8)


if __name__ == "__main__":
    main()
