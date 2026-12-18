# Extending MineBrew

Select a built-in plugin or point the corresponding TOML key at your code.

| What | TOML key | Built in | Yours is |
|---|---|---|---|
| Dataset reader | `[dataset] format` | `harbor`, `jsonl` | a function |
| Harness | `[agent] harness` | `pi`, `codex`, `claude_code`, `hermes`, `opencode`, `opencode_v2`, `gemini_cli`, `qwen_code`, `openhands_sdk`, `mini_swe_agent`, `openclaw`, `shell` | a `BaseHarness` |
| Trajectory builder | `[builder] strategy` | `per_request`, `prefix_merging`, `prefix_merging_exclude_compaction` | a `BaseTrajectoryBuilder` |
| Evaluator | `[evaluator] strategy` | `harbor`, `command`, `session_completed` | a `BaseTrajectoryEvaluator` |
| Runtime | `[runtime] backend` | `docker`, `apptainer`, `agentenv` | a `BaseRuntime` |

`mbrew help builder` says what each built-in builder does. The
[`minebrew-reward`](../skills/minebrew-reward/SKILL.md) skill has a table of the built-in evaluators.

## Naming a plugin

```toml
strategy = "command"                          # a built-in name
strategy = "my_package.rewards:HiddenTests"   # a class in an installed package
strategy = "plugins/reward.py:HiddenTests"    # a class in a file, relative to where mbrew runs
```

- Nothing is registered and nothing is installed. A file path is enough.
- A file plugin imports a helper file that sits next to it by its plain name: `import scoring` for
  `plugins/scoring.py`. The whole run shares these names and an installed module wins over a helper, so give a
  helper a name that no installed module and no other plugin folder has.
- On a cluster the file must be at the same path on every node.
- `[builder] config` and `[evaluator] config` arrive as the keyword arguments of `__init__`.
- MineBrew checks plugin imports, base classes and constructor arguments before building images.
  An error names the task and the failing plugin.

  ```text
  Task bug-1: Cannot load evaluator '/project/plugins/reward.py:TestsPass': ModuleNotFoundError: No module named 'scoring'
  Task bug-1: TestsPass.__init__() got an unexpected keyword argument 'comand'
  Task bug-1: per_request takes no options: remove keep from [builder] config
  Task bug-1: RuntimeError: no API key in JUDGE_KEY
  ```

- Check the same plugins without launching a run.

  ```bash
  mbrew doctor --harness h.toml --data d.toml --recipe r.toml
  ```

## An evaluator: your reward

The evaluator runs on the gateway after the agent finishes. It can still run commands in the sandbox
through `context.runtime`.

```python
from minebrew.trajectory import BaseTrajectoryEvaluator, EvalContext, EvalResult, Trajectory


class TestsPass(BaseTrajectoryEvaluator):
    def __init__(self, *, command: str = "pytest -q") -> None:
        self.command = command

    async def evaluate(self, trajectory: Trajectory, context: EvalContext) -> EvalResult:
        result = await context.runtime.exec(self.command, env=context.env, timeout_sec=context.timeout_seconds)
        return EvalResult(outcome_reward=float(result.return_code == 0))
```

```toml
[evaluator]
strategy = "plugins/reward.py:TestsPass"
config = { command = "pytest -q tests/" }
```

`trajectory.traces` holds what the agent said and did, as `prompt_messages` and `response_messages`. What
`context` holds:

| Field | What it is |
|---|---|
| `task` | The task as this session ran it: `instruction`, `metadata`, and its `runtime`, `agent` and `evaluator` tables |
| `runtime` | The sandbox the agent worked in, still up: `exec`, `upload_file`, `upload_dir`, `download_file` |
| `fresh_runtime` | With `refresh_runtime = true` under `[evaluator]`, a second sandbox of the task that the agent never touched |
| `session_id` | The session's id, as in the name of its file, `ses_<session id>.json` |
| `session_dir` | The session's folder on the host. The `docker` and `apptainer` backends mount it in the sandbox at `/minebrew/session`. Other backends do not, so hand a file to a sandbox with `upload_file` |
| `artifacts_dir` | A host folder for what the evaluator writes, inside `session_dir`. It exists when `evaluate` is called, and so does `context.fresh_runtime.artifacts_dir`. The folder is removed with the session unless the run has `--debug.keep_sessions` |
| `agent_result` | How the agent's process ended: `status` (`completed`, `failed` or `timeout`), `return_code`, `error` |
| `timeout_seconds` | What is left of the session's time, in seconds. Always a number |
| `env` | The `env` table under `[evaluator]`, with the task's own keys laid over it |

What to return:

- `EvalResult(outcome_reward=x)` gives every trace of the session the reward `x`.
- `trace_rewards=[...]`, one number per trace, sets each trace's own reward. The Board then plots both:
  `outcome_reward` as `rollout/outcome_reward_mean`, and what the traces train on as `rollout/reward_mean`.
- Numbers under `metadata["metrics"]` become curves on the Board, as `rollout/evaluation/<name>`.
- An exception fails that session with `evaluator failed: ...` as its error. Its traces get no reward, so its
  whole task group is left out of training. The run goes on. Return 0 for a failure you expect.
- A `TimeoutError` raised by `evaluate`, one from `asyncio.wait_for` or `asyncio.timeout` included, is read as
  grading that ran out of time. The session ends as `TIMEOUT` with `eval timed out: ...`, and every trace gets
  reward 0 and is trained on. With `rollout.drop_timeouts` the traces get no reward and the task group is left
  out. To have such a session left out in every run, catch the error and raise another.

`evaluate` runs on the gateway's event loop, next to the model calls of every session that gateway is running.
A call that blocks stalls them all: `await` the sandbox and any HTTP call, and move slow local work to
`asyncio.to_thread`.

Keep API keys in the launcher environment. List their names in `rollout.forward_env` and read them
with `os.environ` in the evaluator. Values in `[evaluator.env]` are written to the task file and can reach
sandbox commands.

To shape an existing reward, subclass it: `Square` in
[`examples/skill2env/rewards.py`](../examples/skill2env/rewards.py) trains on the squared Harbor score.
[`skills/minebrew-reward/assets/reward.py`](../skills/minebrew-reward/assets/reward.py) is a longer template
that runs hidden tests.

## A harness: your agent

A harness installs and starts your agent. Point the agent's model client at the gateway to record its calls.

```python
import shlex

from minebrew.harness import BaseHarness, ExecInput, install


class MyAgent(BaseHarness):
    NAME = "my_agent"
    VERSION = "1.4.2"

    def install_command(self) -> str:
        steps = [
            *install.node(),                                               # a private Node under self.prefix
            install.npm_package("my-agent", self.version),
            install.node_launcher("my-agent", "my-agent", "dist/cli.js"),  # -> {prefix}/bin/my-agent
        ]
        return install.ensure(self.prefix, steps, needs=["libstdc++"])  # Node needs it, and Alpine images lack it

    def run_steps(self, instruction: str) -> list[ExecInput]:
        return [ExecInput(command=f"{self.prefix}/bin/my-agent --prompt {shlex.quote(instruction)}")]
```

```toml
[agent]
harness = "plugins/harness.py:MyAgent"
model_name = "policy"           # optional: self.model_name

[agent.settings]
max_turns = 200                 # any key of your own: self.settings["max_turns"]
```

| Member | When it runs | What it does |
|---|---|---|
| `NAME`, `VERSION` | | Name the install folder, `self.prefix`: `/opt/minebrew/<NAME>-<VERSION>` |
| `install_command()` | When a task image is built | Returns shell that installs the agent under `self.prefix`, or `None` when there is nothing to install |
| `setup(runtime)` | In each session, before the agent | Per-session files. `self.copy_skills(runtime, dir)` hands over the task's skills |
| `run_steps(instruction)` | In each session | Returns the commands that run the agent, in order. They run in the task's `workdir` |

