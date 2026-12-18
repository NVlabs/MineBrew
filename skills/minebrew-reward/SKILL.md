---
name: minebrew-reward
description: Chooses, writes or debugs the reward of a MineBrew run (an evaluator), which scores each agent session. Use when the user wants to grade sessions their own way, run tests the agent must not see, add a bonus or penalty, score with an LLM judge, shape an existing reward, or asks why rewards are all zero, all the same, or sessions end with "evaluator failed", even if they never say "evaluator".
compatibility: A MineBrew project folder and the mbrew CLI.
---

# Score the sessions

When an agent stops, its sandbox is still up, with everything it wrote. The evaluator looks at that state (and
at the recorded conversation, if it wants) and returns a number, the reward. The model is trained to raise that
number, so it will find whatever earns it.

On a workstation, type each `mbrew ...`, `python ...` and `apptainer ...` line of this page as
`docker exec -i -w "$PWD" minebrew <command>`, from the project folder. The `minebrew-install` skill explains
the form.

Paths on this page that start with `docs/`, `examples/` or `minebrew/` are MineBrew's own files. Read them in
a MineBrew checkout, or inside the MineBrew image under `/opt/minebrew`.

## Choose the reward

Read the project's data file (the one passed as `--data`). `[dataset] format` says where the tasks come from,
and `[evaluator]` names the reward. `mbrew help evaluator` lists the keys of that table.

```toml
[evaluator]
strategy = "command"                            # a built-in name, or "plugins/reward.py:MyReward"
config = { command = "python -m pytest -q" }    # the settings of that strategy
env = { PYTHONDONTWRITEBYTECODE = "1" }         # environment of the commands it runs
```

A task may set `config` and `env` keys of its own. They are laid over the table's key by key, and the task's
win. A JSONL line does it with
`"evaluator": {"config": {"command": "python -m pytest -q tests/test_parser.py"}}`. The Harbor reader does it
for each of its tasks, with the `[verifier.env]` of the task's `task.toml` as `env`.

Ask the user what a good session looks like, in their words, and whether the agent may see how it is checked.
Then propose the row that fits, a built-in one if it does:

| Strategy | Use it when | How it scores | `config` |
|---|---|---|---|
| `harbor` | The tasks are in Harbor's layout | After the agent stops, the task's `tests/` folder is copied in and `tests/test.sh` runs. The reward is the number it writes to `/logs/verifier/reward.txt` or `reward.json`, and 0 if it writes none or runs out of time | Set for each task by the Harbor reader |
| `command` | One shell command per task passes or fails, using only what is in the sandbox | 1 if the command exits 0 in the task's `workdir`, else 0. The agent never sees the command | `command`, `timeout` (600 seconds) |
| `session_completed` | A smoke test of everything except the reward | 1 if the agent finished without an error or a timeout, else 0 | None |
| A class of your own | Tests the agent must not see, partial credit, a bonus or penalty, a judge of your own | Your code: see below | Yours |

## Write your own

Copy `assets/reward.py` from this skill to `plugins/reward.py` in the project and adapt it. As shipped it copies
tests from a host folder into the sandbox, runs them with pytest and scores the share that passed. Ask the
user where each task's hidden tests are. Each task names that folder as `tests_dir` in its `config`, as an
absolute path every node can read (on a workstation, a folder mounted into the container at the same path),
and the task image needs pytest. Name the class by the file's path from the folder `mbrew` runs in:
`strategy = "plugins/reward.py:HiddenTests"`.

The template is for the tasks of a JSONL file. The Harbor reader gives every task `config` keys of its own
(`tests_dir`, `verifier_timeout`, and more for a task whose verifier has a container of its own), so a reward
for Harbor tasks subclasses `HarborEvaluator` (see below) or takes `**config` in `__init__`.

An evaluator subclasses `BaseTrajectoryEvaluator`:

```python
from minebrew.trajectory import BaseTrajectoryEvaluator, EvalContext, EvalResult, Trajectory

class MyReward(BaseTrajectoryEvaluator):
    def __init__(self, *, threshold: float = 0.5) -> None:     # the config keys arrive here
        self.threshold = threshold

    async def evaluate(self, trajectory: Trajectory, context: EvalContext) -> EvalResult:
        ...
        return EvalResult(outcome_reward=1.0)
```

- One object is made for each session. `[evaluator] config` and the task's own `config` keys are the keyword
  arguments of `__init__`, so an argument without a default must come from one of the two.
- `evaluate` runs in the gateway's event loop, next to the model calls of every session on that gateway, and
  a call that blocks stalls them all. `await` the sandbox, call a judge with `httpx.AsyncClient`, and move
  slow local work to `asyncio.to_thread`.
- An exception ends the session with the error `evaluator failed: ...`. Its traces get no reward and its task
  group is left out of training, so return 0 for a failure you expect. The run goes on.
- A `TimeoutError` raised by `evaluate` is read as grading that ran out of time, one from `asyncio.wait_for`
  or `asyncio.timeout` included. The session ends as a timeout with the error `eval timed out: ...`, and
  every trace gets reward 0 and is trained on. Under `rollout.drop_timeouts` the traces get no reward and the
  task group is left out. To have such a session left out in every run, catch the `TimeoutError` and raise
  another exception.

What `evaluate` has to work with:

