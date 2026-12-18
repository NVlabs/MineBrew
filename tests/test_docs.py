"""What the README, the docs and the skills say is checked against the code, so that they cannot drift from it."""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import BaseModel

from minebrew import config
from minebrew.config import reference
from minebrew.config.schema import Config, table_of
from minebrew.datasets import READERS
from minebrew.harness import HARNESSES
from minebrew.run import gpus_needed
from minebrew.runtime import RUNTIMES
from minebrew.task import TaskSpec
from minebrew.trajectory import BUILDERS, EVALUATORS

ROOT = Path(__file__).resolve().parents[1]
PAGES = sorted(
    page for pattern in ("README.md", "docs/**/*.md", "skills/**/*.md", "examples/**/*.md") for page in ROOT.glob(pattern)
)
TOML_FILES = sorted([*ROOT.glob("examples/**/*.toml"), *ROOT.glob("skills/**/*.toml")])
PYTHON_FILES = sorted([*ROOT.glob("examples/**/*.py"), *ROOT.glob("skills/**/*.py")])
LAUNCHERS = sorted(ROOT.glob("examples/**/*.sbatch"))
FLAGS = {
    "train": {"harness", "data", "recipe", "out", "dry-run", "help"},
    "rollout": {"harness", "data", "recipe", "out", "dry-run", "help"},
    "doctor": {"harness", "data", "recipe", "out", "nodes", "json", "path", "help"},
    "board": {"port", "host", "help"},
    "help": {"markdown", "help"},
}
# Where a command ends before its line does: at `&&`, `;` or `|`, with its span, at a comment.
ENDS = r"&&|[;|`]|(?:^|\s)#.*"
COMMAND = re.compile(rf"\bmbrew(?:\.sbatch)? +([a-z]+)\b(.*?)(?={ENDS}|$)", re.M)
# A command line that runs mbrew: by itself, behind `docker exec <name>` or `nohup`, or as a Slurm job.
STARTS = re.compile(r"\s*(?:(?:docker exec [^|;&]*? +|nohup +)*mbrew|sbatch .*\bmbrew\.sbatch) +([a-z]+)\b")
FENCE = re.compile(r"^([ >]*)```(\w*)\n(.*?)^[ >]*```", re.S | re.M)
SPAN = re.compile(r"`([^`\n]+)`")
TABLES = "|".join(Config.model_fields)
KEY = re.compile(rf"(?<![\w./-])(?<!from )(?<!import )((?:{TABLES})(?:\.[a-z_0-9]+)+)\b(?![(/])")
# A span that is a table and a key of it, with or without a value: `[rollout] batch_size`.
TABLE_KEY = re.compile(rf"\[+((?:{TABLES})(?:\.[a-z_0-9]+)*)\]+ ([a-z_0-9]+(?:\.[a-z_0-9]+)*)(?: = .*)?")
FLAG = re.compile(r"(?<!\S)--([a-z_]+(?:\.[a-z_0-9]+)+)")
JSONL_ONLY = {"runtime.dockerfile"}  # the jsonl reader builds the task's image from it
# `reward.json` is the file a Harbor task's tests write, not a key of [reward]; `data.toml` is a file of a run.
FILE_ENDINGS = {"json", "toml"}

name_of = lambda path: str(path.relative_to(ROOT))  # noqa: E731
pages = pytest.mark.parametrize("page", PAGES, ids=name_of)


def blocks(page: Path, *languages: str) -> Iterator[str]:
    """The fenced blocks of a page in one of ``languages``, without the quote or list indent they sit in."""
    for indent, language, body in FENCE.findall(page.read_text()):
        if language in languages:
            yield "".join(line.removeprefix(indent) for line in body.splitlines(keepends=True))


def prose(page: Path) -> str:
    return FENCE.sub("", page.read_text())


def unknown(path: list[str], model: type[BaseModel] = Config) -> str | None:
    """The first part of a dotted key that ``model`` does not have, or None when the whole key exists."""
    for depth, part in enumerate(path):
        field = model.model_fields.get(part)
        if field is None:
            return None if model.model_config.get("extra") == "allow" else ".".join(path[: depth + 1])
        model = table_of(field.annotation)
        if model is None:  # a value, or a table the schema leaves to a plugin, such as evaluator.config
            below = path[depth + 1 :]
            return ".".join(path) if below and "dict" not in str(field.annotation) else None
    return None


