# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""The tasks of a run: read from a dataset on disk, given their images, then saved as the JSONL file the trainer reads.

``[dataset] format`` names a reader: ``harbor``, ``jsonl``, or your own function as ``package.module:function`` or
``path/file.py:function``. A reader takes the ``[dataset]`` table and a task limit. It returns one pair per task:
the fields the dataset sets, as a dict in the shape of ``TaskSpec`` without the image, and the ``Environment``
that image is built from.

``plan`` lays each task over the run's ``[runtime]``, ``[agent]``, ``[builder]`` and ``[evaluator]`` tables, where
the task's own fields win, and names the image that holds its agent, or all of them when ``[[agent]]`` lists a
pool. Inside ``runtime.env``, ``evaluator.env`` and ``evaluator.config`` the two are joined key by key, and the
run's ``prepare`` steps run before the task's own. ``load`` builds the images that are missing.
"""

import json
from itertools import islice
from pathlib import Path

from pydantic import ValidationError

from minebrew import plugins, runtime
from minebrew.datasets import images
from minebrew.datasets.images import Environment
from minebrew.harness import create_harness
from minebrew.task import TaskSpec
from minebrew.trajectory import BUILDERS, EVALUATORS

READERS: plugins.Registry = plugins.Registry(
    "dataset format", None, {"harbor": "minebrew.datasets.harbor:read", "jsonl": "minebrew.datasets.jsonl:read"}
)


def plan(tables: dict, limit: int | None = None) -> tuple[images.Planned, images.DockerStore | images.SifStore | None]:
    """The first ``limit`` tasks of ``tables["dataset"]`` with the images they run on, and the store of those images.

    Nothing is built here, so ``mbrew doctor`` reads from it what a launch would build. A reader that fails and a
    task of the wrong shape each stop it with one line.
    """
    dataset, sandbox, evaluator = tables["dataset"], dict(tables["runtime"]), tables["evaluator"]
    name, backend = dataset.get("format") or "", sandbox.get("backend", "docker")
    try:
        read = READERS.resolve(name)
    except (ValueError, TypeError) as error:
        raise SystemExit(f"[dataset] format: {_raised(error)}") from None
    try:  # a mistyped backend has no store, and would be read as one whose tasks name no image
        runtime.RUNTIMES.resolve(backend)
    except (ValueError, TypeError) as error:
        raise SystemExit(f"[runtime] backend: {_raised(error)}") from None
    image_dir, builder = sandbox.pop("image_dir", None), sandbox.pop("image_builder", "docker")
    mirror, _ = sandbox.pop("registry_mirror", None), sandbox.pop("build_workers", None)
    shared = {key: tables[key] for key in ("agent", "builder") if tables.get(key)}
    try:  # a reader is user code: it can raise anything, and one written as a generator runs here
        drafts = read(dataset, limit)
        listable = hasattr(drafts, "__iter__") or hasattr(drafts, "__getitem__")  # rows may be indexed and no more
        drafts = list(drafts) if listable else [drafts]  # None or an object: refused below
    except Exception as error:
        raise SystemExit(f"[dataset] format {name}: {_raised(error)}") from None
    if not all(isinstance(one, (tuple, list)) and len(one) == 2 and isinstance(one[0], dict) for one in drafts):
        raise SystemExit(f"[dataset] format {name} must return one (task, Environment) pair per task, the task a dict")
    if not drafts:
        raise SystemExit(f"[dataset] format {name} returned no tasks")
    store = images.open_store(backend, image_dir, builder, mirror)
    planned = []
    for index, (task, environment) in enumerate(drafts, 1):
        try:
            _check_tables(task)
            laid = {
                **shared,
                **task,
                "runtime": _runtime(sandbox, task.get("runtime", {})),
                "evaluator": _evaluator(evaluator, task.get("evaluator", {}), sandbox),
            }
            planned.append(images.plan(_anchored(laid), environment, store))
        except Exception as error:  # a field of the wrong shape, or an agent that does not load
            raise SystemExit(f"Task {_name(task.get('metadata'), index)}: {_reason(error)}") from None
    check([task for task, _ in planned])
    return planned, store


def load(tables: dict, limit: int | None = None) -> list[TaskSpec]:
    """The first ``limit`` tasks of ``tables["dataset"]`` that have an image, built here if missing."""
    return images.build(*plan(tables, limit), tables["runtime"].get("build_workers", 1))


def check(tasks: list[TaskSpec]) -> None:
    """Load every extension the tasks name and make one builder and evaluator of each kind.

    A wrong name or a wrong ``config`` key then stops the launch, before an image is built, where it would
    otherwise fail every session one by one. So does a task whose ``metadata`` is empty or the same as an earlier
    task's: a saved session is matched to its task by it, and a rollout stops on a task it cannot match.
    """
    seen, firsts = set(), {}
    for index, task in enumerate(tasks, 1):
        # The key gateway/saved.py tells tasks apart by.
        first = firsts.setdefault(json.dumps(task.metadata, sort_keys=True, default=str), index)
        if not task.metadata or first != index:
            twins = f"Tasks {first} and {index} have the same metadata"
            problem = twins if task.metadata else f"Task {index} has no metadata"
            raise SystemExit(f"{problem}. A saved session finds its task by it: give every task its own task_name.")
        agents = task.agent if isinstance(task.agent, list) else [task.agent]
        sandboxes = [task.runtime, *([task.evaluator.runtime] if task.evaluator.runtime else [])]
        kind = (
            *(agent.model_dump_json() for agent in agents),  # a harness may refuse any of its settings
            *(key for sandbox in sandboxes for key in (sandbox.backend, *sorted(sandbox.options))),
            task.builder.strategy,
            *sorted(task.builder.config),
            task.evaluator.strategy,
            *sorted(task.evaluator.config),
        )
        if kind in seen:
            continue
        seen.add(kind)
        try:
            for agent in agents:
                create_harness(agent)
            for sandbox in sandboxes:
                runtime.backend(sandbox)
            BUILDERS.resolve(task.builder.strategy)(**task.builder.config)
            EVALUATORS.resolve(task.evaluator.strategy)(**task.evaluator.config)
        except Exception as error:  # an extension is user code: it can raise anything
            raise SystemExit(f"Task {_name(task.metadata, index)}: {_raised(error)}") from None


def _name(metadata: object, index: int) -> object:
    """What a message calls a task: its ``task_name``, else its place among the tasks, from 1."""
    return isinstance(metadata, dict) and metadata.get("task_name") or index


def _reason(error: Exception) -> str:
    """What went wrong with a task, in one line: its fields of the wrong shape, else what was raised."""
    if not isinstance(error, ValidationError):
        return _raised(error)
    table = ("agent",) if error.title == "AgentSpec" else ()  # an agent is checked alone, to name its image
    fields = []
    for issue in error.errors():
        path, kind = (*table, *issue["loc"]), issue["type"]
        if not table and path[:1] == ("agent",) and len(path) > 1:
            # A task's agent is a table or a list of them. pydantic tries both and puts the name of each try second
            # in the path. The try that does not fit what was written fails on its type alone: it is left out.
            if len(path) == 2 and (kind == "list_type" or kind == "model_type" and isinstance(issue["input"], list)):
                continue
            path = ("agent", *path[2:])
        fields.append(f"{'.'.join(map(str, path))}: {issue['msg']}".removeprefix(": "))
    return "; ".join(fields)


def _raised(error: Exception) -> str:
    """What an extension raised, in one line. A pydantic error of its own is not spelled out as fields of the task."""
    first = str(error).strip().partition("\n")[0]
    # ValueError and TypeError are how MineBrew words its own refusals; anything else needs its type to be read.
    return first if isinstance(error, (ValueError, TypeError)) else f"{type(error).__name__}: {first}"


def _check_tables(task: dict) -> None:
    """Refuse by its name a field of ``task`` that is read as a table here and is something else."""
    evaluator = ("evaluator", "evaluator.config", "evaluator.env", "evaluator.runtime", "evaluator.runtime.env")
    for name in ("runtime", "runtime.env", "builder", *evaluator):  # a table comes before what it holds
        value = task
        for key in name.split("."):
            value = value.get(key, {})
        if not isinstance(value, dict):
            raise TypeError(f"{name} is {value!r}, not a table")
    agents = task.get("agent", {})
    if not all(isinstance(agent, dict) for agent in (agents if isinstance(agents, list) else [agents])):
        raise TypeError(f"agent is {agents!r}, not a table or a list of tables")


def _anchored(task: dict) -> dict:
    """``task`` with the file paths in its extension names made absolute: every node of a run loads the same file."""

    def anchor(table: dict, key: str) -> dict:
        return {**table, key: plugins.absolute(table[key])} if isinstance(table.get(key), str) else table

    agent, evaluator = task.get("agent"), anchor(task["evaluator"], "strategy")
    if "runtime" in evaluator:
        evaluator = {**evaluator, "runtime": anchor(evaluator["runtime"], "backend")}
    return {
        **task,
        **({"agent": [anchor(one, "harness") for one in agent] if isinstance(agent, list) else anchor(agent, "harness")} if agent else {}),
        **({"builder": anchor(task["builder"], "strategy")} if task.get("builder") else {}),
        "runtime": anchor(task["runtime"], "backend"),
        "evaluator": evaluator,
    }


def _over(base: dict, top: dict, *tables: str) -> dict:
    """``top`` over ``base`` key by key, and the same inside each of ``tables``."""
    return {**base, **top, **{table: {**base.get(table, {}), **top.get(table, {})} for table in tables}}


def _runtime(base: dict, top: dict) -> dict:
    """A task's runtime over the run's ``[runtime]``. The run's ``prepare`` steps come first, then the task's."""
    return {**_over(base, top, "env"), "prepare": [*base.get("prepare", []), *top.get("prepare", [])]}


def _evaluator(base: dict, top: dict, sandbox: dict) -> dict:
    """The task's evaluator over the run's. A runtime of its own is laid over the run's ``[runtime]`` as well."""
    evaluator = _over(base, top, "config", "env")
    return {**evaluator, "runtime": _runtime(sandbox, top["runtime"])} if "runtime" in top else evaluator


def write_jsonl(tasks: list[TaskSpec], path: str | Path) -> None:
    """Save the tasks one per line: the file ``data.task_dataset`` names."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("".join(task.model_dump_json() + "\n" for task in tasks))


def read_jsonl(path: str | Path, limit: int | None = None) -> list[TaskSpec]:
    """The first ``limit`` tasks of a file that holds one task per line."""
    try:
        with open(path) as lines:
            written = list(islice(filter(str.strip, lines), limit))
    except UnicodeDecodeError:
        raise SystemExit(f"{path} is not a text file of JSON lines. Unpack it, or save it as UTF-8.") from None
    tasks = []
    for index, line in enumerate(written, 1):
        try:
            tasks.append(TaskSpec.model_validate_json(line))
        except ValidationError as error:
            raise SystemExit(f"Task {index} of {path}: {_reason(error)}") from None
    return tasks


__all__ = ["READERS", "Environment", "check", "load", "plan", "read_jsonl", "write_jsonl"]
