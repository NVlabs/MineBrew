from __future__ import annotations

import copy
import json
import subprocess
import sys
from types import ModuleType, SimpleNamespace

import pytest

from minebrew import cli, doctor

WORKSTATION = {
    "system": {
        "os": "Linux",
        "arch": "x86_64",
        "cpus": 64,
        "memory_gb": 512,
        "container": True,
        "slurm": False,
        "slurm_job": False,
        "slurm_job_nodes": 1,
        "cuda_visible_devices": None,
    },
    "gpus": [
        {"index": index, "name": "NVIDIA H100", "memory_gb": 80, "driver": "580.65.06", "compute_capability": 9.0}
        for index in range(8)
    ],
    "docker": {"client": True, "daemon": "28.0.1", "nvidia_runtime": True},
    "apptainer": "1.4.5",
    "enroot": False,
    "buildah": True,
    "limits": {"open_files": 65536, "inotify_instances": 8192, "cgroup_memory_delegated": True, "cap_sys_admin": True},
    "free_gb": {".": 900},
    "stack": {package: "1.0" for package in doctor.STACK},
}
# A machine before anything is installed: no container, no MineBrew.
HOST = {"system__container": False, "stack": dict.fromkeys(doctor.STACK)}


def _facts(**changes) -> dict:
    """The workstation with some facts changed: ``limits__open_files=1024`` sets ``facts["limits"]["open_files"]``."""
    facts = copy.deepcopy(WORKSTATION)
    for path, value in changes.items():
        *tables, key = path.split("__")
        table = facts
        for name in tables:
            table = table[name]
        table[key] = value
    return facts


def _found(**changes) -> dict[str, dict]:
    return {finding["name"]: finding for finding in doctor.check(_facts(**changes))}


def test_a_workstation_that_has_everything_passes() -> None:
    assert {finding["level"] for finding in _found().values()} == {"ok"}


@pytest.mark.parametrize(
    ("change", "name", "level"),
    [
        ({"gpus": []}, "gpu", "fail"),
        ({"gpus": WORKSTATION["gpus"][:1]}, "gpu", "warn"),  # enough for a rollout
        ({"system__arch": "aarch64"}, "cpu", "fail"),
        ({"limits__open_files": 1024}, "open files", "fail"),
        ({"limits__inotify_instances": 128}, "inotify instances", "warn"),
        ({"limits__cgroup_memory_delegated": False}, "task memory limits", "warn"),
        ({"limits__cap_sys_admin": False}, "apptainer", "warn"),
        ({"docker__daemon": None, "apptainer": None}, "docker", "fail"),
        ({"docker__daemon": None}, "docker", "warn"),  # under Slurm task images are built with buildah
        ({"apptainer": None}, "apptainer", "warn"),
        ({"free_gb": {".": 50}}, "disk .", "warn"),
        ({"free_gb": {".": 900, "/big/disk": None}}, "disk /big/disk", "warn"),
        ({"stack": {**WORKSTATION["stack"], "vllm": None}}, "stack", "fail"),
        ({**HOST, "docker__nvidia_runtime": False}, "docker gpu runtime", "fail"),
    ],
)
def test_what_a_run_would_miss_is_found_with_its_fix(change, name, level) -> None:
    found = _found(**change)

    assert found[name]["level"] == level
    assert all(finding["fix"] for finding in found.values() if finding["level"] != "ok")


def test_an_old_driver_and_an_older_gpu_are_warnings() -> None:
    a100 = [{**gpu, "driver": "570.10", "compute_capability": 8.0} for gpu in WORKSTATION["gpus"]]

    found = _found(gpus=a100)

    assert [found[name]["level"] for name in ("driver", "gpu architecture", "gpu")] == ["warn", "warn", "ok"]
    # What the image does and how to see whether it took; whether it works is not promised.
    assert "compat library" in found["driver"]["fix"] and "torch.cuda.is_available()" in found["driver"]["fix"]


def test_without_cap_sys_admin_apptainer_cannot_start_and_with_it_only_the_memory_cap_is_in_doubt() -> None:
    unprivileged = _found(limits__cap_sys_admin=False, limits__cgroup_memory_delegated=False)
    undelegated = _found(limits__cgroup_memory_delegated=False)

    assert "cannot start a sandbox" in unprivileged["apptainer"]["detail"] and "task memory limits" not in unprivileged
    assert all(way in unprivileged["apptainer"]["fix"] for way in ("--privileged", 'backend = "docker"'))
    assert undelegated["apptainer"]["level"] == "ok"
    # Apptainer is passed --memory all the same, so no sandbox runs without the cap.
    assert "a sandbox gets it or fails to start" in undelegated["task memory limits"]["fix"]
    assert "without a memory cap" not in undelegated["task memory limits"]["fix"]
    assert "--privileged" not in undelegated["task memory limits"]["fix"]


