# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Board: a self-hosted, file-backed dashboard for training runs.

Trainers write a run directory with the functions below; ``mbrew board`` serves it, along with every other run
under the same folders, rescanned as runs come and go:

    run.json             kind, start time, rollouts directory (relative to the run, so archived or moved runs
                         keep their trajectories) and the run config; the directory names the run
    metrics.jsonl        {"step", "time", <tag>: value, ...} per log call; a later record wins its step
    samples/<step>.json  prompt groups trained at a step; each rollout names its session file
    hardware.jsonl       {"time", "gpus": [{"node", "index", "role", "util", "mem", "total"}, ...]} per GPU poll
"""

import json
import math
import os
import time as _time
from pathlib import Path

from minebrew.board.server import serve

__all__ = ["init", "log", "log_hardware", "log_samples", "serve"]


def init(run_dir, *, kind: str, config, rollouts=None, start: float | None = None) -> Path:
    """Create the run directory, describe the run and return its absolute path; a resumed run keeps its start."""
    run_dir = Path(run_dir).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "run.json"
    if not start:
        try:
            start = json.loads(path.read_text())["start"]
        except (OSError, ValueError, KeyError, TypeError):  # no run.json, one cut short, or another tool's
            start = _time.time()
    rollouts = os.path.relpath(rollouts, run_dir) if rollouts else None
    info = {"kind": kind, "start": start, "rollouts": rollouts, "config": config}
    path.write_text(json.dumps(info, indent=1, default=lambda value: getattr(value, "__dict__", str(value))))
    return run_dir


def log(run_dir, step: int, metrics: dict, time: float | None = None) -> None:
    """Append one step's scalar metrics; non-numeric values are skipped and non-finite ones stored as null."""
    record = {"step": step, "time": time or _time.time()}
    for tag, value in metrics.items():
        try:
            value = float(value)
        except (TypeError, ValueError):
            continue
        record[tag] = value if math.isfinite(value) else None
    with open(Path(run_dir) / "metrics.jsonl", "a") as file:
        file.write(json.dumps(record) + "\n")


def log_samples(run_dir, step: int, groups: list) -> None:
    """Record the prompt groups trained at ``step``.

    ``groups`` is [{"task", "prompt", "rollouts": [{"session", "reward", "tokens"}]}], ids as the gateways name them.
    """
    path = Path(run_dir) / "samples" / f"{step}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(groups))


def log_hardware(run_dir, gpus: list, time: float | None = None) -> None:
    """Append one poll of every GPU: {"node", "index", "role", "util" (%), "mem", "total" (GB)}."""
    with open(Path(run_dir) / "hardware.jsonl", "a") as file:
        file.write(json.dumps({"time": time or _time.time(), "gpus": gpus}) + "\n")
