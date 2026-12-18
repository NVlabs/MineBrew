from __future__ import annotations

import base64
import hashlib
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from minebrew import datasets
from minebrew.datasets import images
from minebrew.task import TaskSpec

TABLES = {
    "agent": {"harness": "pi", "model_name": "openai/policy"},
    "builder": {"strategy": "prefix_merging_exclude_compaction"},
    "evaluator": {"strategy": "harbor"},
}


def _tables(tmp_path: Path, **runtime) -> dict:
    return {**TABLES, "dataset": {"format": "harbor", "path": str(tmp_path / "data")}, "runtime": runtime}


def _jsonl(tmp_path: Path, *tasks: dict, **runtime) -> dict:
    (tmp_path / "tasks.jsonl").write_text("".join(json.dumps(task) + "\n" for task in tasks))
    return {**TABLES, "dataset": {"format": "jsonl", "path": str(tmp_path / "tasks.jsonl")}, "runtime": runtime}


APPTAINER = """case "$1" in
  build) echo sif > "$4";;
  exec) echo "$2 $3 $4 $5" > started; printf %s "$9" > check; exit $(cat check_status 2>/dev/null || echo 0);;
esac"""


def test_sif_images_bake_the_agent_and_keep_its_install_as_an_init_step(tmp_path, harbor_task, commands, docker):
    harbor_task()
    capture = commands(docker=docker, apptainer=APPTAINER)
    tables = _tables(tmp_path, backend="apptainer", network="ptp", image_dir=str(tmp_path / "sif"))

    [task] = datasets.load(tables)
    dockerfile = (capture / "Dockerfile").read_text()
    (capture / "Dockerfile").unlink()
    assert datasets.load(tables) == [task]  # the baked image is found again by its name
    assert not (capture / "Dockerfile").exists()

    healthcheck, install = task.runtime.prepare
    assert (healthcheck.command, healthcheck.cwd) == ("make seed", "/app")
    assert install.command.startswith("unset LD_PRELOAD\nP=/opt/minebrew/pi-1.6.0\n")
    assert dockerfile.startswith("FROM debian:12-slim\nUSER root\n")
    assert dockerfile.endswith(f"RUN <<'MINEBREW'\n{install.command}\nMINEBREW\n")
    digest = hashlib.sha256(dockerfile.encode()).hexdigest()[:8]
    assert task.runtime.image == str(tmp_path / "sif" / f"debian-{digest}.sif")
    assert (task.runtime.backend, task.runtime.network) == ("apptainer", "ptp")
    assert (capture / "check").read_text() == f"{images.NEEDS_BASH}\ntest -d /app || exit 1\n{install.command}"
    # The check starts at the root. The folder mbrew runs in is not in the image, and Apptainer warns about that.
    assert (capture / "started").read_text().split() == ["--no-mount", "home,cwd,tmp", "--pwd", "/"]
    assert task.evaluator.config == {
        "tests_dir": str(tmp_path / "data" / "fix__bug" / "tests"),
        "verifier_timeout": 600.0,
    }


BUILDAH = """case "$7$9" in
  --registries-confbuild) cat "$8" > registries; cat "${16}" > Dockerfile; echo "${17}" > context; echo "$4" > store;;
  push*) echo "$9" > pushed; touch "${9#oci-archive:}";;
esac"""


def test_buildah_builds_the_same_sif_where_no_docker_daemon_runs(tmp_path, harbor_task, commands):
    harbor_task(image=None)
    apptainer = APPTAINER.replace("build) ", 'build) echo "$5" > converted; ')
    capture = commands(buildah=BUILDAH, apptainer=apptainer)  # no docker
    runtime = {"backend": "apptainer", "image_dir": str(tmp_path / "sif"), "image_builder": "buildah"}

    [task] = datasets.load(_tables(tmp_path, **runtime))

    _, install = task.runtime.prepare
    built = (capture / "Dockerfile").read_text().splitlines()
    # apt cannot drop to its own user under a single-uid mapping, and buildah 1.33 knows no heredoc RUN.
    assert built[:2] == ["FROM debian:12", images._APT_AS_ROOT.rstrip()]
    script, _, reader = built[-1].removeprefix("RUN echo ").partition(" | base64 -d | ")
    assert reader == "( sh <&3 ) 3<&0 < /dev/null"
    assert base64.b64decode(script, validate=True).decode() == f"{install.command}\n"
    assert (capture / "context").read_text().strip() == str(tmp_path / "data" / "fix__bug" / "environment")
    assert (capture / "registries").read_text() == 'unqualified-search-registries = ["docker.io"]\n'  # as Docker
    # The image is named after the Dockerfile a Docker build is given, so both builders fill one store.
    source = f"FROM debian:12\nWORKDIR /app{images.RUNTIME_LAYER}RUN <<'MINEBREW'\n{install.command}\nMINEBREW\n"
    name = f"fix--bug-{hashlib.sha256(source.encode()).hexdigest()[:8]}"
    assert task.runtime.image == str(tmp_path / "sif" / f"{name}.sif")
    archive = (capture / "pushed").read_text().strip().removeprefix("oci-archive:")
    assert (capture / "converted").read_text().strip() == f"oci-archive://{archive}"
    assert not Path(archive).exists()
    # Builds that share a store run one at a time, so each has its own, gone with the build.
    assert not Path((capture / "store").read_text().strip()).exists()


def test_buildah_asks_a_mirror_of_docker_hub_first(tmp_path, harbor_task, commands):
    harbor_task(image=None)
    capture = commands(buildah=BUILDAH, apptainer=APPTAINER)
    runtime = {"backend": "apptainer", "image_dir": str(tmp_path / "sif"), "image_builder": "buildah"}

    [task] = datasets.load(_tables(tmp_path, **runtime, registry_mirror="mirror.gcr.io"))

    registries = tomllib.loads((capture / "registries").read_text())
    assert registries["registry"] == [{"location": "docker.io", "mirror": [{"location": "mirror.gcr.io"}]}]
    assert "registry_mirror" not in task.runtime.model_dump()  # it names where images come from, not the task