def test_in_a_slurm_job_a_finding_says_what_holds_in_a_job() -> None:
    unprivileged = _found(system__slurm_job=True, limits__cap_sys_admin=False)["apptainer"]
    undelegated = _found(system__slurm_job=True, limits__cgroup_memory_delegated=False)["task memory limits"]

    # A job is not started with --privileged, and its nodes run no Docker daemon to turn to.
    assert unprivileged["level"] == "warn" and "cannot start a sandbox" in unprivileged["detail"]
    assert "--privileged" not in unprivileged["fix"] and 'backend = "docker"' not in unprivileged["fix"]
    assert "the first job of docs/slurm.md shows whether sandboxes start" in unprivileged["fix"]
    # The runtime passes no --memory there.
    assert undelegated["fix"].startswith("In a Slurm job a sandbox runs without a memory cap.")


def test_a_slurm_login_node_is_told_where_the_check_belongs() -> None:
    found = _found(**HOST, system__slurm=True, gpus=[], docker__daemon=None)

    assert found["gpu"]["level"] == "fail" and "docker" not in found
    assert "login node" in found["gpu"]["fix"] and "compute node, inside the image" in found["gpu"]["fix"]
    # A machine with sbatch that has GPUs, or Docker, is not one.
    assert _found(**HOST, system__slurm=True, docker__daemon=None)["gpu"]["level"] == "ok"
    assert "login node" not in _found(**HOST, system__slurm=True, gpus=[])["gpu"]["fix"]


def test_gpus_that_cuda_visible_devices_hides_are_not_blamed_on_the_driver() -> None:
    gpu = _found(gpus=[], system__cuda_visible_devices="")["gpu"]

    assert (gpu["level"], gpu["detail"]) == ("fail", "none with CUDA_VISIBLE_DEVICES=''")
    assert gpu["fix"] == "Unset it, or set it to indices that nvidia-smi lists."


def test_the_open_file_limit_of_a_host_shell_is_not_judged() -> None:
    assert "open files" not in _found(**HOST, limits__open_files=1024)


@pytest.mark.parametrize(
    ("client", "detail", "fix"),
    [(True, "no daemon reachable", "Start Docker"), (False, "not installed", "Install Docker")],
)
def test_docker_without_a_daemon_and_no_docker_get_different_fixes(client, detail, fix) -> None:
    docker = _found(**HOST, docker__client=client, docker__daemon=None)["docker"]

    assert (docker["level"], docker["detail"]) == ("fail", detail) and docker["fix"].startswith(fix)


def test_the_fixes_name_what_makes_the_check_pass() -> None:
    runtime = _found(**HOST, docker__nvidia_runtime=False)["docker gpu runtime"]["fix"]
    one_gpu = _found(gpus=WORKSTATION["gpus"][:1])["gpu"]["fix"]

    assert "nvidia-ctk runtime configure --runtime=docker" in runtime
    assert "a task image about half a GB" in _found(free_gb={".": 50})["disk ."]["fix"]
    assert "about six times the model's weights" in _found(free_gb={".": 50})["disk ."]["fix"]
    assert one_gpu.startswith("Enough for `mbrew rollout`. Training needs at least two GPUs")


def test_this_machine_can_be_probed_and_judged() -> None:
    facts = doctor.probe(["."])

    findings = doctor.check(json.loads(json.dumps(facts)))

    assert {"system", "gpus", "docker", "limits", "free_gb", "stack"} <= set(facts)
    assert facts["system"]["slurm_job_nodes"] >= 1 and isinstance(facts["limits"]["cap_sys_admin"], bool)
    assert findings and all(finding["level"] in doctor.MARKS for finding in findings)


@pytest.mark.parametrize(("effective", "held"), [("000001ffffdfffff", False), ("0000000000200000", True)])
def test_cap_sys_admin_is_read_from_the_effective_capabilities(monkeypatch, effective, held) -> None:
    read = doctor._read
    status = f"Name:\tpython\nCapPrm:\t000001ffffffffff\nCapEff:\t{effective}\nCapBnd:\t000001ffffffffff"
    monkeypatch.setattr(doctor, "_read", lambda path: status if path == "/proc/self/status" else read(path))

    assert doctor.probe()["limits"]["cap_sys_admin"] is held


@pytest.mark.parametrize(
    ("visible", "indices"),
    [
        (None, [0, 1, 2, 3]),
        ("0,2", [0, 2]),
        ("3", [3]),
        ("0,1,", [0, 1]),
        ("GPU-8f6a,GPU-11c2", [0, 1, 2, 3]),
        # The values that hide every GPU.
        ("", []),
        ("-1", []),
        ("NoDevFiles", []),
    ],
)
def test_gpus_are_counted_as_a_run_would_see_them(monkeypatch, visible, indices) -> None:
    listing = "\n".join(f"{index}, NVIDIA H100, 81559, 580.65.06, 9.0" for index in range(4))
    monkeypatch.setattr(doctor, "_run", lambda *command: listing)
    if visible is None:
        monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    else:
        monkeypatch.setenv("CUDA_VISIBLE_DEVICES", visible)

    assert [gpu["index"] for gpu in doctor._gpus()] == indices