def leaves(value: object, path: list[str]) -> Iterator[list[str]]:
    if isinstance(value, dict) and value:
        for key, inner in value.items():
            yield from leaves(inner, [*path, key])
    elif isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        for item in value:
            yield from leaves(item, path)
    else:
        yield path


def keys_of(toml: str) -> Iterator[list[str]]:
    """The keys a TOML block sets. A block that shows alternatives is not valid TOML and is read line by line."""
    try:
        tables = {name: value for name, value in tomllib.loads(toml).items() if isinstance(value, (dict, list))}
        yield from leaves(tables, [])
    except tomllib.TOMLDecodeError:
        table: list[str] = []
        for line in toml.splitlines():
            if header := re.match(r"\s*\[+([\w.]+)\]+", line):
                table = header[1].split(".")
            elif table and (key := re.match(r"\s*([a-z_0-9]+)\s*=", line)):
                yield [*table, key[1]]


def tasks_of(page: Path) -> Iterator[dict]:
    """The tasks a page shows in JSON blocks: one object a block, or one a line as in a task file."""
    for block in blocks(page, "json"):
        for text in (block, *block.splitlines()):
            try:
                task = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(task, dict) and "instruction" in task:
                yield task


def wrong_keys(page: Path) -> list[str]:
    """The keys a page names that do not exist: in spans, as ``--table.key`` flags and in JSON task lines."""
    spans = SPAN.findall(prose(page))
    named = {key for span in spans for find in (KEY.findall, FLAG.findall) for key in find(span)}
    named |= set(FLAG.findall(page.read_text()))
    named |= {".".join(found.groups()) for found in map(TABLE_KEY.fullmatch, spans) if found}
    named = {key for key in named if key.rsplit(".", 1)[1] not in FILE_ENDINGS} - JSONL_ONLY
    # A task carries its own runtime, agent, builder and evaluator tables, with a few keys a config has not.
    wrong = {key for key in named if unknown(key.split(".")) and unknown(key.split("."), TaskSpec)}
    # A task line holds the keys of a task only, and those the jsonl reader takes out of it.
    wrong |= {unknown(key, TaskSpec) for task in tasks_of(page) for key in leaves(task, [])} - {None} - JSONL_ONLY
    return sorted(wrong)


def wrong_flags(launcher: Path) -> list[str]:
    """The ``--table.key`` flags of a launcher that name no config key."""
    return sorted({key for key in FLAG.findall(launcher.read_text()) if unknown(key.split("."))})


@pages
def test_every_config_key_a_page_names_exists(page):
    assert not wrong_keys(page)


@pytest.mark.parametrize("launcher", LAUNCHERS, ids=name_of)
def test_every_config_key_a_launcher_passes_exists(launcher):
    assert not wrong_flags(launcher)


@pages
def test_every_toml_block_sets_real_keys(page):
    wrong = sorted({missing for block in blocks(page, "toml") for key in keys_of(block) if (missing := unknown(key))})
    assert not wrong


@pytest.mark.parametrize("file", TOML_FILES, ids=name_of)
def test_every_shipped_toml_file_sets_real_keys(file):
    assert not sorted({missing for key in leaves(tomllib.loads(file.read_text()), []) if (missing := unknown(key))})


def wrong_commands(page: Path) -> list[str]:
    """The ``mbrew`` commands of a page the CLI would refuse."""
    wrong = []
    # A flag its command does not take, anywhere on the page.
    for command, rest in COMMAND.findall(page.read_text().replace("\\\n", " ")):
        if command in FLAGS:  # prose such as "mbrew runs from the project folder" names no command
            flags = re.findall(r"(?<!\S)--([\w-]+)(?![\w.-])", rest)
            wrong += [f"mbrew {command} --{flag}" for flag in flags if flag not in FLAGS[command]]
    # A command there is not, where mbrew starts a command line: in shell blocks and in spans.
    lines = [line for block in blocks(page, "bash", "sh") for line in block.replace("\\\n", " ").splitlines()]
    parts = [part for line in lines + SPAN.findall(prose(page)) for part in re.split(ENDS, line)]
    wrong += [f"mbrew {found[1]}" for found in map(STARTS.match, parts) if found and found[1] not in FLAGS]
    return sorted(set(wrong))