def test_a_pool_of_agents_is_baked_whole_and_kept_on_the_task(tmp_path, harbor_task, commands, docker):
    harbor_task()
    commands(docker=docker)
    pi, codex = TABLES["agent"], {"harness": "codex", "model_name": "gpt-5.5"}
    tables = _tables(tmp_path, backend="docker")

    [task] = datasets.load({**tables, "agent": [pi, codex]})
    [swapped] = datasets.load({**tables, "agent": [codex, pi]})
    [alone] = datasets.load(tables)

    assert [agent.harness for agent in task.agent] == ["pi", "codex"]
    # One image whatever the order, and not the image of pi alone. An install that fails stops the script, so
    # the one after it cannot make the build or the image check pass.
    assert task.runtime.image == swapped.runtime.image != alone.runtime.image
    install = task.runtime.prepare[-1].command
    assert install.startswith("unset LD_PRELOAD\nP=/opt/minebrew/codex-0.171.0\n")
    assert "\nfi || exit 1\nP=/opt/minebrew/pi-1.6.0\n" in install
    assert install.endswith(alone.runtime.prepare[-1].command.removeprefix("unset LD_PRELOAD\n"))


def test_an_agent_with_nothing_to_install_adds_no_layer_and_no_prepare_step(tmp_path, harbor_task, commands, docker):
    harbor_task()
    capture = commands(docker=docker)
    shell = {"harness": "shell", "custom_shell": {"command": "true"}}

    [task] = datasets.load({**_tables(tmp_path, backend="docker"), "agent": shell})

    assert task.agent.harness == "shell"
    assert (capture / "Dockerfile").read_text() == f"FROM debian:12-slim{images.RUNTIME_LAYER}"
    assert [step.command for step in task.runtime.prepare] == ["make seed"]  # the task's own healthcheck


def test_docker_images_stay_in_the_docker_store(tmp_path, harbor_task, commands, docker):
    harbor_task()
    capture = commands(docker=docker)  # no apptainer
    tables = _tables(tmp_path, backend="docker", network="bridge", memory_mb=16384)

    [task] = datasets.load(tables)
    dockerfile = (capture / "Dockerfile").read_text()
    (capture / "Dockerfile").unlink()
    assert datasets.load(tables) == [task]  # the built image is found again by its tag
    assert not (capture / "Dockerfile").exists()

    digest = hashlib.sha256(dockerfile.encode()).hexdigest()[:8]
    assert task.runtime.image == f"minebrew-task/debian:{digest}"
    assert (task.runtime.backend, task.runtime.network, task.runtime.memory_mb) == ("docker", "bridge", 16384)
    check = f"{task.runtime.image} -lc {images.NEEDS_BASH}\ntest -d /app || exit 1"
    assert (capture / "check").read_text().startswith(check)


@pytest.mark.parametrize("backend", ["docker", "apptainer"])
def test_an_image_that_fails_its_check_is_not_kept(tmp_path, capsys, harbor_task, commands, docker, backend):
    harbor_task()
    capture = commands(docker=docker, apptainer=APPTAINER)
    (capture / "check_status").write_text("1")

    with pytest.raises(SystemExit, match="No task image could be built"):
        datasets.load(_tables(tmp_path, backend=backend, image_dir=str(tmp_path / "sif")))
    assert "failed its check" in capsys.readouterr().out
    if backend == "docker":
        assert (capture / "removed").read_text().startswith("minebrew-task/debian:")
    else:
        assert list((tmp_path / "sif").iterdir()) == []


def test_a_limit_reads_and_builds_only_the_first_tasks(tmp_path, harbor_task, commands, docker):
    for name in ("b_task", "a_task", "c_task"):
        harbor_task(name, image=None)
    (tmp_path / "data" / "c_task" / "tests" / "test.sh").unlink()  # past the limit, so never read
    capture = commands(docker=docker)

    tasks = datasets.load(_tables(tmp_path, backend="docker"), 2)
    assert [task.metadata["task_name"] for task in tasks] == ["a_task", "b_task"]
    assert len((capture / "images").read_text().split()) == 2


@pytest.mark.parametrize("workers,at_once", [({"build_workers": 4}, 4), ({}, 1)])
def test_images_build_as_many_at_a_time_as_the_runtime_allows(tmp_path, harbor_task, commands, workers, at_once):
    for name in ("a_task", "b_task", "c_task", "d_task"):
        harbor_task(name, image=None)
    slow = 'build) cat > /dev/null; mkdir "run.$$"; ls -d run.* | wc -l >> peak; sleep 0.5; rmdir "run.$$";;'
    capture = commands(docker=f'case "$1" in {slow} esac')

    assert len(datasets.load(_tables(tmp_path, backend="docker", **workers))) == 4
    assert max(map(int, (capture / "peak").read_text().split())) == at_once


def test_a_task_whose_image_cannot_be_built_is_left_out(tmp_path, capsys, harbor_task, commands):
    for name in ("a_task", "b_task", "c_task"):
        harbor_task(name, image=None)
    broken = 'build) cat > /dev/null; case "$3" in *b_task*) echo no space left; exit 1;; esac; echo "$3" >> images;;'
    capture = commands(docker=f'case "$1" in {broken} esac')

    tasks = datasets.load(_tables(tmp_path, backend="docker", build_workers=2))

    assert [task.metadata["task_name"] for task in tasks] == ["a_task", "c_task"]
    assert len((capture / "images").read_text().split()) == 2
    printed = capsys.readouterr().out
    assert "1 of 3 tasks are left out" in printed and "b_task" in printed and "no space left" in printed


def test_a_dataset_names_the_folder_of_skills_its_tasks_ship(tmp_path, harbor_task, commands, docker):
    for name in ("with_skills", "without"):
        harbor_task(name)
    skills = tmp_path / "data" / "with_skills" / "environment" / "skills"
    (skills / "vitest").mkdir(parents=True)
    commands(docker=docker)
    tables = _tables(tmp_path, backend="docker")

    assert [task.runtime.skills for task in datasets.load(tables)] == [None, None]  # only a named folder is read
    tables["dataset"]["skills"] = "environment/skills"
    assert [task.runtime.skills for task in datasets.load(tables)] == [str(skills), None]


@pytest.mark.parametrize("file", ["tests/test.sh", "instruction.md"])
def test_a_task_that_lacks_a_file_is_rejected(tmp_path, harbor_task, commands, docker, file):
    harbor_task()
    (tmp_path / "data" / "fix__bug" / file).unlink()
    commands(docker=docker)
    with pytest.raises(SystemExit, match=f"^Incomplete Harbor task fix__bug: missing .*{file}$"):
        datasets.load(_tables(tmp_path, backend="docker"))