def test_a_slurm_job_and_its_nodes_are_facts(monkeypatch) -> None:
    monkeypatch.delenv("SLURM_JOB_ID", raising=False)
    outside = doctor.probe()["system"]["slurm_job"]
    monkeypatch.setenv("SLURM_JOB_ID", "7")
    monkeypatch.setenv("SLURM_JOB_NUM_NODES", "32")
    system = doctor.probe()["system"]

    assert outside is False and (system["slurm_job"], system["slurm_job_nodes"]) == (True, 32)


def test_buildah_is_a_fact_when_it_is_in_path(tmp_path, monkeypatch) -> None:
    found = doctor.probe()["buildah"]  # the one of the tests, which only fails when run
    monkeypatch.setenv("PATH", str(tmp_path))

    assert found is True and doctor.probe()["buildah"] is False


def test_a_path_that_is_not_there_is_said_so_and_no_other_disk_is_reported(tmp_path) -> None:
    missing = str(tmp_path / "big" / "disk")

    command = [sys.executable, "-I", "-S", doctor.__file__, "--json", "--path", missing]  # as before an install
    done = subprocess.run(command, capture_output=True, text=True)
    report = json.loads(done.stdout)
    [finding] = [check for check in report["checks"] if check["name"] == f"disk {missing}"]

    assert report["facts"]["free_gb"][missing] is None
    assert (finding["level"], finding["detail"]) == ("warn", "no such folder")
    assert done.returncode == any(check["level"] == "fail" for check in report["checks"])


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--harness", "h.toml", "--data", "d.toml"], "a run is checked with all three files"),
        (["--rollout.batch_size", "4"], "unrecognized arguments: --rollout.batch_size 4"),
        (["--out", "runs/x"], "a run is checked with all three files"),
        (["--nodes", "2"], "a run is checked with all three files"),
    ],
)
def test_a_run_is_checked_with_three_files_or_not_at_all(capsys, arguments, message) -> None:
    with pytest.raises(SystemExit):
        doctor.main(arguments)

    assert message in capsys.readouterr().err


def test_the_help_shows_what_each_file_holds_and_how_a_rollout_is_checked(capsys) -> None:
    with pytest.raises(SystemExit) as stop:
        doctor.main(["--help"])
    text = capsys.readouterr().out

    assert stop.value.code == 0 and "--rollout.only" in text
    assert "[--nodes N]" in text and "--recipe ... --nodes 32\n" in text and "the nodes the run will have" in text
    assert list(doctor.FILES) == ["harness", "data", "recipe"]
    assert all(content in text for content in doctor.FILES.values())


MODEL = """
[actor]
model_name_or_path = "org/model"
loss_mode = "ppo"  # steps are counted in samples of train.batch_size, as RECIPE sets it
num_gpus_per_node = 4

[vllm]
num_engines = 4
tool_call_parser = "qwen3_coder"
reasoning_parser = "qwen3"
"""
HARNESS = """
[agent]
harness = "pi"
model_name = "openai/policy"

[runtime]
backend = "apptainer"
image_dir = "{root}/sif"
memory_mb = 4096
"""
DATA = """
[dataset]
format = "harbor"
path = "{root}/data"

[evaluator]
strategy = "harbor"
"""
RECIPE = """
[rollout]
vllm_generate_batch_size = 8
n_samples_per_task = 16

[train]
batch_size = 16  # the 16 sessions of the one task make a step

[algo.kl]
init_coef = 0.0  # no reference model, which would take GPUs of its own
"""
TASK = {
    "instruction": "Fix the bug.",
    "runtime": {"image": "debian:12"},
    "agent": {"harness": "pi", "model_name": "openai/policy"},
    "evaluator": {"strategy": "session_completed"},
    "metadata": {"task_name": "bug-17"},
}


# Sandboxes of 32 GB. The one task runs eight times over, so all eight task groups are up at once.
GB_32 = ["--runtime.memory_mb", "32768", "--train.num_episodes", "8"]