@pages
def test_every_mbrew_command_is_one_the_cli_takes(page):
    assert not wrong_commands(page)


def lost_targets(page: Path) -> list[str]:
    """The links of a page, and the repository paths it names, that lead nowhere. Code blocks hold no links."""
    text = prose(page)
    targets = set(re.findall(r"\]\(([^)\s]+)\)", text)) | set(re.findall(r'(?:href|src|srcset)="([^"]+)"', text))
    targets = {target.split("#")[0] for target in targets if not re.match(r"[a-z]+:|#", target)}
    paths = re.findall(r"`((?:minebrew|examples|skills|docs|dockerfile|assets)/[\w./-]+)`", text)
    # A page names a path from the repository root, or from its own folder as a skill does for its assets.
    lost = [path for path in paths if not ((ROOT / path).exists() or (page.parent / path).exists())]
    return sorted({target for target in targets if target and not (page.parent / target).exists()} | set(lost))


@pages
def test_every_link_and_path_leads_somewhere(page):
    assert not lost_targets(page)


def importable(name: str) -> bool:
    """Whether a dotted name is a module, or a name its module holds. A submodule need not be loaded yet."""
    module, _, attribute = name.rpartition(".")
    try:
        return hasattr(importlib.import_module(module), attribute) or bool(importlib.util.find_spec(name))
    except ImportError:
        return False


def lost_imports(source: Path) -> list[str]:
    """The minebrew names a python file, or the python blocks of a page, import and the package does not have."""
    named = set()
    for code in blocks(source, "python") if source.suffix == ".md" else [source.read_text()]:
        try:
            tree = ast.parse(code)
        except SyntaxError:  # a block that shows a part of a file
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                named |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level:
                named |= {f"{node.module}.{alias.name}".removesuffix(".*") for alias in node.names}
    return sorted(name for name in named if name.startswith("minebrew.") and not importable(name))


@pytest.mark.parametrize("source", [*PAGES, *PYTHON_FILES], ids=name_of)
def test_every_import_an_example_shows_works(source):
    assert not lost_imports(source)


# Each check, run on a page made for it: what it has to find, and what it has to leave alone.
CRAFTED = {
    "a command the CLI does not have": (
        wrong_commands,
        "```bash\nmbrew sft --epochs 3\n```\nThen `mbrew eval --checkpoint x` or `docker exec box mbrew tune`, "
        'or `docker exec -i -w "$PWD" minebrew mbrew docter`.',
        ["mbrew docter", "mbrew eval", "mbrew sft", "mbrew tune"],
    ),
    "a wrong flag in a span that starts with another word": (
        wrong_commands,
        "`sbatch recipe/slurm/mbrew.sbatch train --bogus` and `docker exec box mbrew doctor --nope`",
        ["mbrew doctor --nope", "mbrew train --bogus"],
    ),
    "a wrong flag outside shell blocks": (
        wrong_commands,
        "```console\n$ mbrew rollout --fake\n```\nRun mbrew board --wrong to see it.",
        ["mbrew board --wrong", "mbrew rollout --fake"],
    ),
    "help is a flag of every command": (wrong_commands, "```bash\nmbrew train --help\n```", []),
    "what follows a command is not its flags": (
        wrong_commands,
        "```bash\nmbrew doctor && docker run --gpus all img\nmbrew doctor; ls --color   # or --all | mbrew sft\n```",
        [],
    ),
    "prose names no command": (wrong_commands, "mbrew runs from the project folder. `mbrew` reads three files.", []),
    "a shell line that names the program runs no command": (
        wrong_commands,
        '```bash\ncp slurm/mbrew.sbatch mine.sbatch\necho "mbrew is ready"\npip show mbrew || echo mbrew missing\n```',
        [],
    ),
    "a name imported under another": (
        lost_imports,
        "```python\nfrom minebrew.runtime import base as runtime_base\nimport minebrew.plugins as plugin\n```",
        [],
    ),
    "a block that shows a part of a file, an import of every name": (
        lost_imports,
        "```python\n    return reward * 2\n```\n```python\nfrom minebrew import *\nfrom minebrew.plugin import *\n```",
        ["minebrew.plugin"],
    ),
    "a module and a name that are not there": (
        lost_imports,
        "```python\nimport minebrew.plugin\nfrom minebrew.runtime import podman as runtime\n```",
        ["minebrew.plugin", "minebrew.runtime.podman"],
    ),
    "a key that ends like a file": (
        wrong_keys,
        "`runtime.env`, `vllm.env`, `actor.log`, `rollout.sh`, `data.toml` and `reward.json`",
        ["actor.log", "rollout.sh", "vllm.env"],
    ),
    "a table and a key of it": (
        wrong_keys,
        "`[rollout] batchsize`, `[rollout] batch_size = 8` and the log line `[rollout] run 3: gateways at ...`",
        ["rollout.batchsize"],
    ),
    "a flag in a span": (wrong_keys, "Pass `--rollout.bogus 1`, not `--rollout.batch_size 4`.", ["rollout.bogus"]),
    "a call in a code block is no link": (
        lost_targets,
        "```python\nreward = handlers[name](session)\n```\nSee [the page](nowhere.md) and `docs/nowhere.md`.",
        ["docs/nowhere.md", "nowhere.md"],
    ),
    "a task line": (
        wrong_keys,
        '```json\n{"instruction": "Fix it.", "runtime": {"dockerfile": "env/Dockerfile", "workdirs": "/app"}}\n```',
        ["runtime.workdirs"],
    ),
    "a flag of a launcher": (
        wrong_flags,
        'mbrew "$@" --train.stop_at "$SLURM_JOB_END_TIME" --ckpt.load_enabled',
        ["ckpt.load_enabled"],
    ),
}