def test_a_task_file_that_does_not_parse_is_named(tmp_path, harbor_task, commands, docker):
    harbor_task()
    (tmp_path / "data" / "fix__bug" / "task.toml").write_text("[environment\n")
    commands(docker=docker)
    with pytest.raises(SystemExit, match="^Harbor task fix__bug: task.toml does not parse: "):
        datasets.load(_tables(tmp_path, backend="docker"))


@pytest.mark.parametrize(
    "file,content,raised",
    [
        ("task.toml", b'[environment]\nname = "\xff"\n', "UnicodeDecodeError"),
        ("instruction.md", b"\xff\xfe Fix the bug.", "UnicodeDecodeError"),
        ("task.toml", b"environment = 5\n", "AttributeError"),
    ],
    ids=["task.toml is not UTF-8", "instruction.md is not UTF-8", "environment is not a table"],
)
def test_a_harbor_task_that_cannot_be_read_is_named_in_one_line(tmp_path, harbor_task, file, content, raised):
    for name in ("a_task", "fix__bug"):
        harbor_task(name)
    (tmp_path / "data" / "fix__bug" / file).write_bytes(content)

    with pytest.raises(SystemExit, match=f"^Harbor task fix__bug: {raised}: ") as refusal:
        datasets.plan(_tables(tmp_path, backend="docker"))
    assert "\n" not in str(refusal.value)


def test_a_harbor_task_needs_a_dockerfile_or_a_published_image(tmp_path, harbor_task, commands, docker):
    for name, image in (("a_published", "debian:12-slim"), ("b_neither", None)):
        harbor_task(name, image)
        (tmp_path / "data" / name / "environment" / "Dockerfile").unlink()
    commands(docker=docker)
    tables = _tables(tmp_path, backend="docker")

    [task] = datasets.load(tables, 1)
    assert task.runtime.image.startswith("minebrew-task/debian:")
    with pytest.raises(SystemExit, match="^Task b_neither: no Dockerfile and no published image to build its image"):
        datasets.load(tables)
    (tmp_path / "sandbox.py").write_text("from minebrew.runtime import BaseRuntime\nclass Mine(BaseRuntime): ...\n")
    tables["runtime"] = {"backend": f"{tmp_path}/sandbox.py:Mine", "image": "snapshot-7"}  # it brings its own images
    assert [task.runtime.image for task in datasets.load(tables)] == ["snapshot-7", "snapshot-7"]


def test_the_runtime_must_be_in_path(tmp_path, monkeypatch, harbor_task):
    harbor_task()
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(SystemExit, match="docker is not in PATH"):
        datasets.load(_tables(tmp_path, backend="docker"))


@pytest.mark.parametrize(
    "change,message",
    [
        ({"dataset": {"format": "csv", "path": "."}}, "Unknown dataset format 'csv'"),
        ({"runtime": {"backend": "agentenv"}}, "Task fix__bug: no runtime.image. The backend 'agentenv' brings"),
        ({"runtime": {"backend": "dockerr"}}, r"^\[runtime\] backend: Unknown runtime backend 'dockerr'\. Built in: "),
        ({"runtime": {"backend": "apptainer"}}, "image_dir"),
        ({"runtime": {"backend": "docker", "image_builder": "buildah"}}, "image_builder"),
        ({"runtime": {"backend": "docker", "registry_mirror": "mirror.gcr.io"}}, "registry_mirror"),
        ({"dataset": {"format": "harbor", "path": "/nonexistent"}}, "No Harbor tasks"),
        ({"dataset": {"format": "harbor", "path": __file__}}, "No Harbor tasks"),
        ({"dataset": {"format": "harbor"}}, r"\[dataset\] has no path"),
        ({"dataset": {"format": "jsonl"}}, r"\[dataset\] has no path"),
        (
            {"dataset": {"format": "jsonl", "path": "/nonexistent.jsonl"}},
            r"No JSONL file at /nonexistent.jsonl\. A relative \[dataset\] path starts at the folder mbrew runs in\.$",
        ),
        ({"dataset": {"format": "jsonl", "path": "."}}, "No JSONL file at /"),  # a folder
        *(
            ({"dataset": {"format": reader, "path": 2024}}, rf"^\[dataset\] format {reader}: [^\n]* not 'int'$")
            for reader in ("harbor", "jsonl")
        ),
        ({"agent": {"harness": "nope"}}, "Task fix__bug: Unknown harness 'nope'"),
        ({"builder": {"strategy": "nope"}}, "Task fix__bug: Unknown builder 'nope'"),
        (
            {"evaluator": {"strategy": "harbor", "config": {"nope": 1}}},
            "Task fix__bug: .*unexpected keyword argument 'nope'",
        ),
        (
            {"runtime": {"backend": "docker", "options": {"rootless": True}}},
            "Task fix__bug: runtime.options of 'docker' has no rootless",
        ),
    ],
)
def test_unusable_task_tables_are_rejected(tmp_path, harbor_task, commands, docker, change, message):
    harbor_task()
    commands(docker=docker)
    with pytest.raises(SystemExit, match=message):
        datasets.load({**_tables(tmp_path, backend="docker"), **change})


def test_a_dockerfile_task_is_named_after_itself_and_built_in_its_own_folder(tmp_path, harbor_task, commands, docker):
    harbor_task(image=None)
    capture = commands(docker=docker)

    [task] = datasets.load(_tables(tmp_path, backend="docker"))

    assert task.runtime.image.startswith("minebrew-task/fix--bug:")
    assert (capture / "Dockerfile").read_text().startswith("FROM debian:12\nWORKDIR /app\nUSER root\n")
    assert (capture / "context").read_text().split() == ["--file", "-", str(tmp_path / "data/fix__bug/environment")]


def test_tasks_on_the_same_published_image_share_one_build(tmp_path, harbor_task, commands, docker):
    for name in ("a_task", "b_task"):
        harbor_task(name, image="registry.example/team/office@sha256:abc")
    capture = commands(docker=docker)

    first, second = datasets.load(_tables(tmp_path, backend="docker"))

    assert first.runtime.image == second.runtime.image and first.runtime.image.startswith("minebrew-task/office:")
    assert len((capture / "images").read_text().split()) == 1
    assert (capture / "context").read_text().split() == ["-"]  # a published image needs no build context