@pytest.fixture
def run(tmp_path, monkeypatch, harbor_task, commands, docker):
    """Check a run of one Harbor task on the workstation above; ``run(*overrides)`` gives each finding by name.

    ``data=`` is another data file, ``nodes=`` what ``--nodes`` gives, and any other keyword changes a fact, as in
    ``_facts``.
    """
    harbor_task()
    capture = commands(docker=docker, apptainer="exit 1")
    monkeypatch.setenv("HOME", str(tmp_path))  # where ~ and the default Hugging Face cache lead
    for name in ("HF_HOME", "HF_HUB_CACHE", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        monkeypatch.delenv(name, raising=False)
    # The parsers of the vLLM that is installed take 15 seconds to list.
    monkeypatch.setitem(sys.modules, "vllm", ModuleType("vllm"))
    for module, manager, names in (
        ("vllm.tool_parsers", "ToolParserManager", ["hermes", "qwen3_coder"]),
        ("vllm.reasoning", "ReasoningParserManager", ["qwen3"]),
    ):
        listing = SimpleNamespace(list_registered=lambda names=names: names)
        monkeypatch.setitem(sys.modules, module, SimpleNamespace(**{manager: listing}))

    def check(*overrides: str, data: str = DATA, nodes: int | None = None, **changes) -> dict[str, dict]:
        check.files = []
        for name, text in {"harness": HARNESS, "data": data, "recipe": MODEL + RECIPE}.items():
            check.files.append(str(tmp_path / f"{name}.toml"))
            (tmp_path / f"{name}.toml").write_text(text.format(root=tmp_path))
        check.arguments = [word for name, file in zip(doctor.FILES, check.files) for word in (f"--{name}", file)]
        check.facts = _facts(**changes)
        found = doctor.check_run(check.facts, check.files, list(overrides), nodes)
        findings = {finding["name"]: finding for finding in found}
        assert not list(capture.iterdir()) and not (tmp_path / "sif").exists()  # nothing is built
        assert all(finding["fix"] for finding in findings.values() if finding["level"] != "ok")
        return findings

    return check


def test_a_run_that_fits_the_machine_passes_and_builds_nothing(run, tmp_path) -> None:
    findings = run()

    assert {finding["level"] for finding in findings.values()} == {"ok"}
    assert findings["tasks"]["detail"] == "1 task; 1 of 1 image still to build"
    assert findings["tasks"]["fix"] == "Built at the first launch, 16 at a time (runtime.build_workers)."
    assert findings["sandboxes"]["detail"] == "16 at once (1 task group of 16), up to 4 GB each"
    assert findings["model"]["detail"] == f"org/model, not in the Hugging Face cache {tmp_path}/.cache/huggingface/hub"
    assert run.facts["run"] == {
        "nodes": 1,
        "gpus": {"engines": 4, "training": 4},
        "sandboxes_at_once": 16,
        "tasks": 1,
        "images": 1,
        "images_to_build": 1,
    }


@pytest.mark.parametrize(
    ("overrides", "name", "level", "detail"),
    [
        (["--rollout.batchsize", "4"], "config", "fail", "rollout.batchsize"),
        (
            ["--vllm.num_engines", "8"],
            "run gpus",
            "fail",
            "12 asked for (8 to serve the policy, 4 to train it), 8 here",
        ),
        (["--actor.num_nodes", "2"], "run gpus", "ok", "12 across nodes"),
        (["--actor.model_name_or_path", "/no/such/model"], "model", "fail", "no folder /no/such/model"),
        (["--actor.model_name_or_path", "~/model"], "model", "fail", "no folder ~/model"),  # the launch expands no ~
        (["--actor.model_name_or_path", "{root}/data"], "model", "fail", "/data: no config.json in it"),
        (["--vllm.tool_call_parser", "qwen"], "vllm.tool_call_parser", "fail", "this vLLM has no 'qwen'"),
        (["--agent.harness", "nope"], "tasks", "fail", "nope"),
        (["--evaluator.config.typo", "1"], "tasks", "fail", "typo"),
        (["--dataset.path", "{root}/nowhere"], "tasks", "fail", "nowhere"),
        (GB_32, "sandboxes", "warn", "4096 GB against 512 GB of memory"),
        # A training step takes train.batch_size sessions, 16 to a task. A part of a task counts as one.
        (["--train.batch_size", "32"], "tasks", "fail", "takes 2 tasks, so `mbrew train` would train nothing"),
        (["--train.batch_size", "24"], "tasks", "fail", "takes 2 tasks"),
        # With train.steps_per_rollout it takes rollout.batch_size tasks, where train.batch_size would give 1.
        (["--train.steps_per_rollout", "2", "--rollout.batch_size", "2"], "tasks", "fail", "takes 2 tasks"),
        # A rollout takes any number, and its config may hold what training refuses.
        (["--train.batch_size", "32", "--rollout.only"], "tasks", "ok", "1 task; 1 of 1 image"),
        (["--rollout.only", "--rollout.n_samples_per_task", "0"], "sandboxes", "ok", "0 at once"),
    ],
)
def test_what_a_run_asks_for_is_held_against_the_machine(run, tmp_path, overrides, name, level, detail) -> None:
    (tmp_path / "model").mkdir()
    (tmp_path / "model" / "config.json").write_text("{}")  # a checkpoint at ~/model, which only a shell would find

    finding = run(*(word.format(root=tmp_path) for word in overrides))[name]

    assert finding["level"] == level and detail in finding["detail"]


def test_a_config_that_does_not_build_is_the_only_finding(run) -> None:
    assert list(run("--rollout.batchsize", "4")) == ["config"]


@pytest.mark.parametrize(("recipe", "said"), [(None, "recipe.toml"), ("[rollout\n", "")])
def test_a_file_that_is_missing_or_does_not_parse_is_one_failed_finding_and_json_still_prints(
    run, tmp_path, monkeypatch, capsys, recipe, said
) -> None:
    run()  # writes the three files
    if recipe is None:
        (tmp_path / "recipe.toml").unlink()
    else:
        (tmp_path / "recipe.toml").write_text(recipe)
    monkeypatch.setattr(doctor, "probe", lambda paths=None: _facts())
    capsys.readouterr()

    code = doctor.main(["--json", *run.arguments])
    [finding] = [check for check in json.loads(capsys.readouterr().out)["checks"] if check["name"] == "config"]

    assert code == 1 and finding["level"] == "fail" and said in finding["detail"] and "\n" not in finding["detail"]


READER = """
def read(dataset, limit=None):
    raise RuntimeError("the reader broke")
"""
NO_KEY = """
import os

os.environ["JUDGE_KEY_NOBODY_SET"]
"""
EXITS = """
import sys


def read(dataset, limit=None):
    sys.exit({code})
"""
NO_JUDGE = """
from minebrew.trajectory import BaseTrajectoryEvaluator


class Judge(BaseTrajectoryEvaluator):
    def __init__(self, **config):
        raise RuntimeError("no judge to call")

    async def evaluate(self, trajectory, context): ...
"""


@pytest.mark.parametrize(
    ("key", "source", "name", "said"),
    [
        ("--dataset.format", READER, "read", "the reader broke"),
        ("--evaluator.strategy", NO_KEY, "Judge", "JUDGE_KEY_NOBODY_SET"),
        ("--evaluator.strategy", NO_JUDGE, "Judge", "no judge to call"),
        ("--dataset.format", EXITS.format(code=""), "read", "a reader or plugin called sys.exit()"),
        ("--dataset.format", EXITS.format(code=3), "read", "a reader or plugin called sys.exit(3)"),
    ],
    ids=[
        "a reader that raises",
        "a plugin that raises at import",
        "a plugin that raises in __init__",
        "a reader that exits without a word",
        "a reader that exits with a number",
    ],
)
def test_code_of_the_user_that_raises_is_one_failed_finding(run, tmp_path, key, source, name, said) -> None:
    (tmp_path / "plugin.py").write_text(source)

    finding = run(key, f"{tmp_path}/plugin.py:{name}")["tasks"]

    assert finding["level"] == "fail" and said in finding["detail"]
    # No file is named: the fault may be in a plugin, a ready task file or the machine.
    assert finding["fix"] == "A launch stops on it too: correct what it names."


def test_a_vllm_that_does_not_import_is_not_a_traceback(run, monkeypatch) -> None:
    class Broken:
        def __getattr__(self, name):
            raise RuntimeError("libcuda went away")

    monkeypatch.setitem(sys.modules, "vllm.reasoning", Broken())

    assert not [name for name in run() if name.startswith("vllm.")]


def test_a_ready_task_file_is_checked_as_the_launch_checks_it(run, tmp_path) -> None:
    ready, no_dataset = ["--data.task_dataset", f"{tmp_path}/tasks.jsonl"], '[evaluator]\nstrategy = "harbor"\n'

    two = [{**TASK, "metadata": {"task_name": name}} for name in ("bug-17", "bug-18")]
    (tmp_path / "tasks.jsonl").write_text("".join(json.dumps(task) + "\n" for task in two))
    # Read as far as data.max_samples. No image is known to need building, so a missing Docker daemon is no finding.
    passed = run(*ready, "--data.max_samples", "1", data=no_dataset, docker__daemon=None)
    count = run.facts["run"]["tasks"]
    (tmp_path / "tasks.jsonl").write_text(json.dumps({**TASK, "agent": {"harness": "nope_harness"}}) + "\n")
    failed = run(*ready, data=no_dataset)["tasks"]
    (tmp_path / "tasks.jsonl").write_text("")
    empty = run(*ready, data=no_dataset)["tasks"]
    (tmp_path / "tasks.jsonl").unlink()
    missing = run(*ready, data=no_dataset)["tasks"]

    assert (passed["tasks"]["level"], passed["tasks"]["detail"]) == ("ok", f"1 task in {tmp_path}/tasks.jsonl")
    assert count == 1 and "task image folder" not in passed and "task images" not in passed
    assert failed["level"] == "fail" and "bug-17" in failed["detail"] and "nope_harness" in failed["detail"]
    assert empty["detail"].startswith(f"0 tasks in {tmp_path}/tasks.jsonl. A training step takes 1 task, so ")
    assert (missing["level"], missing["detail"]) == ("fail", f"no file {tmp_path}/tasks.jsonl")


def test_images_to_build_with_docker_need_its_daemon(run) -> None:
    finding = run("--runtime.image_builder", "docker", docker__daemon=None)["task images"]

    assert (finding["level"], finding["detail"]) == ("fail", "1 to build and no Docker daemon")
    # Left unset under Apptainer, the builder is buildah where no daemon answers.
    assert "task images" not in run(docker__daemon=None)
    assert run(docker__daemon=None, buildah=False)["task images"]["detail"] == "1 to build and no buildah on PATH"


def test_images_to_build_with_buildah_need_it_in_path(run, tmp_path) -> None:
    finding = run("--runtime.image_builder", "buildah", buildah=False)["task images"]
    (tmp_path / "tasks.jsonl").write_text(json.dumps(TASK) + "\n")
    ready = ["--data.task_dataset", f"{tmp_path}/tasks.jsonl", "--runtime.image_builder", "buildah"]
    of_a_ready_file = run(*ready, data='[evaluator]\nstrategy = "harbor"\n', buildah=False)

    assert (finding["level"], finding["detail"]) == ("fail", "1 to build and no buildah on PATH")
    assert "image with buildah" in finding["fix"]
    assert "task images" not in run(buildah=False)  # built with Docker
    assert of_a_ready_file["tasks"]["level"] == "ok" and "task images" not in of_a_ready_file  # none known to build


def test_a_run_under_apptainer_fails_where_apptainer_cannot_start(run) -> None:
    finding = run(limits__cap_sys_admin=False)["runtime.backend"]
    in_a_job = run(limits__cap_sys_admin=False, system__slurm_job=True)["runtime.backend"]

    assert finding["level"] == "fail" and "apptainer cannot start a sandbox here" in finding["detail"]
    assert "--privileged" in finding["fix"]
    assert "runtime.backend" not in run("--runtime.backend", "docker", limits__cap_sys_admin=False)
    # In a Slurm job the same reading has not been seen to stop Apptainer, so it does not stop the check.
    assert in_a_job["level"] == "warn" and in_a_job["detail"] == finding["detail"]
    # Nor is a job started with --privileged, or its node a place to run Docker.
    assert "--privileged" not in in_a_job["fix"] and 'backend = "docker"' not in in_a_job["fix"]
    assert "the first job of docs/slurm.md shows whether sandboxes start" in in_a_job["fix"]


@pytest.mark.parametrize(
    ("overrides", "detail", "sandboxes"),
    [
        ([], "16 at once (1 task group of 16)", 16),
        (["--train.num_episodes", "3"], "48 at once (3 task groups of 16)", 48),  # the one task, three times over
        (["--train.num_episodes", "3", "--rollout.only"], "16 at once (1 task group of 16)", 16),  # a rollout: once
        (["--train.num_episodes", "64"], "128 at once (8 task groups of 16)", 128),
    ],
)
def test_no_more_task_groups_are_counted_than_the_run_has_tasks(run, overrides, detail, sandboxes) -> None:
    finding = run(*overrides)["sandboxes"]

    assert finding["detail"] == f"{detail}, up to 4 GB each" and run.facts["run"]["sandboxes_at_once"] == sandboxes


def test_when_no_tasks_are_read_every_task_group_is_counted(run) -> None:
    findings = run(data='[evaluator]\nstrategy = "harbor"\n')

    assert findings["tasks"]["detail"] == "no [dataset] table"
    assert findings["sandboxes"]["detail"] == "128 at once (8 task groups of 16), up to 4 GB each"


@pytest.mark.parametrize("mine", ["{root}/mine.jsonl", ""])  # the launch refuses any value, an empty one too
def test_a_dataset_table_and_a_task_file_of_the_users_fail_in_the_words_of_the_launch(run, tmp_path, mine, monkeypatch):
    mine = mine.format(root=tmp_path)

    findings = run(data=f'{DATA}\n[data]\ntask_dataset = "{mine}"\n')
    monkeypatch.setattr(doctor, "machine", lambda: (len(run.facts["gpus"]), 1, True, run.facts["system"]["cpus"]))
    with pytest.raises(SystemExit) as refused:
        cli.main(["train", *run.arguments, "--dry-run"])

    assert list(findings) == ["config"] and findings["config"]["level"] == "fail"
    assert f"data.task_dataset ({mine}) are both set" in findings["config"]["detail"]
    assert f"{findings['config']['detail']} {findings['config']['fix']}" == str(refused.value)


# The first job of the Slurm page: actor.num_nodes is 1, sixteen GPUs are asked for, a node has eight.
TWO_NODES = ["--vllm.num_engines", "8", "--actor.num_gpus_per_node", "8"]


@pytest.mark.parametrize("told_by", ["the job", "--nodes"])
@pytest.mark.parametrize(
    ("overrides", "nodes", "name", "level", "detail"),
    [
        (TWO_NODES, 2, "run gpus", "ok", "16 of 16 on 2 nodes like this one"),
        (TWO_NODES, 1, "run gpus", "fail", "16 asked for"),
        ([*TWO_NODES, "--vllm.tensor_parallel_size", "2"], 2, "run gpus", "fail", "16 on 2 nodes like this one"),
        # A run with actor.num_nodes above 1 is only reported on one node. On several it is counted like any other.
        (["--actor.num_nodes", "2"], 2, "run gpus", "ok", "12 of 16 on 2 nodes like this one"),
        # A sandbox runs on its gateway's node. Two gateways leave fourteen nodes without one.
        (GB_32, 2, "sandboxes", "warn", "(2 of 2 nodes), up to 32 GB each: 2048 GB against 512 GB of memory"),
        (
            [*GB_32, "--rollout.gateway_count", "2"],
            16,
            "sandboxes",
            "warn",
            "about 64 on a node that runs a gateway (2 of 16 nodes), up to 32 GB each",
        ),
        # A task group runs whole on one node: eight groups over sixteen gateways are 16 sandboxes on a node, or none.
        (
            [*GB_32, "--rollout.gateway_count", "16"],
            16,
            "sandboxes",
            "ok",
            "about 16 on a node that runs a gateway (16 of 16 nodes), up to 32 GB each",
        ),
        (
            [*GB_32, "--rollout.gateway_count", "16", "--runtime.memory_mb", "40960"],
            16,
            "sandboxes",
            "warn",
            "about 16 on a node that runs a gateway (16 of 16 nodes), up to 40 GB each: 640 GB against 512 GB",
        ),
    ],
)
def test_a_run_is_held_against_all_its_nodes(run, told_by, overrides, nodes, name, level, detail) -> None:
    finding = run(*overrides, **{"system__slurm_job_nodes" if told_by == "the job" else "nodes": nodes})[name]

    assert finding["level"] == level and detail in finding["detail"] and run.facts["run"]["nodes"] == nodes


def test_nodes_wins_over_the_job_this_is_in_and_a_check_on_one_node_points_at_it(run, monkeypatch, capsys) -> None:
    one_node = run(*TWO_NODES)["run gpus"]
    in_a_job_of_one = run(*TWO_NODES, nodes=2, system__slurm_job_nodes=1)["run gpus"]
    across = run("--actor.num_nodes", "2")["run gpus"]
    short_on_two = run(*TWO_NODES, "--vllm.tensor_parallel_size", "2", nodes=2)["run gpus"]
    one_of_a_job_of_two = run(*TWO_NODES, nodes=1, system__slurm_job_nodes=2)["run gpus"]
    monkeypatch.setattr(doctor, "probe", lambda paths=None: _facts())

    assert one_node["level"] == "fail" and one_node["fix"].endswith("For a run on several nodes, add --nodes N.")
    assert short_on_two["level"] == "fail" and "--nodes" not in short_on_two["fix"]  # it has the flag already
    assert in_a_job_of_one["level"] == "ok" and "16 of 16 on 2 nodes like this one" in in_a_job_of_one["detail"]
    assert one_of_a_job_of_two["level"] == "fail" and one_of_a_job_of_two["detail"].endswith(", 8 here")
    assert (across["level"], across["fix"]) == ("ok", "Add --nodes N to hold them against N nodes like this one.")
    # The flag of the command line is the same number.
    two_nodes = [*run.arguments, *TWO_NODES]
    assert (doctor.main(two_nodes), doctor.main([*two_nodes, "--nodes", "2"])) == (1, 0)
    assert "16 of 16 on 2 nodes like this one" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        doctor.main([*run.arguments, "--nodes", "0"])
    assert "--nodes takes the number of nodes, 1 or more" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("variable", "value", "level"),
    [
        ("HF_HUB_OFFLINE", "1", "fail"),
        ("HF_HUB_OFFLINE", "true", "fail"),
        ("HF_HUB_OFFLINE", "on", "fail"),
        ("HF_HUB_OFFLINE", "Yes", "fail"),
        ("--env.HF_HUB_OFFLINE", "1", "fail"),  # the run's [env] table
        ("HF_HUB_OFFLINE", "0", "ok"),  # huggingface_hub takes only 1, ON, YES and TRUE for offline
        (None, None, "ok"),
    ],
)
def test_offline_a_model_of_the_hub_has_to_be_in_the_cache(run, tmp_path, monkeypatch, variable, value, level) -> None:
    overrides = [variable, value] if variable == "--env.HF_HUB_OFFLINE" else []
    if variable and not overrides:
        monkeypatch.setenv(variable, value)
    cache = tmp_path / ".cache" / "huggingface" / "hub"

    missing = run(*overrides)["model"]
    snapshot = cache / "models--org--model" / "snapshots" / "0a1b"
    snapshot.mkdir(parents=True)
    (snapshot / "config.json").write_text("{}")
    cached = run(*overrides)["model"]

    if level == "fail":
        assert missing["detail"] == f"org/model, not in the Hugging Face cache {cache}, and HF_HUB_OFFLINE is set"
        assert missing["fix"].startswith("Download it into that cache, or unset HF_HUB_OFFLINE: with it set nothing ")
    else:
        assert missing["fix"] == "Downloaded at the first launch. A gated model needs HF_TOKEN."
    assert (missing["level"], cached["level"]) == (level, "ok")
    assert cached["detail"] == f"org/model, in the Hugging Face cache {cache}"


