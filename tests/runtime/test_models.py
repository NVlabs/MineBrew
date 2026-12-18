import pytest
from pydantic import ValidationError

from minebrew import config, datasets
from minebrew.harness.models import MCPServerSpec
from minebrew.runtime.models import ExecInput, PrepareAction, RuntimeSettings


@pytest.mark.parametrize(
    ("model", "table", "mistyped"),
    [
        (ExecInput, {"command": "run", "cdw": "/src"}, "cdw"),
        (PrepareAction, {"type": "exec", "command": "make", "cwdd": "/src"}, "cwdd"),
        (MCPServerSpec, {"name": "files", "transport": "stdio", "command": "mcp-files", "arg": ["--v"]}, "arg"),
    ],
)
def test_a_key_the_table_does_not_have_is_refused(model, table, mistyped):
    with pytest.raises(ValidationError) as refused:
        model.model_validate(table)

    assert [(issue["type"], issue["loc"]) for issue in refused.value.errors()] == [("extra_forbidden", (mistyped,))]


def test_a_mistyped_key_in_a_table_of_the_run_is_named_with_the_key_that_was_meant():
    tables = {
        "runtime": {"prepare": [{"type": "exec", "command": "make", "cwdd": "/src"}]},
        "agent": {
            "harness": "shell",
            "custom_shell": {"command": "run", "cdw": "/src"},
        },
    }
    pool = {"agent": [{"harness": "pi", "mcp_servers": [{"name": "a", "transport": "sse", "url": "u", "arg": []}]}]}

    with pytest.raises(SystemExit) as stop:
        config.build(tables)
    with pytest.raises(SystemExit) as stop_pool:
        config.build(pool)

    assert "runtime.prepare.0.cwdd: no such key. Did you mean runtime.prepare.0.cwd?" in str(stop.value)
    assert "agent.custom_shell.cdw: no such key. Did you mean agent.custom_shell.cwd?" in str(stop.value)
    assert "agent.0.mcp_servers.0.arg: no such key. Did you mean agent.0.mcp_servers.0.args?" in str(stop_pool.value)


def test_a_harbor_task_starts_in_its_own_workdir_whatever_the_run_sets_and_the_key_says_so(tmp_path, commands, docker):
    commands(docker=docker)
    for name, dockerfile in (("bare", "FROM debian:12\n"), ("set", "FROM debian:12\nWORKDIR /srv/app\n")):
        task = tmp_path / "data" / name
        (task / "tests").mkdir(parents=True)
        (task / "environment").mkdir()
        (task / "tests" / "test.sh").write_text("exit 0\n")
        (task / "instruction.md").write_text("Fix the bug.\n")
        (task / "environment" / "Dockerfile").write_text(dockerfile)
        (task / "task.toml").write_text("[environment]\n")
    tables = {
        "dataset": {"format": "harbor", "path": str(tmp_path / "data")},
        "runtime": {"workdir": "/app"},
        "agent": {"harness": "pi", "model_name": "openai/policy"},
        "builder": {"strategy": "prefix_merging_exclude_compaction"},
        "evaluator": {"strategy": "harbor"},
    }

    planned, _ = datasets.plan(tables)

    assert [task.runtime.workdir for task, _ in planned] == ["/", "/srv/app"]
    assert "A Harbor task always brings one" in " ".join(RuntimeSettings.model_fields["workdir"].description.split())
