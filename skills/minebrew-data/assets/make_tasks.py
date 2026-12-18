"""Write your tasks as the JSONL file MineBrew reads: one task per line.

  python3 tasks/make_tasks.py           # writes train.jsonl next to this file

Name the file in the data file of the run:

  [dataset]
  format = "jsonl"
  path = "tasks/train.jsonl"

  [evaluator]
  strategy = "command"                  # reward 1 when the task's command exits 0, else 0

A line holds what is special to one task. What it leaves out comes from the run's [runtime], [agent], [builder]
and [evaluator] tables.
"""

import json
from pathlib import Path

HERE = Path(__file__).parent

# Replace this with a loop over your own source: a folder of repos, a CSV of bug reports, a benchmark.
SOURCE = [
    {
        "id": "fizzbuzz",
        "prompt": "Write fizzbuzz.py. `python fizzbuzz.py 15` prints the first 15 lines of FizzBuzz.",
        "check": "python fizzbuzz.py 15 | paste -sd, | grep -qx "
        "1,2,Fizz,4,Buzz,Fizz,7,8,Fizz,Buzz,11,Fizz,13,14,FizzBuzz",
    },
    {
        "id": "wordcount",
        "prompt": "Write wc.py. `python wc.py FILE` prints the number of words in FILE and nothing else.",
        "check": "printf 'one two  three\\nfour\\n' > /tmp/words.txt && python wc.py /tmp/words.txt | grep -qx 4",
    },
]


def task(item: dict) -> dict:
    return {
        "instruction": item["prompt"],
        "runtime": {
            # The environment: an image Docker can pull ...
            "image": "python:3.12-slim",
            # ... or, in its place, a Dockerfile of yours, by its path from the JSONL file. Its folder is the build
            # context, and the image is named after that folder's path.
            # "dockerfile": f"envs/{item['id']}/Dockerfile",
            # Where the agent starts and the check runs. With "image" the folder is created if missing. With
            # "dockerfile", drop this line: the Dockerfile's last WORKDIR is taken.
            "workdir": "/workspace",
        },
        # This task's settings for the reward the data file names. The agent never sees them.
        "evaluator": {"config": {"command": item["check"]}},
        # What tells this task from the others, so no two tasks may have the same. It is saved with every
        # session, and a reward of your own reads it as context.task.metadata: add what it needs.
        "metadata": {"task_name": item["id"]},
    }


if __name__ == "__main__":
    out = HERE / "train.jsonl"
    out.write_text("".join(json.dumps(task(item)) + "\n" for item in SOURCE))
    print(f"{len(SOURCE)} tasks -> {out}")