def test_a_relative_model_path_that_is_not_there_in_a_folder_that_is_looks_mistyped(run, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "models" / "qwen-9b").mkdir(parents=True)
    (tmp_path / "models" / "qwen-9b" / "config.json").write_text("{}")
    cache = tmp_path / ".cache" / "huggingface" / "hub"

    there = run("--actor.model_name_or_path", "models/qwen-9b")["model"]
    mistyped = run("--actor.model_name_or_path", "models/qwen-9")["model"]
    of_the_hub = run()["model"]  # org/model, and no folder org
    bare = run("--actor.model_name_or_path", "qwen-9")["model"]  # no slash: its parent is the current folder
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    offline = run("--actor.model_name_or_path", "models/qwen-9")["model"]
    monkeypatch.setenv("HF_HUB_OFFLINE", "")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    older = run("--actor.model_name_or_path", "models/qwen-9")["model"]
    snapshot = cache / "models--models--qwen-9" / "snapshots" / "0a1b"
    snapshot.mkdir(parents=True)
    (snapshot / "config.json").write_text("{}")
    cached = run("--actor.model_name_or_path", "models/qwen-9")["model"]

    assert (there["level"], there["detail"]) == ("ok", "models/qwen-9b")
    assert mistyped["level"] == "warn"
    assert mistyped["detail"] == f"no folder models/qwen-9, and no such model in the Hugging Face cache {cache}"
    assert mistyped["fix"].startswith("models/ is a folder, so this looks like a local path that is mistyped: ")
    assert of_the_hub["level"] == "ok" and of_the_hub["fix"].startswith("Downloaded at the first launch.")
    assert bare["level"] == "ok" and bare["fix"].startswith("Downloaded at the first launch.")
    # Neither reading of the name loads offline, and the likelier one is named first.
    assert offline["level"] == "fail" and offline["detail"].endswith(", and HF_HUB_OFFLINE is set")
    assert offline["fix"] == (
        "models/ is a folder, so this looks like a local path that is mistyped: correct it. "
        "Read as a Hugging Face id, it has to be in that cache while HF_HUB_OFFLINE is set."
    )
    assert older["fix"].endswith("it has to be in that cache while TRANSFORMERS_OFFLINE is set.")
    assert cached["level"] == "ok"  # a model of the hub that is in the cache loads, whatever folders exist


