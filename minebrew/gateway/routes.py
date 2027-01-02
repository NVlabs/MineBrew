# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""The routed experts of a saved session, in a file beside it, so that a resumed run can train on the session.

They are large (a byte for each expert, layer and token), so they are kept only while a checkpoint may need them.
"""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path

import numpy as np

from minebrew.trajectory.models import Trace


def _path(session_file: Path) -> Path:
    return session_file.with_suffix(".routes.npz")


def save_routes(session_file: Path, traces: list[Trace]) -> None:
    routes = {str(index): trace.routed_experts for index, trace in enumerate(traces)}
    np.savez(_path(session_file), **{name: rows for name, rows in routes.items() if rows is not None})


def load_routes(session_file: Path, traces: list[Trace]) -> None:
    with np.load(_path(session_file)) as routes:
        for index, trace in enumerate(traces):
            trace.routed_experts = routes.get(str(index))


def delete_routes(save_dir: Path, open_groups: Collection[str], before: float) -> None:
    """Delete the routes written ``before`` a checkpoint of groups it does not hold open: no resume trains on them."""
    for path in save_dir.glob("task_*/ses_*.routes.npz"):
        if path.parent.name.removeprefix("task_") not in open_groups and path.stat().st_mtime < before:
            path.unlink()