def test_a_jsonl_task_is_laid_over_the_tables_of_the_run(tmp_path, commands, docker):
    line = {
        "instruction": "Fix the failing test.",
        "runtime": {"image": "python:3.12", "workdir": "/app", "memory_mb": 2048, "env": {"CI": "1"}},
        "evaluator": {"config": {"timeout": 60}},
        "metadata": {"source": "mine"},
    }
    capture = commands(docker=docker)
    tables = _jsonl(tmp_path, line, backend="docker", network="bridge", memory_mb=16384, env={"TZ": "UTC"})
    tables["evaluator"] = {"strategy": "command", "config": {"command": "make test"}}

    [task] = datasets.load(tables)

    dockerfile = (capture / "Dockerfile").read_text()
    assert dockerfile.startswith("FROM python:3.12\nWORKDIR /app\nUSER root\n")  # the workdir is made to exist
    assert task.runtime.image == f"minebrew-task/python:{hashlib.sha256(dockerfile.encode()).hexdigest()[:8]}"
    assert (task.instruction, task.metadata, task.agent.harness) == ("Fix the failing test.", {"source": "mine"}, "pi")
    assert (task.runtime.network, task.runtime.memory_mb, task.runtime.workdir) == ("bridge", 2048, "/app")
    assert task.runtime.env == {"TZ": "UTC", "CI": "1", "HOME": "/root"}
    [install] = task.runtime.prepare
    assert dockerfile.endswith(f"RUN <<'MINEBREW'\n{install.command}\nMINEBREW\n")
    assert task.evaluator.strategy == "command"
    assert task.evaluator.config == {"command": "make test", "timeout": 60}  # the run's keys and the task's own
    check = f"{task.runtime.image} -lc {images.NEEDS_BASH}\ntest -d /app || exit 1"
    assert (capture / "check").read_text().startswith(check)


def test_a_jsonl_limit_reads_only_the_first_lines(tmp_path, commands, docker):
    lines = [{"instruction": name, "runtime": {"image": f"{name}:1"}} for name in ("a", "b", "c")]
    lines[1]["metadata"] = {}  # named after its line, as a line without the field
    capture = commands(docker=docker)
    tables = _jsonl(tmp_path, *lines, backend="docker")
    tables["evaluator"] = {"strategy": "session_completed"}  # the lines carry no tests for the Harbor evaluator

    tasks = datasets.load(tables, 2)

    assert [task.instruction for task in tasks] == ["a", "b"]
    assert [task.metadata for task in tasks] == [{"task_name": "tasks-1"}, {"task_name": "tasks-2"}]
    assert len((capture / "images").read_text().split()) == 2


def test_a_jsonl_task_is_built_from_its_own_dockerfile_next_to_the_file(tmp_path, commands, docker):
    (tmp_path / "envs" / "parser").mkdir(parents=True)
    (tmp_path / "envs" / "parser" / "Dockerfile").write_text("FROM debian:12\nWORKDIR /work\nCOPY . .\n")
    line = {"instruction": "Fix it.", "runtime": {"dockerfile": "envs/parser/Dockerfile", "workdir": "/work"}}
    capture = commands(docker=docker)
    tables = _jsonl(tmp_path, line, backend="docker")
    tables["evaluator"] = {"strategy": "command", "config": {"command": "make test"}}

    [task] = datasets.load(tables)

    assert task.runtime.image.startswith("minebrew-task/envs-parser:")
    assert (capture / "Dockerfile").read_text().startswith("FROM debian:12\nWORKDIR /work\nCOPY . .\nUSER root\n")
    assert (capture / "context").read_text().split() == ["--file", "-", str(tmp_path / "envs/parser")]


def test_jsonl_dockerfiles_in_folders_of_the_same_name_get_an_image_each(tmp_path, commands, docker):
    for folder in ("repoA/env", "repoB/env", "."):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
        (tmp_path / folder / "Dockerfile").write_text("FROM debian:12\nCOPY . /repo\n")
    spelled = ("repoA/env/Dockerfile", "repoB/../repoA/env/Dockerfile", str(tmp_path / "repoA/env/Dockerfile"))
    written = ("repoB/env/Dockerfile", "Dockerfile", *spelled)
    lines = [{"instruction": "Fix it.", "runtime": {"dockerfile": dockerfile}} for dockerfile in written]
    capture = commands(docker=docker)
    tables = _jsonl(tmp_path, *lines, backend="docker")
    tables["evaluator"] = {"strategy": "session_completed"}

    second, beside, first, *again = [task.runtime.image for task in datasets.load(tables)]

    assert first.startswith("minebrew-task/repoa-env:") and second.startswith("minebrew-task/repob-env:")
    assert first.split(":")[1] == second.split(":")[1]  # the same text: only the folder tells the two apart
    assert again == [first, first]  # one Dockerfile is one image, however a line spells its path
    assert beside.startswith(f"minebrew-task/{images._label(tmp_path.name)}:")  # next to the file: its folder's name
    assert len((capture / "images").read_text().split()) == 3


def test_a_jsonl_dockerfile_task_starts_where_its_dockerfile_leaves_it(tmp_path, commands, docker):
    dockerfiles = {
        "app": "WORKDIR /src\nWORKDIR /app\n",
        "bare": "",
        "variable": "ARG NAME=app\nWORKDIR /srv/$NAME\n",
        "relative": "WORKDIR /srv\nWORKDIR app\n",
    }
    for folder, text in dockerfiles.items():
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "Dockerfile").write_text(f"FROM debian:12\n{text}")
    lines = [
        {"instruction": "Fix it.", "runtime": {"dockerfile": "app/Dockerfile", "workdir": "/src"}},
        *({"instruction": "Fix it.", "runtime": {"dockerfile": f"{folder}/Dockerfile"}} for folder in dockerfiles),
    ]
    commands(docker=docker)
    tables = _jsonl(tmp_path, *lines, backend="docker", workdir="/run")
    tables["evaluator"] = {"strategy": "session_completed"}

    # The line's own, the Dockerfile's last WORKDIR, and with neither the one of [runtime]. A WORKDIR that is no
    # plain path from the root counts as none: only a build knows where it leads.
    assert [task.runtime.workdir for task in datasets.load(tables)] == ["/src", "/app", "/run", "/run", "/run"]


