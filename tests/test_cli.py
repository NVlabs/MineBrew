from __future__ import annotations

import itertools
import os
import re
import resource
import tomllib
from pathlib import Path

import pytest

from minebrew import cli, datasets, doctor
from minebrew.config.schema import Config, Dataset, Evaluator, Rollout, Runtime
from minebrew.harness.models import AgentSpec
from minebrew.task import TaskSpec
from minebrew.trajectory.models import StrategySpec

EXAMPLE = Path(__file__).parents[1] / "examples" / "skill2env"
FILES = [
    *("--harness", str(EXAMPLE / "harness" / "pi.toml")),
    *("--data", str(EXAMPLE / "data" / "harbor_s2e.toml")),
]


RECIPES = EXAMPLE / "recipe" / "workstation"
# Every file of the example, by the flag that takes it.
OPTIONS = {axis: sorted((EXAMPLE / axis).rglob("*.toml")) for axis in ("harness", "data", "recipe")}


class Task:
    """What a launch needs of a task: its line in the task file."""

    def model_dump_json(self):
        return '{"instruction":"p"}'


@pytest.fixture(autouse=True)
def open_files(monkeypatch):
    """A launch raises the open-file limit of its process. Here it finds the limit already there."""
    monkeypatch.setattr(resource, "getrlimit", lambda _: (cli.OPEN_FILES, cli.OPEN_FILES))


@pytest.fixture(autouse=True)
def machine(monkeypatch):
    """What a launch derives its defaults from: 8 GPUs and a Docker daemon, never the machine the tests run on.
    Call it for another one."""

    def found(gpus: int = 8, nodes: int = 1, docker: bool = True) -> None:
        monkeypatch.setattr(doctor, "machine", lambda: (gpus, nodes, docker))

    found()
    return found


def _recipe(name: str) -> list[str]:
    return ["--recipe", str(RECIPES / f"{name}.toml")]


def _flowed(text: str) -> str:
    """Text on one line, with the ``literals`` of a docstring as `mbrew help` prints them."""
    return " ".join(text.replace("``", "`").split())


def _resolved(capsys, *arguments: str) -> dict:
    """The config `mbrew` would run with, read from its --dry-run output."""
    cli.main([*arguments, "--dry-run"])
    return tomllib.loads(capsys.readouterr().out)


def _flat(table: dict, prefix: str = "") -> dict:
    return {
        name: value
        for key, item in table.items()
        for name, value in (
            _flat(item, f"{prefix}{key}.") if isinstance(item, dict) else {f"{prefix}{key}": item}
        ).items()
    }


@pytest.mark.parametrize("recipe", ["reinforcek_qwen35_9b"])
@pytest.mark.parametrize("group,batch,concurrency", [(None, None, None), (4, 16, 2)])
def test_the_example_files_run_the_group_recipe(tmp_path, capsys, recipe, group, batch, concurrency):
    typed = (
        []
        if group is None
        else [
            *("--rollout.n_samples_per_task", str(group)),
            *("--rollout.batch_size", str(batch)),
            *("--rollout.vllm_generate_batch_size", str(concurrency)),
        ]
    )
    cfg = _resolved(capsys, "train", *FILES, *_recipe(recipe), "--out", str(tmp_path), *typed)
    actor, algo, rollout, train = (cfg[table] for table in ("actor", "algo", "rollout", "train"))

    # Keys typed after the files win over them.
    assert rollout["n_samples_per_task"] == (group or 16)
    assert rollout["batch_size"] == (batch or 32)
    assert rollout["vllm_generate_batch_size"] == (concurrency or 8)
    assert (actor["rollout_kl_gate"], actor["token_kl_penalty"]) == (float("inf"), 1e-3)
    assert (actor["loss_mode"], algo["advantage"]["estimator"]) == ("unclipped_is", "dr_grpo")
    assert algo["dynamic_filtering_enable"] and algo["dynamic_filtering_range"] == [0, 1]
    assert (algo["advantage"]["is_correction_level"], algo["kl"]["init_coef"]) == ("off", 0)
    assert (train["steps_per_rollout"], train["micro_batch_size"]) == (1, 1)
    assert (cfg["vllm"]["tool_call_parser"], rollout["session_timeout"]) == ("qwen3_xml", 3600)
    assert rollout["save_dir"] == str(tmp_path / "rollouts")
    assert cfg["data"]["task_dataset"] == str(tmp_path / "tasks.jsonl")


