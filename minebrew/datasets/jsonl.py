# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Tasks from a JSONL file, the format for any dataset that is not in Harbor's layout.

Each line holds the fields of one task, as in ``TaskSpec``. It needs ``instruction`` and where the task's
environment comes from: ``runtime.image``, an image Docker can pull, or ``runtime.dockerfile``, a Dockerfile by its
path from the JSONL file, built with its folder as the context. Everything a line leaves out comes from the tables
of the run:

  {"instruction": "Fix the failing test.", "runtime": {"image": "python:3.12-slim", "workdir": "/workspace"},
   "evaluator": {"config": {"command": "python -m pytest -q"}}, "metadata": {"task_name": "parser-17"}}

With ``dockerfile``, a line without ``workdir`` takes the Dockerfile's last ``WORKDIR`` if that is a plain path from
the root, and the image is named after the Dockerfile's folder by its path from the JSONL file. With ``image``, a
``workdir`` the line sets is created if the image lacks it. One set in ``[runtime]`` is not created: it must exist
in the image. A task without ``metadata`` is named after its line.
"""

from __future__ import annotations

import json
import os
from itertools import islice
from pathlib import Path

from minebrew.datasets.images import Environment, last_workdir


def read(dataset: dict, limit: int | None = None) -> list[tuple[dict, Environment]]:
    """The first ``limit`` tasks of the file ``dataset["path"]``."""
    if not dataset.get("path"):
        raise SystemExit("[dataset] has no path. Set it to the JSONL file of tasks.")
    path = Path(dataset["path"]).expanduser().resolve()
    if not path.is_file():
        raise SystemExit(f"No JSONL file at {path}. A relative [dataset] path starts at the folder mbrew runs in.")
    try:
        with open(path) as lines:
            numbered = ((number, line) for number, line in enumerate(lines, 1) if line.strip())
            written = list(islice(numbered, limit))
    except UnicodeDecodeError:
        raise SystemExit(f"{path} is not a text file of JSON lines. Unpack it, or save it as UTF-8.") from None
    tasks = []
    for number, line in written:
        try:
            task = json.loads(line)
        except json.JSONDecodeError:
            task = None
        if not isinstance(task, dict):
            raise SystemExit(f"Line {number} of {path} is not a JSON object. Write each task whole on one line.")
        tasks.append(task)
    if not tasks:
        raise SystemExit(f"No tasks in {path}")
    return [_read(task, index, path) for index, task in enumerate(tasks, 1)]


def _read(task: dict, index: int, path: Path) -> tuple[dict, Environment]:
    runtime = task.get("runtime", {})
    if not isinstance(runtime, dict) or not isinstance(runtime.get("dockerfile", runtime.get("image")), str):
        raise SystemExit(
            f"Task {index} of {path} needs runtime.image, the name of a published image, or runtime.dockerfile, a path"
        )
    runtime = dict(runtime)
    task = {**task, "metadata": task.get("metadata") or {"task_name": f"{path.stem}-{index}"}, "runtime": runtime}
    if "dockerfile" in runtime:
        dockerfile = (path.parent / runtime.pop("dockerfile")).resolve()
        if not dockerfile.is_file():
            raise SystemExit(f"Task {index} of {path}: no Dockerfile at {dockerfile}")
        source = dockerfile.read_text()
        workdir = last_workdir(source) or ""
        # A WORKDIR with a variable, or one that starts at the WORKDIR before it, leads where only a build knows.
        if workdir.startswith("/") and "$" not in workdir:
            runtime.setdefault("workdir", workdir)
        # Named after the folder by its path from the JSONL file: repoA/env and repoB/env get an image each, even
        # when their Dockerfiles read the same, and one Dockerfile gets one however a line spells its path.
        name = os.path.relpath(dockerfile.parent, path.parent).lstrip("./") or dockerfile.parent.name
        return task, Environment(name, source, dockerfile.parent)
    image, workdir = runtime["image"], runtime.get("workdir")
    environment = Environment.published(image)
    if workdir:
        environment.dockerfile += f"WORKDIR {workdir}\n"
    return task, environment