- The agent's process finds `OPENAI_BASE_URL`, `ANTHROPIC_BASE_URL` and `GOOGLE_API_URL` pointing at the
  gateway, each with its key: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`. The key is the session's
  id, and the gateway answers any other key with 401 `unknown session`. The gateway speaks OpenAI chat
  completions and responses, Anthropic messages and Google generate-content.
- For an agent that reads its endpoint from a config file, `write_config(path, text)` returns the shell that
  writes the file. Run it in a run step before the agent's command, with `GATEWAY_URL` in the text where the URL
  goes. It becomes the gateway's OpenAI URL, which ends in `/v1`. The key is not filled in: have the agent read
  it from its variable. Both names come from `minebrew.harness`.
- `version`, `context_window` and `vision` under `[agent.settings]` are read by `BaseHarness` itself, as
  `self.version`, `self.context_window` and `self.vision`. `version` replaces `VERSION`. The engine's context,
  `data.max_len`, is derived as the largest `context_window` of the run plus `rollout.max_new_tokens`. Under a
  recipe that writes `data.max_len`, the launch refuses a `context_window` above
  `data.max_len - rollout.max_new_tokens`.
- `self.mcp_servers` is a list with one object for each `[[agent.mcp_servers]]` table of the run. Read a server's
  fields as attributes: `server.name`, `server.transport`, and `server.command` and `server.args`, or
  `server.url`. Nothing else hands them to the agent: a harness whose agent takes tool servers writes them into
  the agent's config.
- `self.home` is a folder for the agent's config and state, `/minebrew/session/<NAME>`: one per session. It is
  outside the task's `workdir`, unless that is `/` or the task has none and so runs in `/minebrew/session`.
- The text of `install_command()` is part of every task image's name. Change it and the images are built again.
- The same shell runs again when each session starts, so it must do nothing once the agent is installed.
  `install.ensure` takes care of that.
- A Python agent takes these steps: `[*install.uv_python("my-agent==1.4.2"), install.venv_launcher("my-agent")]`.
- An agent that the task images already hold needs no class. `harness = "shell"` runs the command in
  `agent.custom_shell.command`, with the instruction in `$MINEBREW_INSTRUCTION`.

[`skills/minebrew-harness/assets/harness.py`](../skills/minebrew-harness/assets/harness.py) is a complete
template.

## A dataset reader: your tasks

A reader is a function. It gets the `[dataset]` table and a task limit, and returns one pair per task: the
task's own fields, and the environment its image is built from. This one reads a folder that holds one folder
per bug, each with a `bug.json` and a `Dockerfile`:

```python
import json
from pathlib import Path

from minebrew.datasets import Environment


def read(dataset: dict, limit: int | None = None) -> list[tuple[dict, Environment]]:
    tasks = []
    for folder in sorted(Path(dataset["path"]).resolve().iterdir())[:limit]:
        bug = json.loads((folder / "bug.json").read_text())
        task = {
            "instruction": bug["report"],
            "runtime": {"workdir": "/repo"},
            "evaluator": {"config": {"command": bug["test_command"]}},
            "metadata": {"task_name": folder.name},
        }
        tasks.append((task, Environment(folder.name, (folder / "Dockerfile").read_text(), folder)))
    return tasks
```

```toml
[dataset]
format = "plugins/bugs.py:read"
path = "data/bugs"            # any key besides format is passed to the reader
```

- What a task leaves out comes from the run's `[runtime]`, `[agent]`, `[builder]` and `[evaluator]` tables.
  Inside `runtime.env`, `evaluator.env` and `evaluator.config` the two are joined key by key, and the run's
  `runtime.prepare` steps run before the task's own.
- `Environment(name, dockerfile, context)` takes the Dockerfile's text and its build folder.
  `Environment.published("python:3.12")` starts from an image that can be pulled.
- The task's `workdir` must exist in its image, and the image needs bash: every command of a session runs with
  it. The build checks both.
- `metadata` is saved with every session, and `mbrew rollout` tells by it which tasks already have a session.
  Give every task a `task_name` of its own: the doctor and the launch refuse a task with no `metadata`, or with
  the `metadata` of an earlier task.
- A reader that fails stops the doctor and the launch with one line. These are the lines for a reader that
  raises (the error's type comes first unless it is a `ValueError` or a `TypeError`), one that returns anything
  but pairs, such as nothing or a bare dict per task, one that returns no tasks, and a file that does not load:

  ```text
  [dataset] format plugins/bugs.py:read: KeyError: 'report'
  [dataset] format plugins/bugs.py:read must return one (task, Environment) pair per task, the task a dict
  [dataset] format plugins/bugs.py:read returned no tasks
  [dataset] format: Cannot load dataset format 'plugins/bugs.py:read': ModuleNotFoundError: No module named 'yaml'
  ```

- For most datasets no reader is needed: write a JSONL file, one task per line. The
  [`minebrew-data`](../skills/minebrew-data/SKILL.md) skill shows how.

## A trajectory builder

A builder turns the model calls of a session into the traces that are trained on. The three built-in ones cover
the usual choices. To change what one returns, subclass it:

```python
from minebrew.trajectory import CompletionSession, Trajectory
from minebrew.trajectory.builder.per_request import PerRequestBuilder


class LastCalls(PerRequestBuilder):
    """Train on the last `keep` model calls of a session."""

    def __init__(self, *, keep: int = 8) -> None:
        self.keep = keep

    async def build(self, session: CompletionSession) -> Trajectory:
        trajectory = await super().build(session)
        return trajectory.model_copy(update={"traces": trajectory.traces[-self.keep :]})