@pytest.mark.parametrize(("check", "text", "found"), CRAFTED.values(), ids=CRAFTED)
def test_a_check_finds_what_is_wrong_on_a_page_and_nothing_else(tmp_path, check, text, found):
    page = tmp_path / "page.md"
    page.write_text(text + "\n")
    assert check(page) == found


def test_a_page_may_import_a_submodule_that_is_not_loaded_yet(monkeypatch):
    # Backends load at first use, and another test may have loaded this one.
    monkeypatch.delitem(sys.modules, "minebrew.runtime.docker", raising=False)
    monkeypatch.delattr("minebrew.runtime.docker", raising=False)

    assert importable("minebrew.runtime.docker")


def test_the_plugin_page_lists_every_built_in_name():
    page = (ROOT / "docs/plugins.md").read_text()
    names = [name for registry in (READERS, HARNESSES, BUILDERS, EVALUATORS, RUNTIMES) for name in registry.names()]
    assert not [name for name in names if f"`{name}`" not in page]


def test_package_sources_have_spdx_headers():
    missing = []
    for path in (ROOT / "minebrew").rglob("*"):
        if path.suffix not in {".py", ".js", ".css", ".html", ".svg"} or not path.is_file():
            continue
        header = path.read_text().splitlines()[:3]
        if not any("SPDX-FileCopyrightText: " in line for line in header) or not any(
            "SPDX-License-Identifier: Apache-2.0" in line for line in header
        ):
            missing.append(path.relative_to(ROOT))
    assert not missing


def test_the_config_page_is_the_generated_one():
    """``mbrew help --markdown`` writes the body of docs/config.md; a changed schema needs the page made again."""
    assert (ROOT / "docs/config.md").read_text().endswith(reference.markdown())


@pytest.mark.parametrize(("gpus", "half", "groups"), [(8, 4, 8), (4, 2, 4), (2, 1, 2)])
def test_the_new_project_template_makes_a_run_on_each_machine_its_skill_lists(gpus, half, groups):
    """The template names no GPU count: what a run derives on each machine is what the skill's table says."""
    project = ROOT / "skills/minebrew-new-project/assets/project"
    row = f"| {gpus} | {half} | {half} | {half} | {groups} |"  # GPUs, engines, training GPUs, cp_size, groups at once
    assert row in (ROOT / "skills/minebrew-new-project/SKILL.md").read_text()

    files = [project / name / f"{name}.toml" for name in ("harness", "data", "recipe")]
    cfg = config.load(files, [], config.Machine(gpus))

    assert gpus_needed(cfg) == (half, half)
    assert (cfg.vllm.num_engines, cfg.fsdp.cp_size, cfg.rollout.vllm_generate_batch_size) == (half, half, groups)


def test_every_config_key_says_what_it_does():
    tables = [(table, reference.keys(model)) for table, model, *_ in reference.tables()]
    assert not [f"{table}.{key}" for table, keys in tables for key, _, _, doc in keys if not doc]
