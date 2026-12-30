"""The clm_deepresearch example: its harness, its tasks, the commands of its sandbox and its reward."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from minebrew.datasets import READERS
from minebrew.harness import AgentSpec, create_harness
from minebrew.trajectory import EVALUATORS
from minebrew.trajectory.models import Trace, Trajectory

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/clm_deepresearch"
ANSWER = {"role": "assistant", "content": "It was Ada Lovelace."}


def test_the_harness_is_pi_with_pi_clm_beside_it() -> None:
    settings = {"clm": {"steering": "house"}}
    spec = AgentSpec(harness=f"{EXAMPLE}/pi_clm.py:PiClmHarness", model_name="openai/policy", settings=settings)
    harness, commands = create_harness(spec), []

    async def run(command: str) -> SimpleNamespace:
        commands.append(command)
        return SimpleNamespace(return_code=0, stderr=None)

    asyncio.run(harness.setup(SimpleNamespace(spec=SimpleNamespace(skills=None), exec=run)))

    assert '"steering": "house"' in commands[0] and f"{harness.home}/pi-clm/settings.json" in commands[0]
    assert f"ln -sfn {harness.prefix}/pi-clm {harness.home}/extensions/pi-clm" in commands[0]
    assert "pi-coding-agent@1.8.0" in harness.install_command()
    assert f"{harness.prefix}/bin/pi" in harness.run_steps("Go.")[0].command


@pytest.fixture
def dataset(tmp_path) -> dict:
    rows = {
        "web": [{"id": "web-1", "question": "Who?", "answer": "Ada"}],
        "science": [{"id": "s-1", "question": "Why?", "rubrics": []}],
    }
    (tmp_path / "bm25").mkdir()
    for partition, questions in rows.items():
        (tmp_path / partition).mkdir()
        (tmp_path / partition / "questions.jsonl").write_text("".join(json.dumps(row) + "\n" for row in questions))
        (tmp_path / "bm25" / f"{partition}.db").touch()
    return {"path": str(tmp_path), "partitions": list(rows)}


def test_a_task_searches_its_own_partition_and_never_holds_its_answer(dataset, tmp_path) -> None:
    pairs = READERS.resolve(f"{EXAMPLE}/tasks.py:read")(dataset)
    tasks = {task["metadata"]["task_name"]: task for task, _ in pairs}

    assert tasks["web-1"]["runtime"]["env"] == {"CORPUS": "/corpus/web.db"}
    assert tasks["web-1"]["runtime"]["volumes"] == [f"{tmp_path}/bm25:/corpus:ro"]  # not the question files
    assert "Ada" not in tasks["web-1"]["instruction"]
    assert tasks["web-1"]["evaluator"]["config"] == {"question": "Who?", "answer": "Ada"}
    assert tasks["s-1"]["evaluator"]["config"] == {"question": "Why?", "rubrics": []}


def test_a_partition_without_an_index_stops_the_launch(dataset) -> None:
    with pytest.raises(SystemExit, match="No index at .*finance.db"):
        READERS.resolve(f"{EXAMPLE}/tasks.py:read")({**dataset, "partitions": ["finance"]})


@pytest.fixture
def corpus(tmp_path):
    """Runs a command of the sandbox over three documents, built as ``build_index.py`` builds them."""
    parquet = pytest.importorskip("pyarrow.parquet")
    import pyarrow

    folder = tmp_path / "web" / "corpus"
    folder.mkdir(parents=True)
    rows = [
        {"id": 1, "url": "https://a.org/Ada_(poet)", "contents": "# Ada\nShe wrote the first program."},
        {"id": 2, "url": "https://b.org/engines", "contents": "Engines\nSteam engines and programs of the time."},
        {"id": 3, "url": "https://huggingface.co/leak", "contents": "Ada answers"},
    ]
    parquet.write_table(pyarrow.Table.from_pylist(rows), folder / "part-0.parquet")
    subprocess.run([sys.executable, EXAMPLE / "build_index.py", tmp_path], check=True, capture_output=True)

    def run(name: str, *words: str) -> subprocess.CompletedProcess:
        env = {**os.environ, "CORPUS": str(tmp_path / "bm25/web.db")}
        return subprocess.run(
            [sys.executable, EXAMPLE / "sandbox" / name, *words], env=env, capture_output=True, text=True
        )

    return run


def test_search_lists_the_best_match_first_and_browse_prints_it(corpus) -> None:
    if not sqlite3.connect(":memory:").execute("SELECT sqlite_compileoption_used('ENABLE_FTS5')").fetchone()[0]:
        pytest.skip("this Python's SQLite has no FTS5")

    listed = corpus("search", 'who wrote "programs", Ada?').stdout.splitlines()

    assert listed[:3] == ["1. # Ada", "   https://a.org/Ada_(poet)", "   # Ada She wrote the first program."]
    assert listed[3] == "2. Engines" and len(listed) == 6  # nothing of huggingface.co
    assert corpus("browse", "https://a.org/Ada%20(poet)/").stdout == "# Ada\nShe wrote the first program.\n"
    assert "Not in the collection" in corpus("browse", "https://c.org").stderr
    assert "No document matches" in corpus("search", "zebra").stdout
    assert corpus("search", "the of").returncode == 1


@pytest.fixture
def grade(monkeypatch):
    """Grades a message with the judge's replies played back. An integer is an HTTP status."""
    judge = EVALUATORS.resolve(f"{EXAMPLE}/rewards.py:Judge")
    module, client = sys.modules[judge.__module__], httpx.AsyncClient
    monkeypatch.setenv("JUDGE_URL", "http://judge:8100/v1/")

    def run(config: dict, replies: list, message: dict = ANSWER, finish: str = "stop", prompt: str = "Who?"):
        def answer(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == "http://judge:8100/v1/chat/completions"
            reply = replies.pop(0)
            if isinstance(reply, int):
                return httpx.Response(reply)
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": reply}}]})

        async def no_wait(seconds: float) -> None: ...

        opened = SimpleNamespace(
            AsyncClient=lambda **options: client(transport=httpx.MockTransport(answer), **options),
            HTTPError=httpx.HTTPError,
        )
        monkeypatch.setattr(module, "httpx", opened)
        monkeypatch.setattr(module, "asyncio", SimpleNamespace(sleep=no_wait))
        asked = [{"role": "user", "content": [{"type": "text", "text": prompt}]}]
        trace = Trace(prompt_messages=asked, response_messages=[message], finish_reason=finish)
        context = SimpleNamespace(task=SimpleNamespace(metadata={"partition": "web"}))
        evaluator = judge(question="Who?", **config)
        result = asyncio.run(evaluator.evaluate(Trajectory(status="COMPLETED", traces=[trace]), context))
        assert not replies  # the judge was asked as often as expected
        return result

    return run


EXTRACTED = "<explanation>e</explanation>\n<extracted_answer>Ada Lovelace</extracted_answer>"


@pytest.mark.parametrize(
    ("replies", "reward"),
    [
        ([EXTRACTED, "<judgement>yes</judgement>"], 1.0),
        ([EXTRACTED, "<judgement>Answer: no</judgement>"], 0.0),
        (["<extracted_answer>None</extracted_answer>"], 0.0),
        ([503, "no tags", EXTRACTED, 500, "<judgement>Yes</judgement>"], 1.0),  # asked again
    ],
)
def test_an_answer_is_extracted_then_compared_with_the_reference(grade, replies, reward) -> None:
    result = grade({"answer": "Ada Lovelace"}, replies)

    assert result.outcome_reward == reward
    assert result.metadata["metrics"]["reward_web"] == reward


def test_a_judge_that_never_answers_gives_no_reward_at_all(grade) -> None:
    with pytest.raises(RuntimeError, match="the judge gave no verdict in 8 attempts"):
        grade({"answer": "Ada"}, [503] * 8)


@pytest.mark.parametrize(
    ("message", "finish"),
    [
        ({**ANSWER, "tool_calls": [{"function": {"name": "bash"}}]}, "stop"),
        (ANSWER, "length"),
        ({"role": "assistant"}, "stop"),
    ],
)
def test_a_session_that_ends_without_an_answer_scores_zero_unjudged(grade, message, finish) -> None:
    result = grade({"answer": "Ada"}, [], message, finish)

    assert (result.outcome_reward, result.metadata["metrics"]["answered"]) == (0.0, False)


@pytest.mark.parametrize(
    ("labels", "reward"),
    [(("pass", "pass", "fail"), 1.0), (("pass", "fail", "pass"), 0.25), (("fail", "fail", "pass"), 0.0)],
)
def test_rubrics_score_their_weight_and_a_penalty_takes_away_from_it(grade, labels, reward) -> None:
    rubrics = [{"text": "a", "weight": 10}, {"text": "b", "weight": 10}, {"text": "wrong", "weight": -5}]
    judgments = {str(index): {"feedback": "f", "label": label} for index, label in enumerate(labels)}

    reply = json.dumps(judgments).replace('"f"', '"two\nlines"')  # as vLLM's JSON mode lets through
    assert grade({"rubrics": rubrics}, [reply]).outcome_reward == reward


def test_the_edits_of_the_context_are_counted(grade) -> None:
    prompt = "[LIVE CONTEXT] Applied revision 3; estimated tokens 9000→4000."

    assert (
        grade({"answer": "Ada"}, ["<extracted_answer>None</extracted_answer>"], prompt=prompt).metadata["metrics"][
            "context_edits"
        ]
        == 3
    )