def test_a_harbor_task_whose_dockerfile_names_no_workdir_starts_at_the_root(tmp_path, harbor_task, commands, docker):
    harbor_task(image=None)
    (tmp_path / "data" / "fix__bug" / "environment" / "Dockerfile").write_text("FROM debian:12\n")
    commands(docker=docker)

    [task] = datasets.load(_tables(tmp_path, backend="docker", workdir="/run"))

    assert (task.runtime.workdir, task.runtime.prepare[0].cwd) == ("/", "/")


WHOLE = {"instruction": "Fix it.", "runtime": {"image": "python:3.12"}}
NAMED = {**WHOLE, "metadata": {"task_name": "t-2"}}
# A field of a line that is read as a table, written as something else, and what the launch says of it.
NOT_TABLES = {
    "evaluator": ({"evaluator": "command"}, "evaluator is 'command', not a table"),
    "evaluator.config": ({"evaluator": {"config": "x"}}, "evaluator.config is 'x', not a table"),
    "evaluator.env": ({"evaluator": {"env": "x"}}, "evaluator.env is 'x', not a table"),
    "evaluator.runtime": ({"evaluator": {"runtime": "x"}}, "evaluator.runtime is 'x', not a table"),
    "evaluator.runtime.env": ({"evaluator": {"runtime": {"env": 5}}}, "evaluator.runtime.env is 5, not a table"),
    "runtime.env": ({"runtime": {"image": "a:1", "env": "x"}}, "runtime.env is 'x', not a table"),
    "builder": ({"builder": "per_request"}, "builder is 'per_request', not a table"),
    "agent": ({"agent": "pi"}, "agent is 'pi', not a table or a list of tables"),
    "an agent of a pool": ({"agent": [{}, "pi"]}, r"agent is \[{}, 'pi'\], not a table or a list of tables"),
}


@pytest.mark.parametrize(
    "lines,message",
    [
        ([], "No tasks in"),
        ([{"instruction": "Fix it.", "runtime": {"workdir": "/app"}}], "Task 1 of .* needs runtime.image"),
        ([{"instruction": "Fix it.", "runtime": {"dockerfile": "envs/none/Dockerfile"}}], "no Dockerfile at"),
        *(
            ([WHOLE, {"instruction": "Fix it.", "runtime": runtime}], "Task 2 of .* needs runtime.image, the name of")
            for runtime in ("python:3.12", None, {"image": 5}, {"dockerfile": 5})
        ),
    ],
)
def test_an_unusable_jsonl_file_is_rejected(tmp_path, lines, message):
    with pytest.raises(SystemExit, match=message):
        datasets.load(_jsonl(tmp_path, *lines, backend="docker"))


def test_a_jsonl_file_that_is_not_text_is_rejected(tmp_path):
    tables = _jsonl(tmp_path, backend="docker")
    (tmp_path / "tasks.jsonl").write_bytes(b"\x1f\x8b\x08\x00")  # as a gzip file starts

    with pytest.raises(SystemExit, match=rf"^{tmp_path}/tasks.jsonl is not a text file of JSON lines\. "):
        datasets.load(tables)


@pytest.mark.parametrize("line", ['{"instruction": "Fix it.",', '["Fix it."]'], ids=["half an object", "a list"])
def test_a_jsonl_line_that_is_not_one_whole_object_is_named(tmp_path, line):
    tables = _jsonl(tmp_path, backend="docker")
    (tmp_path / "tasks.jsonl").write_text(f'{{"instruction": "a", "runtime": {{"image": "a:1"}}}}\n\n{line}\n')

    with pytest.raises(SystemExit, match=rf"^Line 3 of {tmp_path}/tasks.jsonl is not a JSON object\. Write each task"):
        datasets.load(tables)


@pytest.mark.parametrize(
    "lines,message",
    [
        ([WHOLE, WHOLE, {**WHOLE, "level": "hard"}], "Task tasks-3: level: Extra inputs are not permitted$"),
        ([{"runtime": {"image": "a:1"}, "metadata": {"task_name": "parser-17"}}], "Task parser-17: instruction: "),
        ([WHOLE, {**WHOLE, "builder": {}, "metadata": {"n": 2}}], "Task 2: builder.strategy: Field required$"),
        ([{**WHOLE, "metadata": "abc"}], "Task 1: metadata: Input should be a valid dictionary$"),
        ([{**WHOLE, "agent": {"harness": "pi", "envv": {}}}], "Task tasks-1: agent.envv: Extra inputs are not"),
        ([{**WHOLE, "agent": []}], "Task tasks-1: agent: List should have at least 1 item after validation, not 0$"),
        *(([WHOLE, {**NAMED, **field}], f"Task t-2: {said}$") for field, said in NOT_TABLES.values()),
    ],
    ids=[
        "named after its line",
        "its own name",
        "no name",
        "metadata that holds no name",
        "inside its agent",
        "a pool of no agents",
        *(f"{name} is not a table" for name in NOT_TABLES),
    ],
)
def test_a_task_with_a_wrong_field_is_named(tmp_path, commands, docker, lines, message):
    commands(docker=docker)

    with pytest.raises(SystemExit, match=f"^{message}") as refusal:
        datasets.load(_jsonl(tmp_path, *lines, backend="docker"))
    assert "\n" not in str(refusal.value)


SEPARATE = """artifacts = ["/app/out", { source = "/app/site", exclude = ["node_modules"] }]
[environment]
cpus = 2
[verifier]
timeout_sec = 900
[verifier.environment]
network_mode = "no-network"
memory_mb = 4096
[[verifier.collect]]
command = "make patch"
timeout_sec = 30
"""


