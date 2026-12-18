# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Which tasks already have a session under a rollout directory."""

from __future__ import annotations

import json
from pathlib import Path

from minebrew.task import SessionStatus, TaskSpec


class SavedRollouts:
    """The tasks an earlier run saved a session for.

    A saved session carries its task's metadata, and that is what tells tasks apart here. Sessions that
    ended in ERROR are left out, so a task with nothing else counts as not run.
    """

    def __init__(self, rollout_dir: str | Path) -> None:
        sessions = (json.loads(path.read_text()) for path in Path(rollout_dir).glob("task_*/ses_*.json"))
        self._tasks = {_key(session["metadata"]) for session in sessions if session["status"] != SessionStatus.ERROR}

    def __contains__(self, task: TaskSpec) -> bool:
        return _key(task.metadata) in self._tasks


def _key(metadata: dict) -> str:
    if not metadata:
        raise ValueError("A task needs metadata to be told apart from the others among saved sessions")
    return json.dumps(metadata, sort_keys=True, default=str)