def test_a_later_file_wins_and_the_task_tables_are_part_of_the_config(capsys, machine):
    machine(nodes=32, docker=False)  # the job the Slurm recipe is written for
    cfg = _resolved(capsys, "train", *FILES, "--recipe", str(RECIPES.parent / "slurm" / "reinforcek_qwen38_27b.toml"))
    assert cfg["dataset"] == {"format": "harbor", "path": "data/skill2env"}
    assert (cfg["agent"]["harness"], cfg["builder"]["strategy"]) == ("pi", "prefix_merging_exclude_compaction")
    assert (cfg["evaluator"]["strategy"], cfg["rollout"]["session_dir"]) == ("harbor", "/tmp/minebrew/sessions")
    # The recipe's [runtime] is laid over the harness file's: its network wins, the memory limit stays.
    assert (cfg["runtime"]["network"], cfg["runtime"]["memory_mb"]) == ("host", 16384)


def test_a_key_typed_after_the_files_wins_over_them(capsys):
    typed = ["--runtime.backend", "docker", "--actor.adam.lr=1e-6", "--ckpt.load_enable"]
    cfg = _resolved(capsys, "train", *FILES, *_recipe("reinforcek_qwen35_9b"), *typed)
    assert (cfg["runtime"]["backend"], cfg["actor"]["adam"]["lr"]) == ("docker", 1e-6)
    assert cfg["ckpt"]["load_enable"] is True


def test_the_help_says_which_keys_may_not_follow_the_files(tmp_path, capsys):
    for words in (["--help"], ["train", "--help"], ["rollout", "--help"]):
        with pytest.raises(SystemExit):
            cli.main(words)
        text = _flowed(capsys.readouterr().out)
        assert "A key inside a list of tables, such as an [[agent]] pool, is refused there: set it in the " in text
        assert "ny key may" not in text and "ny config key may" not in text

    agent = '[[agent]]\nharness = "{}"\n'
    (tmp_path / "pool.toml").write_text(agent.format("pi") + agent.format("codex"))
    files = ["--harness", str(tmp_path / "pool.toml"), *FILES[2:], *_recipe("reinforcek_qwen35_9b")]
    with pytest.raises(SystemExit, match=r"--agent.model_name: the files hold 2 \[\[agent\]\] table\(s\)"):
        cli.main(["train", *files, "--agent.model_name", "local/policy", "--dry-run"])


def test_the_run_folder_is_named_after_the_three_files(tmp_path, capsys):
    recipe = tmp_path / "small.toml"
    recipe.write_text((RECIPES / "reinforcek_qwen35_9b.toml").read_text().replace("lr = 2e-6", "lr = 5e-7"))
    cfg = _resolved(capsys, "train", *FILES, "--recipe", str(recipe))
    out = Path("outputs/train/harbor_s2e-pi-small").resolve()
    assert cfg["actor"]["adam"]["lr"] == 5e-7
    assert cfg["board"]["dir"] == str(out)
    assert (cfg["data"]["task_dataset"], cfg["rollout"]["save_dir"]) == (f"{out}/tasks.jsonl", f"{out}/rollouts")
    assert (cfg["ckpt"]["path"], cfg["ckpt"]["output_dir"]) == (f"{out}/state", f"{out}/hf")


def test_out_is_the_run_folder(tmp_path, capsys):
    out = str(tmp_path)
    cfg = _resolved(capsys, "train", *FILES, *_recipe("reinforcek_qwen35_9b"), "--out", out)
    assert cfg["board"]["dir"] == out
    assert (cfg["data"]["task_dataset"], cfg["rollout"]["save_dir"]) == (f"{out}/tasks.jsonl", f"{out}/rollouts")
    assert (cfg["ckpt"]["path"], cfg["ckpt"]["output_dir"]) == (f"{out}/state", f"{out}/hf")