| Name | What it is |
|---|---|
| `context.runtime` | The sandbox the agent worked in. `await runtime.exec(cmd, env=..., timeout_sec=...)` runs a shell command in the task's `workdir` and returns `stdout`, `stderr` (each `None` when empty) and `return_code` (-1 on timeout). `root=True` runs it as root. `upload_file`, `upload_dir` and `download_file` copy between host and sandbox. A file lands at the path you give, under the name you give, and a copy that fails raises |
| `context.task` | The task: `instruction`, `metadata`, and its `runtime`, `agent` and `evaluator` tables |
| `context.env` | `[evaluator] env` with the task's own `env` laid over it, which for a Harbor task is the `[verifier.env]` of its `task.toml`. Pass it to `exec` |
| `context.timeout_seconds` | Seconds left for grading: until `rollout.session_timeout` ends, or `rollout.postrun_grace` (900) from when the agent stopped, whichever is later. Grading that runs past it ends the session as a timeout with reward 0 |
| `context.artifacts_dir` | A host folder for files you write, such as a test log. It exists when `evaluate` is called, and is removed when the session ends unless the run has `--debug.keep_sessions` |
| `context.fresh_runtime` | With `refresh_runtime = true` under `[evaluator]`: a second sandbox of the task, which the agent never touched. Copy the agent's work into it yourself |
| `trajectory.traces` | The session as training traces, each with `prompt_messages`, `response_messages` and token ids. Empty when the agent made no model call |
| `trajectory.status` | `COMPLETED`, `TIMEOUT` (the session ran out of time) or `ERROR` (the agent's command failed, or it made no model call). All are graded on what the sandbox holds; `rollout.drop_timeouts` drops the timed-out ones instead |

What to return in `EvalResult`:

| Field | Meaning |
|---|---|
| `outcome_reward` | The session's score. Every trace trains on it unless `trace_rewards` is set. The Board of a training run plots its mean as `rollout/outcome_reward_mean` |
| `trace_rewards` | One number per entry of `trajectory.traces`, when training should use something other than the score. A list of another length fails the session |
| `metadata["metrics"]` | A dict of numbers. The Board of a training run plots the mean of each as `rollout/evaluation/<name>` |
| `metadata` (other keys) | Saved in the session file. Put there what explains a score: an exit code, the end of the test output |

To shape an existing reward, subclass it. `examples/skill2env/rewards.py` does it to the Harbor reward: it calls
`super().evaluate`, sets `trace_rewards` to the squared score and leaves `outcome_reward` as the raw one.

To use a secret (a judge's API key), keep it out of the files: export it in the shell that runs `mbrew`, list
its name under `[rollout] forward_env = ["JUDGE_API_KEY"]`, and read `os.environ` in the evaluator. On a
workstation that shell is the host's, and `docker exec` passes no variable on: add `-e JUDGE_API_KEY` after
`docker exec`.

## Design the reward with the user

Go through these before the first long run:

- Can the agent read or change what grades it? Tests in the task image can be read and edited. Keep them on
  the host and copy them in after the agent stops, as the template does.
- Can a session score without doing the task, for example by deleting the failing test or writing the
  expected output by hand? A test that imports the agent's code also runs it, so no check inside the agent's
  sandbox is cheat-proof: the template gives the full score to a session that leaves a `pytest.py` in the
  task's workdir which prints `5 passed`. Read the highest-scoring sessions of the first runs.
- Does the score spread? The shipped recipes compare the sessions of one task with each other, and drop a
  task group whose sessions all scored the same. Partial credit (the share of tests passed) helps on hard
  tasks. Aim for tasks the current model solves some of the time.
- Is what the traces train on between 0 and 1? The shipped recipes also drop a group whose mean reward is 0
  or less, or 1 or more. Both checks read the reward of each session's last trace, so a bonus or penalty in
  `trace_rewards` counts. For another range, change
  `algo.dynamic_filtering_range` in the recipe.
- Is it the same every time? A flaky test teaches noise.

## Check it

1. Load it. This takes seconds and needs no GPU. The `tasks` line fails with the reason when the file or the
   class does not load, when a task's `config` does not fit `__init__`, or when `__init__` raises:

   ```bash
   mbrew doctor --harness H.toml --data D.toml --recipe R.toml     # the project's three files
   ```

   It builds one reward for each set of `config` keys, from the first task that has them. A wrong value in a
   later task, such as a `tests_dir` that does not exist, shows in step 3 as `evaluator failed`.

2. Grade by hand: run what the reward runs in one task's image, in three states. Your shell has no terminal,
   so start the image in the background and send it commands. For the template:

   ```bash
   docker run -d --name grade -w <workdir> <image> sleep infinity
   docker cp /abs/path/of/tests/. grade:/tests
   docker exec grade bash -c 'python -m pytest -q /tests'    # the template's command, in the task's workdir
   docker rm -f grade
   ```

   The states are the untouched image, the task solved by hand, and a cheat from the list above. Start a new
   container for each, and put its files in the workdir with `docker cp` or `docker exec` before the grading
   command. The template's score is the share of tests that pytest's last line counts as passed. The
   untouched image must score 0 and the solved one the full score. A cheat that scores is a hole: close it in
   the reward, or, for one that no check inside the sandbox can close (the `pytest.py` above), tell the user
   and look for it in the first sessions.

   The image of an Apptainer run is a SIF file, which is read-only, so each state is one command (the
   untouched state has only its pytest part). `--writable-tmpfs` lets it write for as long as it runs, and
   `--no-mount home,cwd,tmp` keeps out your home folder, the project folder and the `/tmp` of where the
   command runs, as a session does:

   ```bash
   apptainer exec --writable-tmpfs --no-mount home,cwd,tmp --bind /abs/path/of/tests:/tests \
     --pwd <workdir> <file.sif> bash -c '<commands that solve or cheat>; python -m pytest -q /tests'
   ```

   `<workdir>` is the task's `runtime.workdir`. A JSONL line that names a `runtime.dockerfile` and no
   `workdir` takes the Dockerfile's last `WORKDIR`. Before a first launch `<image>` is the task's
   `runtime.image`. A task that names a `runtime.dockerfile` has no image yet: ask the user to build it
   (`docker build -t grade-task -f <the Dockerfile> <its folder>`), or do this step after step 3. After a
   launch, `tasks.jsonl` in the run folder names each task's image under `runtime.image`, as a Docker tag or
   a SIF file.

3. Run real sessions, without training. This loads the model on the serving GPUs and builds the task images,
   so ask the user first:

   ```bash
   mbrew rollout --harness H.toml --data D.toml --recipe R.toml \
     --data.max_samples 4 --rollout.n_samples_per_task 2 --debug.keep_sessions
   ```

   Before it closes its gateways, the run prints one line: how the sessions ended and the mean
   `outcome_reward` of the graded ones:

   `[rollout] 8 sessions: 6 COMPLETED, 1 ERROR, 1 TIMEOUT. Mean reward 0.429 over the 7 graded.`

   A session is not graded when the reward raised, or when the session failed before the reward ran.

   Each session is saved as `outputs/rollout/<run>/rollouts/task_<id>/ses_<id>.json`, where `<run>` is named
   after the three files, with what the reward returned under `trajectory.metadata.evaluation`.
   `--debug.keep_sessions` keeps each session's working folder under
   `outputs/rollout/<run>/rollouts/sessions/` (or under `rollout.session_dir`, when the recipe sets it), with
   what the reward wrote in `artifacts/`. The folder is named `session-<id>-<random>`, with the `<id>` of the
   session's file. On a workstation it belongs to root. Where the host user gets `Permission denied`, put
   `docker exec -i -w "$PWD" minebrew` in front of the `ls` and `cat` that read it. The Board lists sessions
   of training steps only, so print each session's score and error from the project folder:

   ```bash
   python - <<'EOF'
   import glob, json

   for path in sorted(glob.glob("outputs/rollout/*/rollouts/task_*/ses_*.json")):
       session = json.load(open(path))
       evaluation = session["trajectory"]["metadata"].get("evaluation", {})
       print(session["status"], evaluation.get("outcome_reward"), session["error"], path)
   EOF
   ```

   `mbrew rollout` skips a task that has a saved session in the run folder, unless every one of them ended in
   ERROR. After a change to the reward, add `--out outputs/rollout/<a new name>` to the command. The snippet
   reads every folder under `outputs/rollout/`, and the path at the end of each line says which run a session
   is from.

| Symptom | Likely cause |
|---|---|
| "Task ...: Cannot load evaluator ..." | The message ends with the error. `FileNotFoundError` is a wrong path (it is taken from the folder `mbrew` runs in), `AttributeError` a wrong class name. Any other was raised by the file while it loaded |
| "Task ...: ... unexpected keyword argument" | A `config` key that `__init__` does not take |
| "Task ...: ... missing 1 required keyword-only argument: 'tests_dir'" | A task without a `config` key that `__init__` needs. The message names the keys |
| "Task ...:" then an error of the reward's own, such as "FileNotFoundError: tests_dir is not a folder: ..." | `__init__` raised, for the first task with those `config` keys |
| Sessions end with "evaluator failed: ..." | `__init__` or `evaluate` raised for that session. The text after the colon is the exception |
| Sessions end with "eval timed out" and reward 0 | Grading ran past `context.timeout_seconds`: make it faster or raise `rollout.postrun_grace`. Or the reward raised a `TimeoutError` of its own, as `swebench_harness` does when its tests run past its `test_timeout`: then the reward's own time limit is the one to raise |
| "evaluator returned N trace_rewards but trajectory has M traces" | `trace_rewards` needs one entry per trace |
| Reward 0 everywhere | The grading command fails for its own reasons: no test runner in the image, a wrong path. `command`, `harbor` and the template save the end of its output as `output_tail` in the session file, and `harbor` also `verifier_exit_code` and `verifier_timeout`. The whole output is a log in the session's `artifacts/` folder, kept only with `--debug.keep_sessions` |
| Every session of a task scores the same | The task is too easy or too hard for this model, or the reward gives no partial credit. The shipped recipes drop such groups and count them as `rollout/dropped/dynamic_filter` |
| Reward differs between identical sessions | A test depends on time, network or leftover state |