def test_a_separate_verifier_gets_its_own_image_and_no_internet(tmp_path, harbor_task, commands, docker):
    harbor_task(image=None)
    folder = tmp_path / "data" / "fix__bug"
    (folder / "task.toml").write_text(SEPARATE)
    (folder / "tests" / "Dockerfile").write_text("FROM python:3.13-slim\nWORKDIR /grade\nCOPY . /tests/\n")
    capture = commands(docker=docker, apptainer=APPTAINER)

    [task] = datasets.load(_tables(tmp_path, backend="apptainer", network="ptp", image_dir=str(tmp_path / "sif")))

    grader = task.evaluator.runtime
    assert task.evaluator.refresh_runtime
    assert Path(grader.image).name.startswith("fix--bug-verifier-") and grader.image != task.runtime.image
    # Built last, as the task ships it: no agent in it, and tests/ is its build context.
    assert (capture / "Dockerfile").read_text() == "FROM python:3.13-slim\nWORKDIR /grade\nCOPY . /tests/\n"
    assert (capture / "context").read_text().split()[-1] == str(folder / "tests")
    assert (capture / "check").read_text() == f"{images.NEEDS_BASH}\ntest -d /grade"
    assert (grader.backend, grader.workdir, grader.memory_mb, grader.prepare) == ("apptainer", "/grade", 4096, [])
    assert (grader.network, grader.allow_internet) == (None, False)
    assert (task.runtime.network, task.runtime.allow_internet, task.runtime.cpus) == ("ptp", True, 2)
    assert task.evaluator.config == {
        "tests_dir": str(folder / "tests"),
        "verifier_timeout": 900.0,
        "collect": [{"command": "make patch", "timeout_sec": 30}],
        "artifacts": [{"source": "/app/out"}, {"source": "/app/site", "exclude": ["node_modules"]}],
        "upload_tests": False,
    }


def test_a_separate_verifier_without_an_image_is_a_fresh_copy_of_the_agents(tmp_path, harbor_task, commands, docker):
    harbor_task(image=None)
    (tmp_path / "data" / "fix__bug" / "task.toml").write_text(
        '[verifier]\nenvironment_mode = "separate"\nnetwork_mode = "no-network"\n'
    )
    capture = commands(docker=docker)

    [task] = datasets.load(_tables(tmp_path, backend="docker", network="bridge"))

    grader = task.evaluator.runtime
    assert (grader.image, grader.workdir) == (task.runtime.image, "/app")
    assert (grader.network, grader.allow_internet, task.runtime.network) == (None, False, "bridge")
    assert grader.prepare == [] and task.evaluator.config["upload_tests"] is True
    assert len((capture / "images").read_text().split()) == 1


def test_a_folder_whose_tasks_all_run_several_containers_says_so(tmp_path, harbor_task):
    for name in ("a_task", "b_task"):
        harbor_task(name)
        (tmp_path / "data" / name / "environment" / "docker-compose.yaml").write_text("services: {}\n")

    with pytest.raises(SystemExit, match=f"^Every Harbor task under {tmp_path}/data runs more than one container, so"):
        datasets.plan(_tables(tmp_path, backend="docker"))


def test_a_task_of_several_containers_is_left_out(tmp_path, capsys, harbor_task, commands, docker):
    for name in ("a_task", "b_task"):
        harbor_task(name)
    (tmp_path / "data" / "a_task" / "environment" / "docker-compose.yaml").write_text("services: {}\n")
    commands(docker=docker)

    [task] = datasets.load(_tables(tmp_path, backend="docker"), limit=1)  # the limit counts the tasks that can run

    assert task.metadata["task_name"] == "b_task"
    assert "[tasks] 1 left out, each runs more than one container: a_task" in capsys.readouterr().out


def test_the_tables_of_the_run_are_joined_with_those_of_a_task(tmp_path, harbor_task, commands, docker):
    for name in ("a_task", "b_task"):
        harbor_task(name, image=None)
    with open(tmp_path / "data" / "b_task" / "task.toml", "a") as task:
        task.write('[verifier.env]\nSEED = "7"\n')
    commands(docker=docker)
    tables = _tables(tmp_path, backend="docker", prepare=[{"type": "exec", "command": "ulimit -c 0"}])
    tables["evaluator"] = {"strategy": "harbor", "env": {"CI": "1", "SEED": "1"}}

    first, second = datasets.load(tables)

    # Key by key, the task's value over the run's. A task that sets none keeps the run's.
    assert (first.evaluator.env, second.evaluator.env) == ({"CI": "1", "SEED": "1"}, {"CI": "1", "SEED": "7"})
    # The run's steps, then the task's own, then the agent's install.
    assert [step.command for step in first.runtime.prepare[:2]] == ["ulimit -c 0", "make seed"]
    assert len(first.runtime.prepare) == 3

    grader = {"prepare": [{"type": "exec", "command": "make grader"}]}
    line = {"instruction": "Fix it.", "runtime": {"image": "python:3.12"}, "evaluator": {"runtime": grader}}
    tables = {**_jsonl(tmp_path, line, **tables["runtime"]), "evaluator": {"strategy": "session_completed"}}
    [graded] = datasets.load(tables)
    # The same in a verifier's container of its own.
    assert [step.command for step in graded.evaluator.runtime.prepare] == ["ulimit -c 0", "make grader"]


READER = """from minebrew.datasets import Environment


def read(dataset, limit=None):
    return [
        ({"instruction": f"Fix {name}.", "metadata": {"task_name": name}}, Environment.published(f"python:{name}"))
        for name in dataset["names"][:limit]
    ]
"""


def test_a_dataset_is_read_by_a_function_in_a_file_of_yours(tmp_path, monkeypatch, commands, docker):
    (tmp_path / "mine.py").write_text(READER)
    capture = commands(docker=docker)
    monkeypatch.chdir(tmp_path)
    tables = {
        **TABLES,
        "dataset": {"format": "mine.py:read", "names": ["a", "b", "c"]},
        "runtime": {"backend": "docker"},
        "evaluator": {"strategy": "session_completed"},
    }

    tasks = datasets.load(tables, 2)

    assert [task.instruction for task in tasks] == ["Fix a.", "Fix b."]
    assert all(task.runtime.image.startswith("minebrew-task/python:") for task in tasks)
    assert len((capture / "images").read_text().split()) == 2


DEF = "from minebrew.datasets import Environment\n\n\ndef read(dataset, limit=None):\n    "
PAIR = '({"instruction": "a", "metadata": {"task_name": "a"}}, Environment.published("python:3"))'
NO_PAIRS = " {reader} must return one (task, Environment) pair per task, the task a dict"
# A reader file, and what the launch says of it after "[dataset] format".
BROKEN_READERS = {
    "it raises": (DEF + "raise RuntimeError('no bucket\\nTry again.')", " {reader}: RuntimeError: no bucket"),
    "a generator that raises": (DEF + f"yield {PAIR}\n    raise KeyError('row 2')", " {reader}: KeyError: 'row 2'"),
    "its file does not load": (
        "raise OSError('no bucket\\nTry again.')",
        ": Cannot load dataset format '{reader}': OSError: no bucket",
    ),
    "a class": ("class read:\n    def __init__(self, *given): ...", NO_PAIRS),
    "it returns None": (DEF + "return None", NO_PAIRS),
    "it returns no tasks": (DEF + "return []", " {reader} returned no tasks"),
    "a task of one field alone": (DEF + 'return [{"instruction": "a"}]', NO_PAIRS),
    "a task of two fields alone": (DEF + 'return [{"instruction": "a", "metadata": {"task_name": "a"}}]', NO_PAIRS),
    "a task that is no dict": (DEF + 'return [("a", Environment.published("python:3"))]', NO_PAIRS),
    "a task with no environment beside it": (DEF + 'return [({"instruction": "a"},)]', NO_PAIRS),
}