@pytest.mark.parametrize(
    "recipe,error",
    [
        (["--recipe", "nope.toml"], "argument --recipe: no such file: nope.toml"),
        ([], "the following arguments are required: --recipe"),
    ],
)
def test_a_missing_file_is_named(capsys, recipe, error):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["train", *FILES, *recipe])
    assert stopped.value.code == 2 and error in capsys.readouterr().err


def test_rollout_saves_sessions_apart_from_training(capsys):
    rollout = _resolved(capsys, "rollout", *FILES, *_recipe("reinforcek_qwen35_9b"))["rollout"]
    assert rollout["only"] is True
    assert rollout["save_dir"].endswith("outputs/rollout/harbor_s2e-pi-reinforcek_qwen35_9b/rollouts")
    assert _resolved(capsys, "train", *FILES, *_recipe("reinforcek_qwen35_9b"))["rollout"]["only"] is False


def test_train_writes_the_tasks_then_starts_the_trainer(tmp_path, monkeypatch):
    seen = {}

    def load(tables, limit):
        seen.update(tables=tables, limit=limit)
        return [Task()] * 32

    def run(cfg):
        seen.update(cfg=cfg, tasks=(tmp_path / "tasks.jsonl").read_text())

    unset = ("NCCL_NVLS_ENABLE", "RAY_memory_monitor_refresh_ms")
    monkeypatch.setattr(os, "environ", {key: value for key, value in os.environ.items() if key not in unset})
    monkeypatch.setattr("minebrew.datasets.load", load)
    monkeypatch.setattr("minebrew.run.run", run)
    cli.main(["train", *FILES, *_recipe("reinforcek_qwen35_9b"), "--out", str(tmp_path), "--data.max_samples", "8"])

    assert seen["tasks"] == '{"instruction":"p"}\n' * 32  # on disk before training starts
    assert seen["limit"] == 8
    assert (seen["tables"]["runtime"]["backend"], seen["tables"]["agent"]["harness"]) == ("apptainer", "pi")
    assert seen["tables"]["dataset"] == {"format": "harbor", "path": "data/skill2env"}
    assert seen["cfg"].ckpt.path == str(tmp_path / "state")
    assert seen["cfg"].fsdp.defer_grad_sync is False
    # The recipe's [env] and the launcher's own defaults.
    assert os.environ["NCCL_NVLS_ENABLE"] == "0" and os.environ["RAY_memory_monitor_refresh_ms"] == "0"