def test_transformers_offline_is_read_where_hf_hub_offline_is_empty(run, monkeypatch) -> None:
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")  # huggingface_hub reads the two this way
    monkeypatch.setenv("HF_HUB_OFFLINE", "")
    older = run()["model"]
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    first_wins = run()["model"]

    assert older["level"] == "fail" and older["detail"].endswith(", and TRANSFORMERS_OFFLINE is set")
    assert older["fix"].startswith("Download it into that cache, or unset TRANSFORMERS_OFFLINE: with it set nothing ")
    assert first_wins["level"] == "ok" and first_wins["fix"].startswith("Downloaded at the first launch.")


@pytest.mark.parametrize(
    ("variable", "cache"),
    [
        ("HF_HUB_CACHE", "{root}/hub"),
        ("HF_HOME", "{root}/hf/hub"),
        ("--env.HF_HOME", "{root}/hf/hub"),  # the run's [env] table, which the launch sets where the shell does not
        (None, "{root}/.cache/huggingface/hub"),
    ],
)
def test_a_model_of_the_hub_is_looked_up_in_the_cache_a_run_reads(run, tmp_path, monkeypatch, variable, cache) -> None:
    cache = cache.format(root=tmp_path)
    value = cache if variable == "HF_HUB_CACHE" else cache.removesuffix("/hub")
    overrides = [variable, value] if variable == "--env.HF_HOME" else []
    if variable and not overrides:
        monkeypatch.setenv(variable, value)
    snapshot = tmp_path.joinpath(cache, "models--org--model", "snapshots", "0a1b")
    snapshot.mkdir(parents=True)
    (snapshot / "config.json").write_text("{}")

    model = run(*overrides)["model"]

    assert (model["detail"], model["fix"]) == (f"org/model, in the Hugging Face cache {cache}", "")