```

```toml
[builder]
strategy = "plugins/builder.py:LastCalls"
config = { keep = 4 }
```

- `session.completions` holds the calls in order. Each has the `request`, in OpenAI chat format, and the
  engine's `response` with the token ids and log-probabilities.
- A trace holds `prompt_ids` and `response_ids`. `loss_mask` has a 1 for each response token to train on, and
  `response_logprobs` the log-probability it was sampled with.
- For a builder from scratch, subclass `BaseTrajectoryBuilder` and read
  `minebrew/trajectory/builder/per_request.py` first. It is the shortest one. A builder without an `__init__`
  takes no options, so a key under `[builder] config` stops the launch.

## A runtime

A runtime starts one sandbox per session and runs commands in it.

```python
from minebrew.runtime import BaseRuntime, ExecResult


class MyRuntime(BaseRuntime):
    OPTIONS = ("region",)  # the keys of a task's runtime.options this backend reads, as self.spec.options

    async def start(self) -> None: ...  # start a sandbox from self.spec.image
    async def stop(self) -> None: ...  # remove it
    async def exec(self, command, *, cwd=None, env=None, timeout_sec=None, root=False) -> ExecResult: ...
    async def upload_file(self, local_path: str, remote_path: str) -> None: ...
    async def upload_dir(self, local_path: str, remote_path: str) -> None: ...
    async def download_file(self, remote_path: str, local_path: str) -> None: ...
```

- `exec` returns `ExecResult(stdout=..., stderr=..., return_code=...)`, with `return_code=-1` for a command that
  ran past `timeout_sec`. Without `cwd` it runs in `self.spec.workdir`, or in `/minebrew/session` when the task
  names none.
- The sandbox needs a writable `/minebrew/session` with `logs/agent/` and `artifacts/` in it: harnesses keep the
  agent's files there. The `docker` and `apptainer` backends mount the host folder `self.session_dir` at that
  path.
- `upload_file` and `download_file` get the file's full path on the other side. The file lands there whatever
  its name was, and missing parent folders are made. The built-in backends keep the file's mode, except
  `agentenv` on a download, and copy a folder that is handed to `upload_file`. `docker` also opens an uploaded
  file to every user when the image's user is not the launcher's. `download_file` is for one file.
- The built-in evaluators hand their files to a sandbox through these methods, so they grade on a backend
  that does not mount the session folder.
- The agent must reach `self.gateway_url` from inside the sandbox.
- `supports_gpus`, `supports_cpu_limits`, `supports_memory_limits` and `can_disable_internet` are false until
  you override them. A task that asks for one the backend lacks fails when its session starts.
- A key under a task's `runtime.options` that `OPTIONS` does not list stops the launch.
- `minebrew/runtime/docker.py` is a full backend to copy from.

Name the backend under `[runtime]`, with the options it reads:

```toml
[runtime]
backend = "plugins/runtime.py:MyRuntime"
options = { region = "us-west" }
```

A name that is mistyped, or a file that does not load, stops the launch before any task is read:

```text
[runtime] backend: Unknown runtime backend 'dokcer'. Built in: agentenv, apptainer, docker. Your own: "package.module:Name" or "path/file.py:Name".
[runtime] backend: Cannot load runtime backend 'plugins/runtime.py:MyRuntime': ModuleNotFoundError: No module named 'cloud_sdk'
```

Task images are built for the `docker` and `apptainer` backends only. Any other backend, `agentenv` or your own,
brings its own images, so each task names the one its sandbox starts from, as `runtime.image`. A reader of your
own sets it in the task it returns, and the `Environment` beside the task is then not used. A JSONL line sets it
like this:

```json
{"instruction": "Fix the failing test.", "runtime": {"image": "bug-17", "workdir": "/repo"},
 "evaluator": {"config": {"command": "python -m pytest -q"}}, "metadata": {"task_name": "bug-17"}}
```

- In the file each task is on one line. `runtime.image` is whatever the backend starts a sandbox from.
- Nothing is built, so MineBrew adds no agent to the image. The agent's install step runs when each session
  starts, inside the session's time, and downloads the agent if the image lacks it. The step needs `curl` and
  `tar` in the image and a sandbox user that can write `/opt/minebrew`. Only an image MineBrew builds gets
  `curl` added. An agent you put in the image yourself runs with `harness = "shell"`, which installs nothing.
- A Harbor dataset does not run on such a backend: its tasks name no `runtime.image`, and the launch stops on
  the first of them with `no runtime.image`.

A run also takes a ready task file in place of the `[dataset]` table, with `--data.task_dataset tasks.jsonl`:
one whole task per line, as in the `tasks.jsonl` a run writes to its folder. The run's `[runtime]`, `[agent]`,
`[builder]` and `[evaluator]` tables are not laid under such a task, no install step is added to it, and a
plugin it names by file needs the absolute path. The launch and `mbrew doctor` check the file as they check a
dataset.