def test_without_a_dataset_table_the_task_file_is_what_runs(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setattr("minebrew.datasets.load", lambda tables, limit: pytest.fail("a dataset was read"))
    check = datasets.check
    monkeypatch.setattr("minebrew.datasets.check", lambda tasks: seen.update(tasks=tasks) or check(tasks))
    monkeypatch.setattr("minebrew.run.run", lambda cfg: seen.update(cfg=cfg))
    (tmp_path / "data.toml").write_text('[evaluator]\nstrategy = "harbor"\n')
    files = [*FILES[:2], "--data", str(tmp_path / "data.toml"), *_recipe("reinforcek_qwen35_9b")]

    with pytest.raises(SystemExit, match="Nothing to run"):
        cli.main(["train", *files, "--out", str(tmp_path)])
    assert not seen

    agent = {"harness": "pi", "model_name": "local/policy"}
    spec = {"runtime": {"image": "fake"}, "agent": agent, "evaluator": {"strategy": "session_completed"}}
    names = ({"task_name": f"task-{index}"} for index in range(32))
    tasks = [TaskSpec.model_validate({"instruction": "p", "metadata": name, **spec}) for name in names]
    datasets.write_jsonl(tasks, tmp_path / "tasks.jsonl")
    cli.main(["train", *files, "--out", str(tmp_path)])
    assert seen["tasks"] == tasks
    assert seen["cfg"].data.task_dataset == str(tmp_path / "tasks.jsonl")


def test_the_agent_window_must_leave_room_for_generation(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setattr("minebrew.datasets.load", lambda tables, limit: pytest.fail("tasks were read"))
    typed = ["--out", str(tmp_path), "--data.max_len", "163840", "--rollout.max_new_tokens", "100000"]
    with pytest.raises(SystemExit, match="context_window"):
        cli.main(["train", *FILES, *_recipe("reinforcek_qwen35_9b"), *typed])


def test_every_agent_of_a_pool_must_leave_room_for_generation(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setattr("minebrew.datasets.load", lambda tables, limit: pytest.fail("tasks were read"))
    agent = '[[agent]]\nharness = "{}"\nsettings = {{ context_window = {} }}\n'
    (tmp_path / "pool.toml").write_text(agent.format("pi", 32768) + agent.format("codex", 131072))
    files = ["--harness", str(tmp_path / "pool.toml"), *FILES[2:], *_recipe("reinforcek_qwen35_9b")]
    with pytest.raises(SystemExit, match=r"context_window \(131072\)"):
        cli.main(["train", *files, "--out", str(tmp_path), "--data.max_len", "163840", "--rollout.max_new_tokens", "100000"])


@pytest.mark.parametrize(
    "files", [*itertools.product(*OPTIONS.values())], ids=lambda files: "-".join(f.stem for f in files)
)
def test_every_combination_of_the_example_files_starts(tmp_path, monkeypatch, machine, files):
    seen = {}
    slurm = files[2].parent.name == "slurm"
    machine(nodes=32 if slurm else 1, docker=not slurm)
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setattr("minebrew.datasets.load", lambda tables, limit: seen.update(tables) or [Task()] * 64)
    monkeypatch.setattr("minebrew.run.run", lambda cfg: seen.update(cfg=cfg))
    chosen = [word for axis, file in zip(OPTIONS, files) for word in (f"--{axis}", str(file))]

    cli.main(["train", *chosen, "--out", str(tmp_path)])

    # Every agent compacts at a 128k window and sessions reason at the top effort.
    agents = seen["agent"] if isinstance(seen["agent"], list) else [seen["agent"]]
    for settings in (agent["settings"] for agent in agents):
        assert settings["context_window"] == 131072
        assert settings.get("thinking", settings.get("reasoning_effort")) == "xhigh"
    # A full window is trained on over a cluster's FSDP GPUs, less 64 tokens for Qwen4, whose attention kernel
    # stops just short of it. A workstation's four train on the first 64k tokens.
    trained = (131008 if "qwen4" in files[2].stem else 131072) if slurm else 65536
    assert (seen["cfg"].data.max_len, seen["cfg"].data.train_max_len) == (163840, trained)
    # A Slurm recipe lays its cluster's [runtime] over the harness file.
    assert seen["runtime"]["backend"] == "apptainer"
    assert (seen["runtime"]["network"], seen["runtime"].get("image_builder")) == (
        ("host", "buildah") if slurm else ("ptp", "docker")
    )
    assert seen["runtime"]["image_dir"] == "data/sif"  # the harness file's, in the folder a job is sent from
    # opencode.toml runs OpenCode 2, the `opencode_v2` preset. open_fusion.toml pools the agents of the other four.
    single = sorted(file.stem for file in OPTIONS["harness"] if file.stem != "open_fusion")
    harnesses = sorted(agent["harness"].removesuffix("_v2") for agent in agents)
    assert harnesses == (single if files[0].stem == "open_fusion" else [files[0].stem])
    assert seen["builder"]["strategy"] == "prefix_merging_exclude_compaction"
    assert seen["cfg"].evaluator.strategy


def test_the_example_has_four_harnesses_their_fusion_and_six_recipes():
    assert [file.stem for file in OPTIONS["harness"]] == ["codex", "hermes", "open_fusion", "opencode", "pi"]
    assert [str(file.relative_to(EXAMPLE / "recipe")) for file in OPTIONS["recipe"]] == [
        "slurm/reinforcek_muse_glimmer_32h200.toml",
        "slurm/reinforcek_qwen38_27b.toml",
        "slurm/reinforcek_qwen4_35a3b_128h200.toml",
        "slurm/reinforcek_qwen4_35a3b_32h200.toml",
        "workstation/reinforcek_qwen35_9b.toml",
        "workstation/reinforcek_qwen4_35a3b.toml",
    ]


def test_help_lists_the_keys_of_one_table(capsys):
    cli.main(["help", "rollout"])
    out = capsys.readouterr().out
    assert re.findall(r"^\[(.+)\]$", out, re.MULTILINE) == ["rollout"]
    assert re.findall(r"^  (\w+) = ", out, re.MULTILINE) == [key for key in Rollout.model_fields if key != "save_dir"]
    group = Rollout.model_fields["n_samples_per_task"].description
    assert _flowed(f"n_samples_per_task = 1 (int) {group}") in _flowed(out)


def test_help_lists_the_tables_under_a_table_and_rejects_an_unknown_one(capsys):
    cli.main(["help", "[actor]"])
    assert re.findall(r"^\[(.+)\]$", capsys.readouterr().out, re.MULTILINE) == ["actor", "actor.adam", "actor.muon"]
    with pytest.raises(SystemExit, match=r"No table or key nope\. Tables: actor, actor\.adam, "):
        cli.main(["help", "nope"])


def test_help_alone_prints_the_usage_and_one_line_a_table(capsys):
    cli.main(["help"])
    out = capsys.readouterr().out
    assert out.startswith(cli.__doc__) and "mbrew train   --harness" in out
    listed = re.findall(r"^  (\[+[\w.]+\]+) +(\S.*)$", out, re.MULTILINE)
    assert [name for name, _ in listed][:3] == ["[actor]", "[actor.adam]", "[actor.muon]"]
    prepare = "One step of setting up a new sandbox, run before anything else in it: an upload or a command"
    assert ("[[runtime.prepare]]", prepare) in listed
    assert dict(listed)["[ckpt]"] == "What a run saves and how it resumes" and len(listed) == 27


@pytest.mark.parametrize(
    "name,table", [("ckpt.open_tasks", "ckpt"), ("actor.adam.lr", "actor.adam"), ("[rollout.only]", "rollout")]
)
def test_help_shows_one_key_named_with_its_table(capsys, name, table):
    cli.main(["help", name])
    out = capsys.readouterr().out
    assert out.startswith(f"[{table}]\n  {name.strip('[]').rpartition('.')[2]} = ")
    assert len(re.findall(r"^  \w+ = ", out, re.MULTILINE)) == 1


def test_help_markdown_has_a_section_per_table_and_a_row_per_key(capsys):
    cli.main(["help", "--markdown"])
    out = capsys.readouterr().out
    section = out.split("### `[rollout]`\n")[1].split("\n### ")[0]
    assert "| Key | Type | Default | What it does |\n|---|---|---|---|\n" in section
    assert re.findall(r"^\| `(\w+)` ", section, re.MULTILINE) == [key for key in Rollout.model_fields if key != "save_dir"]
    group = Rollout.model_fields["n_samples_per_task"].description
    assert f"| `n_samples_per_task` | int | `1` | {_flowed(group)} |\n" in section
    assert '| `optim` | "adam" \\| "muon" | `"adam"` | ' in out
    # Blank lines keep the table a table.
    assert f"\n\n{_flowed(Rollout.__doc__)}\n\n| Key |" in out.split("### `[rollout]`")[1]
    assert "``" not in out and "### `[[agent.mcp_servers]]`\n" in out


@pytest.mark.parametrize(
    "table,names,model,key,default",
    [
        ("agent", ["agent", "agent.mcp_servers", "agent.custom_shell"], AgentSpec, "harness", "required"),
        ("dataset", ["dataset"], Dataset, "format", "required"),
        ("runtime", ["runtime", "runtime.prepare"], Runtime, "backend", '"docker"'),
        ("builder", ["builder"], StrategySpec, "strategy", '"prefix_merging_exclude_compaction"'),
    ],
)
def test_help_lists_the_tables_a_task_is_set_up_with(capsys, table, names, model, key, default):
    cli.main(["help", table])
    out = capsys.readouterr().out
    assert re.findall(r"^\[+([\w.]+)\]+$", out, re.MULTILINE) == names
    assert _flowed(f"{key} = {default} (string) {model.model_fields[key].description}") in _flowed(out)


def test_help_prints_the_description_of_a_key_that_is_a_table(capsys):
    cli.main(["help", "agent"])
    text = _flowed(capsys.readouterr().out)
    cli.main(["help", "--markdown"])
    page = capsys.readouterr().out
    for field in (Config.model_fields["agent"], AgentSpec.model_fields["custom_shell"]):
        assert _flowed(field.description) in text and _flowed(field.description) in page


@pytest.mark.parametrize(
    "table,model",
    [("env", Config), ("evaluator.config", Evaluator), ("runtime.options", Runtime), ("agent.settings", AgentSpec)],
)
def test_help_prints_a_free_form_table_as_its_description(capsys, table, model):
    cli.main(["help", table])
    out = capsys.readouterr().out
    description = model.model_fields[table.split(".")[-1]].description
    assert out.startswith(f"[{table}]\n  ") and _flowed(out) == f"[{table}] {_flowed(description)}"


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_help_prints_its_help(capsys, flag):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["help", flag])
    assert stopped.value.code == 0 and "usage: mbrew help" in capsys.readouterr().out


@pytest.mark.parametrize(
    "words,error",
    [
        (["actor", "fsdp"], "unrecognized arguments: fsdp"),
        (["rollout", "--markdown"], "--markdown: not allowed with argument name"),
        (["--nope"], "unrecognized arguments: --nope"),
    ],
)
def test_help_refuses_a_second_table_and_an_unknown_flag(capsys, words, error):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["help", *words])
    assert stopped.value.code == 2 and error in capsys.readouterr().err


def test_dry_run_masks_credentials_but_keeps_config_and_environment_names(capsys):
    options = [
        "--env.HF_TOKEN", "private-token",
        "--env.TZ", "UTC",
        "--evaluator.config.api_key_env", "JUDGE_API_KEY",
        "--agent.settings.apiKey", "private-key",
        "--agent.env.JUDGE_KEY", "private-value",
    ]
    cli.main(["train", *FILES, *_recipe("reinforcek_qwen35_9b"), "--dry-run", *options])
    output = capsys.readouterr().out
    assert "private-" not in output
    shown = tomllib.loads(output)
    assert shown["env"] == {"HF_TOKEN": "***", "TZ": "UTC"}
    assert shown["evaluator"]["config"]["api_key_env"] == "JUDGE_API_KEY"
    assert shown["agent"]["settings"]["apiKey"] == "***"
    assert shown["agent"]["env"]["JUDGE_KEY"] == "***"
    assert shown["actor"]["token_kl_penalty"] == 1e-3


def test_a_remark_about_the_config_stays_out_of_the_dry_run(capsys):
    cli.main(["train", *FILES, *_recipe("reinforcek_qwen35_9b"), "--algo.kl.use_loss", "--dry-run"])
    printed = capsys.readouterr()
    assert tomllib.loads(printed.out)["algo"]["kl"]["use_loss"] is True
    assert "[config] algo.kl.estimator k1: k2 or k3 is the usual choice here" in printed.err


def test_a_shell_that_allows_too_few_open_files_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setattr("minebrew.datasets.load", lambda tables, limit: [Task()] * 32)
    monkeypatch.setattr("minebrew.run.run", lambda cfg: pytest.fail("the run started"))
    monkeypatch.setattr(resource, "getrlimit", lambda _: (1024, 4096))
    with pytest.raises(SystemExit, match=r"A run needs 65536 open files; this shell allows 4096 \(ulimit -n\)"):
        cli.main(["train", *FILES, *_recipe("reinforcek_qwen35_9b"), "--out", str(tmp_path)])


@pytest.mark.parametrize("dry_run", [[], ["--dry-run"]], ids=["launch", "dry run"])
def test_a_dataset_table_and_a_task_file_of_the_users_own_are_refused_together(tmp_path, monkeypatch, dry_run):
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setattr("minebrew.datasets.load", lambda tables, limit: [Task()] * 32)
    monkeypatch.setattr("minebrew.run.run", lambda cfg: None)
    mine = tmp_path / "mine.jsonl"
    mine.write_text("my own tasks\n")
    typed = ["--out", str(tmp_path), "--data.task_dataset", str(mine), *dry_run]
    with pytest.raises(SystemExit, match=re.escape(f"[dataset] and data.task_dataset ({mine}) are both set")):
        cli.main(["train", *FILES, *_recipe("reinforcek_qwen35_9b"), *typed])
    assert mine.read_text() == "my own tasks\n"


def test_a_relative_task_file_is_made_absolute(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data.toml").write_text('[evaluator]\nstrategy = "harbor"\n')
    (tmp_path / "mine").symlink_to("elsewhere")  # a link stays the path typed
    files = [*FILES[:2], "--data", "data.toml", *_recipe("reinforcek_qwen35_9b")]
    cfg = _resolved(capsys, "train", *files, "--data.task_dataset", "mine/tasks.jsonl")
    assert cfg["data"]["task_dataset"] == str(tmp_path / "mine" / "tasks.jsonl")


# A recipe with no train.steps_per_rollout: the trainer then counts its steps in samples of train.batch_size.
BY_SAMPLES = """
[data]
max_len = 163840

[actor]
model_name_or_path = "org/model"
loss_mode = "ppo"

[vllm]
num_engines = 1
tool_call_parser = "qwen3_xml"

[rollout]
n_samples_per_task = 2
batch_size = 64

[train]
batch_size = 16
"""


@pytest.mark.parametrize("recipe,enough,size", [(None, 32, "rollout.batch_size"), (BY_SAMPLES, 8, "train.batch_size")])
def test_train_with_too_few_tasks_for_one_step_stops_before_the_run(tmp_path, monkeypatch, recipe, enough, size):
    started = []
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setattr("minebrew.datasets.load", lambda tables, limit: [Task()] * limit)
    monkeypatch.setattr("minebrew.run.run", started.append)
    (tmp_path / "recipe.toml").write_text(recipe or (RECIPES / "reinforcek_qwen35_9b.toml").read_text())
    files = [*FILES, "--recipe", str(tmp_path / "recipe.toml"), "--out", str(tmp_path)]

    message = f"{enough - 1} task(s) do not fill one training step. Lower {size}, or run more tasks."
    with pytest.raises(SystemExit, match=re.escape(message)):
        cli.main(["train", *files, "--data.max_samples", str(enough - 1)])
    assert not started

    cli.main(["train", *files, "--data.max_samples", str(enough)])
    cli.main(["rollout", *files, "--data.max_samples", "1"])  # sessions only: one task is a run
    assert [cfg.rollout.only for cfg in started] == [False, True]


def test_training_over_a_checkpoint_it_does_not_load_warns_and_goes_on(tmp_path, monkeypatch, capsys):
    started = []
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setattr("minebrew.datasets.load", lambda tables, limit: [Task()] * 32)
    monkeypatch.setattr("minebrew.run.run", started.append)
    train = ["train", *FILES, *_recipe("reinforcek_qwen35_9b"), "--out", str(tmp_path)]

    cli.main(train)
    assert "[mbrew]" not in capsys.readouterr().err  # a new folder

    (tmp_path / "state" / "_actor").mkdir(parents=True)
    cli.main(train)
    warned = [line for line in capsys.readouterr().err.splitlines() if line.startswith("[mbrew]")]
    assert len(warned) == 1 and len(started) == 2
    assert all(word in warned[0] for word in (str(tmp_path / "state"), "--ckpt.load_enable", "--out"))

    cli.main([*train, "--ckpt.load_enable"])
    cli.main(["rollout", *train[1:]])
    assert "[mbrew]" not in capsys.readouterr().err and len(started) == 4
