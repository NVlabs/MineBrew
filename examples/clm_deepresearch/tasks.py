"""The tasks of DR Tulu 2, whose three environments are read as one dataset: web, finance and science.

A data file names the reader by path, relative to where ``mbrew`` runs:

  [dataset]
  format = "examples/clm_deepresearch/tasks.py:read"
  path = "data/dr-tulu2"

``path`` holds one folder per partition with its ``questions.jsonl``, and ``bm25/<partition>.db``, the indexes that
``build_index.py`` writes. A sandbox sees the indexes only: the answers are in the question files.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from minebrew.datasets import Environment
from minebrew.datasets.images import last_workdir

PARTITIONS = ("web", "finance", "science")
SANDBOX = Path(__file__).with_name("sandbox")
PROMPT = """\
You are a deep research agent. Answer the question below from a collection of documents, which you reach with two \
commands of the bash tool:

- `search "<query>"` lists the ten documents that match best, each with its title, its URL and its first words. This \
is only a lead.
- `browse <url>` prints the text of a document. Documents can be long and the output of a command is cut to 10,000 \
characters, so select what you need: `browse <url> | rg -n -i '<pattern>'`, or `browse <url> | head -n 80` for a \
first look.

The collection is the only source: there is no web access. Read a document before you rely on it, search again with \
other words when a lead goes nowhere, and check each part of the question. When you have the evidence, or cannot find \
more, answer the question in a message without a tool call. That message is all that is graded, so give the complete \
answer in it.

Question:
{question}"""


def read(dataset: dict, limit: int | None = None) -> list[tuple[dict, Environment]]:
    """The tasks of every partition in one fixed random order, so that a limit takes some of each."""
    root = Path(dataset["path"]).expanduser().resolve()
    dockerfile = (SANDBOX / "Dockerfile").read_text()
    environment = Environment("clm-deepresearch", dockerfile, SANDBOX)
    tasks = []
    for partition in dataset.get("partitions", PARTITIONS):
        index = root / "bm25" / f"{partition}.db"
        if not index.is_file():
            raise SystemExit(f"No index at {index}. Write it with examples/clm_deepresearch/build_index.py")
        for line in (root / partition / "questions.jsonl").read_text().splitlines():
            row = json.loads(line)
            graded_by = {key: row[key] for key in ("question", "answer", "rubrics") if key in row}
            tasks.append(
                {
                    "instruction": PROMPT.format(question=row["question"]),
                    "runtime": {
                        "workdir": last_workdir(dockerfile),
                        "volumes": [f"{index.parent}:/corpus:ro"],
                        "env": {"CORPUS": f"/corpus/{partition}.db"},
                    },
                    "evaluator": {"config": graded_by},
                    "metadata": {"task_name": row["id"], "partition": partition},
                }
            )
    random.Random(0).shuffle(tasks)
    return [(task, environment) for task in tasks[:limit]]