@pytest.mark.parametrize("source,said", BROKEN_READERS.values(), ids=BROKEN_READERS)
def test_a_reader_of_yours_that_fails_stops_the_launch_in_one_line(tmp_path, source, said):
    (tmp_path / "mine.py").write_text(source + "\n")
    reader = f"{tmp_path}/mine.py:read"

    with pytest.raises(SystemExit) as refusal:
        datasets.plan({**TABLES, "dataset": {"format": reader}, "runtime": {"backend": "docker"}})
    assert str(refusal.value) == "[dataset] format" + said.format(reader=reader)


def test_a_reader_may_return_rows_that_are_only_indexed(tmp_path, commands, docker):
    rows = f"class Rows:\n    def __getitem__(self, index):\n        return [{PAIR}][index]\n\n\n"  # no __iter__
    (tmp_path / "mine.py").write_text(DEF.replace("def read", rows + "def read") + "return Rows()\n")
    commands(docker=docker)
    tables = {**TABLES, "dataset": {"format": f"{tmp_path}/mine.py:read"}, "runtime": {"backend": "docker"}}

    [(task, _)], _ = datasets.plan({**tables, "evaluator": {"strategy": "session_completed"}})
    assert task.metadata == {"task_name": "a"}


def test_a_runtime_of_a_reader_that_is_not_a_table_is_named(tmp_path, commands, docker):
    task = '{"instruction": "a", "runtime": "x", "metadata": {"task_name": "a"}}'
    (tmp_path / "mine.py").write_text(DEF + f'return [({task}, Environment.published("python:3"))]\n')
    commands(docker=docker)

    with pytest.raises(SystemExit, match="^Task a: runtime is 'x', not a table$"):
        datasets.plan({**TABLES, "dataset": {"format": f"{tmp_path}/mine.py:read"}, "runtime": {"backend": "docker"}})


def test_a_backend_file_that_does_not_load_is_named_in_one_line(tmp_path, harbor_task):
    harbor_task()
    (tmp_path / "sandbox.py").write_text("raise OSError('no bucket\\nTry again.')\n")
    backend = f"{tmp_path}/sandbox.py:Mine"

    with pytest.raises(SystemExit) as refusal:
        datasets.plan(_tables(tmp_path, backend=backend))
    assert str(refusal.value) == f"[runtime] backend: Cannot load runtime backend '{backend}': OSError: no bucket"


def test_a_backend_of_your_own_brings_its_images(tmp_path, monkeypatch):
    (tmp_path / "sandbox.py").write_text("from minebrew.runtime import BaseRuntime\nclass Mine(BaseRuntime): ...\n")
    (tmp_path / "Dockerfile").write_text("FROM debian:12\n")
    monkeypatch.setenv("PATH", str(tmp_path))  # no docker and no apptainer: nothing can be built
    backend = f"{tmp_path}/sandbox.py:Mine"

    def tables(*lines: dict) -> dict:
        return {**_jsonl(tmp_path, *lines, backend=backend), "evaluator": {"strategy": "session_completed"}}

    named = tables(
        {"instruction": "a", "runtime": {"image": "template-a"}, "evaluator": {"runtime": {}}},
        {
            "instruction": "b",
            "runtime": {"image": "template-b", "workdir": "/repo"},
            "evaluator": {"runtime": {"image": "grader"}},
        },
    )
    planned, store = datasets.plan(named)
    first, second = datasets.load(named)

    assert store is None and [built for _, built in planned] == [[], []]  # the doctor counts 0 images to build
    assert [(task.runtime.backend, task.runtime.image) for task in (first, second)] == [
        (backend, "template-a"),
        (backend, "template-b"),
    ]
    # A verifier's container starts from the image it names, else from the agent's.
    assert [task.evaluator.runtime.image for task in (first, second)] == ["template-a", "grader"]
    [install] = first.runtime.prepare  # the image may lack the agent: the session installs it as it starts
    assert install.command.startswith("unset LD_PRELOAD\nP=/opt/minebrew/pi-")
    with pytest.raises(SystemExit, match=r"^Task tasks-1: no runtime.image\. The backend '.*sandbox.py:Mine' brings"):
        datasets.plan(tables({"instruction": "c", "runtime": {"dockerfile": "Dockerfile"}}))


def test_an_image_without_bash_fails_its_check(tmp_path, capsys, harbor_task, commands, docker):
    harbor_task(image=None)
    (tmp_path / "data" / "fix__bug" / "environment" / "Dockerfile").write_text("FROM alpine:3\n")
    # The check runs here, with the commands the file `path` names standing in for those of the image.
    checked = docker.replace("run) ", 'run) PATH=$(cat path) /bin/sh -c "$9" || exit 1; ')
    capture = commands(docker=checked)
    shell = {"harness": "shell", "custom_shell": {"command": "true"}}  # nothing to install
    tables = {**_tables(tmp_path, backend="docker"), "agent": shell}

    (capture / "path").write_text(str(tmp_path / "bin"))  # only the fake docker is there
    with pytest.raises(SystemExit, match="No task image could be built"):
        datasets.load(tables)
    assert "failed its check\nNo bash in the image. MineBrew runs every command with bash." in capsys.readouterr().out

    (capture / "path").write_text("/usr/bin:/bin")
    (capture / "images").unlink()  # the fake store keeps what it built, checked or not
    [task] = datasets.load(tables)
    assert (capture / "check").exists()
    # The check is no part of what names the image.
    source = f"FROM alpine:3{images.RUNTIME_LAYER}"
    assert task.runtime.image == f"minebrew-task/fix--bug:{hashlib.sha256(source.encode()).hexdigest()[:8]}"