def test_the_shell_wins_over_the_env_table_as_at_launch(run, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HF_HOME", f"{tmp_path}/shell")

    assert f"cache {tmp_path}/shell/hub" in run("--env.HF_HOME", f"{tmp_path}/table")["model"]["detail"]


@pytest.mark.parametrize(
    ("free", "level", "fix"),
    [
        (0, "warn", "Allowing 1 GB an image, that is 1 GB. Point runtime.image_dir at a larger disk."),
        (150, "ok", ""),
    ],
)
def test_the_task_image_folder_is_held_against_the_images_still_to_build(run, monkeypatch, free, level, fix) -> None:
    monkeypatch.setattr(doctor, "_free_gb", lambda path: free)
    folder = run()["task image folder"]

    assert (folder["level"], folder["fix"]) == (level, fix)
    assert folder["detail"].endswith(f"sif, {free} GB free" + (" for 1 image to build" if level == "warn" else ""))
    assert "task image folder" not in run("--runtime.backend", "docker")  # Docker keeps its images itself


def test_out_is_taken_as_the_launch_takes_it_and_main_returns_the_exit_code(run, tmp_path, monkeypatch) -> None:
    run()  # writes the three files
    monkeypatch.setattr(doctor, "probe", lambda paths=None: _facts())

    passed = doctor.main([*run.arguments, "--out", f"{tmp_path}/out"])
    failed = doctor.main([*run.arguments, "--vllm.num_engines", "8"])

    assert (passed, failed) == (0, 1) and type(passed) is type(failed) is int and not (tmp_path / "out").exists()
