import json

import pytest

from minebrew.datasets import read_jsonl, write_jsonl

_TASK = {
    "runtime": {"image": "task:latest"},
    "agent": {"harness": "codex"},
    "evaluator": {"strategy": "session_completed"},
}


def _write(path, rows):
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n\n")
    return str(path)


def test_a_file_holds_one_task_per_line(tmp_path):
    path = _write(tmp_path / "tasks.jsonl", [{"instruction": f"Fix {name}", **_TASK} for name in "abc"])

    tasks = read_jsonl(path)

    assert [task.instruction for task in tasks] == ["Fix a", "Fix b", "Fix c"]
    assert tasks[0].runtime.image == "task:latest"
    assert len(read_jsonl(path, 2)) == 2


def test_written_tasks_read_back_the_same(tmp_path):
    tasks = read_jsonl(_write(tmp_path / "tasks.jsonl", [{"instruction": f"Fix {name}", **_TASK} for name in "ab"]))

    write_jsonl(tasks, tmp_path / "run" / "tasks.jsonl")

    assert read_jsonl(tmp_path / "run" / "tasks.jsonl") == tasks


def test_a_line_that_is_not_a_complete_task_is_named(tmp_path):
    whole = {"instruction": "Fix a", **_TASK}

    with pytest.raises(SystemExit, match=r"^Task 2 of .*tasks.jsonl: instruction: Field required$"):
        read_jsonl(_write(tmp_path / "tasks.jsonl", [whole, _TASK]))
    with pytest.raises(SystemExit, match=r"^Task 1 of .*tasks.jsonl: level: Extra inputs are not permitted$"):
        read_jsonl(_write(tmp_path / "tasks.jsonl", [{**whole, "level": "hard"}]))
    (tmp_path / "tasks.jsonl").write_text('{"instruction": "Fix a",\n')
    with pytest.raises(SystemExit, match=r"^Task 1 of .*tasks.jsonl: Invalid JSON: "):
        read_jsonl(tmp_path / "tasks.jsonl")


def test_a_file_that_is_not_text_is_rejected(tmp_path):
    (tmp_path / "tasks.jsonl").write_bytes(b"\x1f\x8b\x08\x00")  # as a gzip file starts

    with pytest.raises(SystemExit, match=rf"^{tmp_path}/tasks.jsonl is not a text file of JSON lines\. "):
        read_jsonl(tmp_path / "tasks.jsonl")


@pytest.mark.parametrize(
    "agent,said",
    [
        ({"harnes": "pi"}, "agent.harness: Field required; agent.harnes: Extra inputs are not permitted"),
        (
            [{"harness": "pi"}, {"harnes": "pi"}],
            "agent.1.harness: Field required; agent.1.harnes: Extra inputs are not permitted",
        ),
        (
            {"harness": "shell"},
            'agent: Value error, agent.custom_shell goes with agent.harness = "shell", and only with it',
        ),
        ([], "agent: List should have at least 1 item after validation, not 0"),
        ("pi", "agent: Input should be an object"),
        ({"harness": "pi", "mcp_servers": "x"}, "agent.mcp_servers: Input should be a valid array"),
    ],
    ids=["a table", "a table of a pool", "a table that breaks a rule", "a pool of none", "neither", "a list inside"],
)
def test_a_mistake_in_the_agent_of_a_line_is_named_once_under_agent(tmp_path, agent, said):
    path = _write(tmp_path / "tasks.jsonl", [{"instruction": "Fix a", **_TASK, "agent": agent}])

    with pytest.raises(SystemExit) as refusal:
        read_jsonl(path)
    assert str(refusal.value) == f"Task 1 of {path}: {said}"