USES_A_VARIABLE = """import os

print(os.environ["MADE_BY"], file=open("made", "w"))
"""
SCRIPT = """import sys
from pathlib import Path

Path("made").write_text("by the script")
Path("left on stdin").write_text(sys.stdin.read())
"""
AGENT_LAYER = "mkdir -p opt && echo agent > opt/agent || exit 1\ntest -f opt/agent\n"
# The shapes of heredoc RUN that real task Dockerfiles have, the agent layer of every image, what must not differ
# when one of them fails, and two shapes that no dataset seen so far has.
HEREDOC_RUNS = {
    "one command": ("{python} - ", SCRIPT),
    "a variable for the command": ('MADE_BY="$HOME" {python} - ', USES_A_VARIABLE),
    "commands before it": ("mkdir -p out && cd out && {python} - ", SCRIPT),
    "a command before it that reads": ("cat > drained && {python} - ", SCRIPT),
    "commands over several lines": ("mkdir -p out \\\n    && echo hi > out/said \\\n    && {python} - ", SCRIPT),
    "no command": ("", AGENT_LAYER),
    "a script that fails": ("mkdir -p out && {python} - ", "raise SystemExit(3)\n"),
    "a shell script that fails": ("", "echo one > one\nexit 7\n"),
    "a command before it that fails": ("false && {python} - ", SCRIPT),
    "commands in a subshell": ("(mkdir -p out && cd out && {python} -) ", SCRIPT),
    "the heredoc on a line of its own": ("cat > copied \\\n", SCRIPT),
}


@pytest.mark.parametrize("reader,script", HEREDOC_RUNS.values(), ids=HEREDOC_RUNS)
def test_buildah_runs_a_heredoc_as_docker_does(tmp_path, reader, script):
    """The rewrite under sh leaves the files and the exit status that the original leaves under bash."""
    reader = reader.format(python=sys.executable)
    original = f"{reader}<<'PY'\n{script}PY\n"

    def run(shell: str, text: str) -> tuple[int, dict[str, str]]:
        folder = tmp_path / shell
        folder.mkdir()
        status = subprocess.run([shell, "-c", text], cwd=folder, stdin=subprocess.DEVNULL, check=False).returncode
        files = (file for file in folder.rglob("*") if file.is_file())
        return status, {str(file.relative_to(folder)): file.read_text() for file in files}

    rewritten = images._for_buildah(f"RUN {original}")

    assert rewritten.startswith("RUN echo ") and "<<" not in rewritten  # buildah 1.33 knows no heredoc
    # Docker runs a heredoc with no command as a script of the shell.
    assert run("sh", rewritten.removeprefix("RUN ")) == run("bash", original if reader else script)


def _spec(**fields) -> TaskSpec:
    spec = {"instruction": "Fix it.", "runtime": {"image": "fake"}, "evaluator": {"strategy": "session_completed"}}
    return TaskSpec.model_validate({**spec, "agent": TABLES["agent"], **fields})


@pytest.mark.parametrize(
    "metadata,message",
    [
        ([{"task_name": "a"}, {}], "Task 2 has no metadata. "),
        ([{"source": "mine"}, {"task_name": "b"}, {"source": "mine"}], "Tasks 1 and 3 have the same metadata. "),
        ([{"task_name": "a", "n": 1}, {"n": 1, "task_name": "a"}], "Tasks 1 and 2 have the same metadata. "),
    ],
    ids=["none", "of an earlier task", "in another order"],
)
def test_tasks_that_their_saved_sessions_cannot_tell_apart_are_refused(metadata, message):
    with pytest.raises(SystemExit, match=f"^{message}"):
        datasets.check([_spec(metadata=one) for one in metadata])


def test_every_agent_table_of_a_task_file_is_built_at_launch():
    good = _spec(metadata={"task_name": "a"}, agent={"harness": "pi", "model_name": "openai/policy"})
    bad = _spec(metadata={"task_name": "b"}, agent={"harness": "pi", "model_name": "policy"})

    with pytest.raises(SystemExit, match="^Task b: pi .*model_name"):
        datasets.check([good, bad])


def test_tasks_with_metadata_of_their_own_pass_the_check():
    datasets.check([_spec(metadata={"task_name": "a"}), _spec(metadata={"task_name": "b"}), _spec(metadata={"n": 3})])


JUDGE = """from pydantic import BaseModel

from minebrew.trajectory import BaseTrajectoryEvaluator


class Settings(BaseModel):
    key: str


class Judge(BaseTrajectoryEvaluator):
    def __init__(self, **settings):
        Settings(**settings)
        raise RuntimeError("no judge key\\nSet JUDGE_KEY.")

    async def evaluate(self, trajectory, context): ...
"""
AGENT = """import os

from minebrew.harness import BaseHarness


class Mine(BaseHarness):
    def __init__(self, spec):
        self.key = os.environ["NO_SUCH_AGENT_KEY"]

    def run_steps(self, instruction): ...
"""


def test_whatever_an_extension_raises_stops_the_launch_in_one_line(tmp_path, harbor_task, commands, docker):
    (tmp_path / "judge.py").write_text(JUDGE)
    (tmp_path / "agent.py").write_text(AGENT)
    judge, agent = {"strategy": f"{tmp_path}/judge.py:Judge"}, {"harness": f"{tmp_path}/agent.py:Mine"}

    with pytest.raises(SystemExit, match="^Task 1: RuntimeError: no judge key$"):  # tasks are counted from 1
        datasets.check([_spec(metadata={"source": "mine"}, evaluator={**judge, "config": {"key": "k"}})])
    # A pydantic error of the extension's own is not spelled out as fields of the task.
    with pytest.raises(SystemExit, match="^Task 1: 1 validation error for Settings$"):
        datasets.check([_spec(metadata={"source": "mine"}, evaluator=judge)])
    with pytest.raises(SystemExit, match="^Task a: KeyError: 'NO_SUCH_AGENT_KEY'$"):
        datasets.check([_spec(metadata={"task_name": "a"}, agent=agent)])
    harbor_task()
    commands(docker=docker)
    with pytest.raises(SystemExit, match="^Task fix__bug: KeyError: 'NO_SUCH_AGENT_KEY'$"):  # as images are named
        datasets.plan({**_tables(tmp_path, backend="docker"), "agent": agent})
