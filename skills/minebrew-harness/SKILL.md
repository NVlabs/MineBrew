---
name: minebrew-harness
description: Connects an agent to MineBrew, either by configuring one of the built-in agents (pi, Codex, Claude Code, OpenCode, Hermes, Gemini CLI, Qwen Code, OpenHands, mini-swe-agent, OpenClaw) or by writing a harness for the user's own agent. Use when the user wants to train or evaluate with a specific agent, bring their own agent or CLI, mix several agents in one run, change an agent's version, context window or reasoning effort, or when sessions fail at agent install or start.
compatibility: A MineBrew project folder (see the minebrew-new-project skill) and the mbrew CLI.
---

# Connect an agent

MineBrew runs an agent unmodified, as its own process in each task's sandbox (the container a task runs in).
The agent's model calls go to the gateway, MineBrew's proxy, which answers them with the policy (the model being
trained) and records them. A harness is the class that knows one agent: how to install it into a task image (the
image a sandbox starts from) and which command starts it on a task.

The harness file (`--harness`) holds three tables:

```toml
[agent]
harness = "pi"                  # a built-in name, or your own class: "plugins/harness.py:MyAgent"
model_name = "openai/policy"    # the model name the agent asks for

[agent.settings]                # read by the harness
context_window = 131072

[builder]                       # how a session's model calls become training traces
strategy = "prefix_merging_exclude_compaction"

[runtime]                       # the sandbox
backend = "docker"
```

`mbrew help agent` lists the keys of `[agent]` with their defaults. `builder` and `runtime` work the same way.
Run the commands on this page from the project folder. On a workstation, type each `mbrew ...` and `python ...`
line as `docker exec -i -w "$PWD" minebrew <command>` (the `minebrew-install` skill explains the form).

Paths on this page that start with `docs/`, `examples/` or `minebrew/` are MineBrew's own files. Read them in
a MineBrew checkout, or inside the MineBrew image under `/opt/minebrew`.

## Choose the route

Ask the user which agent should do the work. Offer the built-in ones first:

```bash
python -c "from minebrew.harness import HARNESSES; print(HARNESSES.names())"
```

| The agent is | Go to |
|---|---|
| One of that list, other than `shell` | Use a built-in agent |
| Several of them, mixed in one run | Several agents in one run |
| A command the task images already hold | A plain command |
| Anything else | Write a harness for your own agent |

If the user has no preference, start with `pi`: the project template and the shipped example use it.

## Use a built-in agent

Set `harness` to its name. The gateway answers every call with the policy whatever model the agent asks for, so
`model_name` only has to be a name the agent accepts.

| `harness` | `model_name` | Reasoning effort setting |
|---|---|---|
| `pi` | `provider/model`, such as `openai/policy`. The doctor and the launch stop on any other form: `pi needs agent.model_name as provider/model, such as openai/policy (got 'policy')` | `thinking` |
| `codex` | A name Codex knows, such as `gpt-5.5`. Under an unknown one it offers no `apply_patch` tool | `reasoning_effort` |
| `openhands_sdk` | `openai/<name>`, the form of the preset's default | `reasoning_effort` |
| `claude_code`, `hermes`, `opencode` (OpenCode 1.x), `opencode_v2` (OpenCode 2.x) | The preset sets no rule | `reasoning_effort` |
| `gemini_cli` | The preset sets no rule | `reasoning_effort`, applied only when `model_name` is set. Without a `model_name` the effort is dropped without a message |
| `openclaw` | The preset sets no rule | `thinking`, `high` when unset |
| `qwen_code`, `mini_swe_agent` | The preset sets no rule | None |

The shipped examples use `policy` for Hermes and `openai/policy` for pi and OpenCode. Set the effort for a model
that reasons before it answers (the shipped files use `xhigh`). Leave it out otherwise. pi and Hermes then send
no effort, and the model's chat template picks its default.

Settings the presets share, under `[agent.settings]`:

| Setting | Meaning |
|---|---|
| `context_window` | The window the agent is told the model has. It summarizes its history before reaching it. `openhands_sdk` and `mini_swe_agent` do not read it |
| `vision` | Whether the policy reads images. Default true. Set it to false for a text-only model. Read by `pi`, `hermes`, `opencode`, `opencode_v2`, `qwen_code`, `openclaw` and `openhands_sdk` |
| `version` | A release other than the one the preset pins (`VERSION` in its file). `codex`, `claude_code`, `opencode`, `opencode_v2` and `hermes` check a sha256 and refuse a version missing from the `_SHA256` table in their file. To use such a version, add its sha256 to that table first, in the form of the entry that is there. A new version builds every task image again |

Always set `context_window`. Ask the user, and offer 131072, the value in the shipped examples. The engine's
context, `data.max_len`, is derived from it: the window plus `rollout.max_new_tokens`, 163840 with the shipped
recipes. The model must have that much context. Unset, the agent is told 262144, no context can be derived,
and the doctor and the launch stop:
`rollout.max_new_tokens (32768) leaves no room for a prompt in data.max_len (2048)`. Under a recipe that
writes `data.max_len`, the window must be at most `data.max_len - rollout.max_new_tokens`: they refuse a
larger one, and do not check a window that is unset.

Most presets read more settings of their own, such as a turn limit. Read the preset before you write its file:
`minebrew/harness/presets/<name>.py` in the MineBrew checkout. Every use of `self.settings` in it is a setting
you may set. One it does not read is ignored without a message, so check your spelling against the file.
`examples/skill2env/harness/` has working files for pi, Hermes, OpenCode 2 and Codex.

Two more keys of `[agent]`: `env` adds variables to the agent's environment, and `[[agent.mcp_servers]]` gives
the agent MCP tool servers (every built-in agent but `mini_swe_agent` takes them). `pi` takes no server with
`transport = "sse"`: the doctor and the launch stop on
`pi cannot use the SSE MCP server '<name>': give it a stdio or streamable-http one`.

### Several agents in one run

List each as an `[[agent]]` table. Every task image then holds all of them. Each task group (the sessions that
run one task, `rollout.n_samples_per_task` of them) draws one agent at random, and all its sessions use it.

```toml
[[agent]]
harness = "pi"
model_name = "openai/policy"

[agent.settings]             # belongs to the [[agent]] above it
context_window = 131072

[[agent]]
harness = "codex"
model_name = "gpt-5.5"

[agent.settings]
context_window = 131072
```

`examples/skill2env/harness/open_fusion.toml` is a full example. A key typed after the files cannot say which
agent of a pool it means, so `--agent.model_name x` is refused: change the file.

### A plain command

The `shell` harness installs nothing and runs one command in the sandbox. Use it for an agent the task images
already hold. The task's instruction is in `$MINEBREW_INSTRUCTION`, and the gateway variables listed in the next
section are set. It does not copy a task's Agent Skills.

```toml
[agent]
harness = "shell"
custom_shell = { command = 'my-agent --prompt "$MINEBREW_INSTRUCTION"' }
```

## Write a harness for your own agent

Find these out first, from the agent's docs or its `--help`. Ask the user for what you cannot find.

- How it is installed, and which exact version: an npm package, a PyPI package, or a release file with its
  sha256. An agent that is published nowhere, such as a script on the user's machine, is copied in when each
  session starts: the last rule below has the steps.
- The command that runs one prompt without a terminal and exits when the work is done.
- Where it takes the model endpoint from: environment variables (which names) or a config file.
- Which API it calls. The gateway serves OpenAI chat completions and responses, Anthropic messages, and Google
  generate-content.
- Whether it summarizes its history when the context fills up, and how that request begins. The builder needs
  it (see the next section).

Copy `assets/harness.py` from this skill to `plugins/harness.py` in the project and adapt it. Name it in the
harness file by its path from the project folder: `harness = "plugins/harness.py:MyAgent"`. In a run on several
nodes, every node must see the file at that path. A helper file next to it is imported by its plain name
(`import helpers`). The plugins of a run share those names, so give a helper a name that no other plugin folder
and no installed package uses.

| Member | When it runs | What it does |
|---|---|---|
| `NAME`, `VERSION` | | Name the install folder `/opt/minebrew/<NAME>-<VERSION>` (`self.prefix`) and the agent's folder for config and state, `/minebrew/session/<NAME>` (`self.home`), new in each session |
| `install_command()` | Its shell runs when a task image is built, and again at the start of every session. A backend other than `docker` and `apptainer` builds no image, so there it installs at session start | Returns shell that installs the agent under `self.prefix`. Leave the method out when there is nothing to install |
| `setup(runtime)` | Each session, before the agent | Optional. `await runtime.exec(command)` runs shell in the sandbox. `await self.copy_skills(runtime, folder)` copies the task's Agent Skills (`runtime.skills`) into the folder the agent reads them from |
| `run_steps(instruction)` | Each session | Returns the commands that run the agent, each an `ExecInput(command=..., env=...)` |

The class reads the `[agent]` table through `self`: `self.model_name`, `self.settings` (the `[agent.settings]`
table), and `self.context_window` and `self.vision`, which are those two settings with their defaults.
`self.mcp_servers` is a list with one object for each `[[agent.mcp_servers]]` table. Read a server's fields
as attributes: `server.name`, `server.transport` (`stdio`, `sse` or `streamable-http`), and `server.command`
and `server.args`, or `server.url`. Write them into the agent's own config in `run_steps`, as the presets do.
A harness that does not read `self.mcp_servers` gives its agent no server, without a message.

What the commands of `run_steps` find:

- They run under `bash`, as root, in the task's `workdir`, with `HOME=/root`. Every other command of a session
  runs under `bash` too, so a task image without bash fails its check when it is built. If the task images may
  lack it, as Alpine ones do, add `"bash"` to `needs` (see the rules below).
- Three pairs of variables point at the gateway: `OPENAI_BASE_URL` (it ends in `/v1`) and `OPENAI_API_KEY`,
  `ANTHROPIC_BASE_URL` and `ANTHROPIC_API_KEY`, `GOOGLE_API_URL` and `GOOGLE_API_KEY`. An agent that reads one
  pair needs nothing more. For one that reads other names, export them in the command:
  `export OPENAI_API_BASE="$OPENAI_BASE_URL" && my-agent ...`.
- The API key is the session's id. The gateway answers any other key with 401 `unknown session`, so pass it on
  unchanged.
- For an agent that reads its endpoint from a config file, start the command with `write_config(path, text)`
  and put `GATEWAY_URL` in the text where the URL goes. It becomes the value of `OPENAI_BASE_URL`. The
  variables exist in these commands only, not in `setup`.
- The gateway takes temperature, top_p and the response length from `[rollout]`, and serves the policy under
  any model name. What the agent asks for is ignored.

Rules:

- Wrap the install steps in `install.ensure(self.prefix, steps)`. It writes a marker after a good install and
  does nothing when the marker is there. Without it a new image fails its check, which runs the snippet a
  second time on the read-only image.
- Build the steps from the helpers in `minebrew.harness.install`: `node`, `npm_package`, `node_launcher`,
  `uv_python`, `venv_launcher`, `fetch`, `untar`. They put a private Node or Python under the prefix, so the
  task's own toolchain is not touched, and they pick the glibc or musl build. `ensure(..., needs=[...])` adds
  `libstdc++` or `bash` to an image that lacks it. The helpers need an x86_64 image with curl and tar. MineBrew
  adds curl to an image that has `apt-get`; any other image must bring it.
- Pin exact versions. The text of `install_command()` is part of every task image's name, so a change to it
  builds all images again. Change it only for a new agent version.
- Make the agent non-interactive: no prompts, no update check, no telemetry, stdin from `/dev/null`.
- Set the agent's request and idle timeouts to an hour, or turn them off, as the presets do. One model call can
  take more than 15 minutes on a loaded engine. When an agent gives up on a call, the gateway drops it and
  records nothing, and an agent that tries again starts the call from the beginning.
- A command that exits non-zero ends the session as an error, so the agent must exit 0 when it is done.
- The Python of a harness runs outside the sandbox: `__init__` and `install_command()` at launch and in
  `mbrew doctor`, all of it in the gateway for each session. Apart from what `setup` sends to the sandbox
  (`runtime.exec(...)`, `copy_skills`, a file copied in), have it build strings and do nothing else.
- Refuse a wrong setting in `__init__` (it takes `agent_spec` and calls `super().__init__(agent_spec)` first)
  with a `ValueError` that says what to change. The doctor and the launch stop on that text. Raised in
  `run_steps`, it fails every session one by one.
- An agent that is published nowhere cannot be installed by `install_command()`: an image build reaches the
  network and the task's Dockerfile folder, and no other file of the user's. Copy it in when each session
  starts. In `setup`, `await runtime.upload_file("/abs/path/agent.py", f"{self.home}/agent.py")` copies a host
  file to that path in the sandbox, and `upload_dir`, called the same way, copies a folder's contents. Give
  it a folder of its own, such as `f"{self.home}/agent"`. Under `docker` and `apptainer` a target inside
  `/minebrew/session` is replaced whole, so `upload_dir` onto `self.home` removes the skills that
  `copy_skills` put there. The host path must be one every node sees, and on a workstation one that is
  mounted in the container.
  `install_command()` still brings what the agent runs on: `install.uv_python("httpx==0.28.1")`, wrapped in
  `install.ensure`, puts a Python with the named packages at `{self.prefix}/venv/bin/python` (name at least
  one package), and `run_steps` starts `{self.prefix}/venv/bin/python {self.home}/agent.py`.

## Pick the trajectory builder

`[builder] strategy` decides how a session's model calls become training traces. Without a `[builder]` table a
run uses `prefix_merging_exclude_compaction`.

| Strategy | What it does | Use it when |
|---|---|---|
| `prefix_merging_exclude_compaction` | Calls that extend one conversation become one trace. The calls an agent makes to summarize its own history are left out | In most runs: the shipped files all write it. It knows the summary requests of pi, Hermes, OpenCode and Codex |
| `prefix_merging` | The same, with the summaries kept as ordinary turns | You want the summaries trained |
| `per_request` | One trace per model call: a session of N calls gives N samples, each with the conversation so far as its prompt | You want every call trained on its own |

For any other agent that summarizes its history, tell the builder how the summary request begins. Without that
its summaries are kept as ordinary turns. The built-in `claude_code`, `gemini_cli`, `qwen_code` and `openclaw`
summarize too, and the builder has no entry for them. To find the text, set a small `context_window` so that a
session of check 3 summarizes, and read its session file. The request shows as a trace under a system prompt of
its own, or as a user turn that asks for a summary.

```toml
[builder]
strategy = "prefix_merging_exclude_compaction"
config = { system_prompts = ["You are a summarizer."] }   # the start of the request's system prompt
```

Use `user_prompts` in place of `system_prompts` for an agent that keeps its usual system prompt and asks for the
summary in a last user turn. Both take a list of strings. The doctor and the launch stop on a string
(`Task <name>: system_prompts takes a list of strings: write ['...'], not '...'`) and on a `config` key the
builder does not take. `per_request` takes none:
`Task <name>: per_request takes no options: remove <key> from [builder] config`.

An agent may add a user turn in the middle of its work, such as a reminder. The template of Qwen3.5 then drops the
thinking of the turns before it, so the prompt no longer extends the trace, and the calls from there on are left
out of training. `config = { split_rerendered = true }` keeps them as a trace of their own. Both `prefix_merging`
strategies take it.

## Check it

Run these in order, cheapest first. The file names are the project template's. Use the project's own.

```bash
# 1. Seconds, no GPU. Builds each agent of the file and prints its install snippet and its run command.
python - harness/harness.toml <<'EOF'
import sys, tomllib
from minebrew.harness import AgentSpec, create_harness

agents = tomllib.load(open(sys.argv[1], "rb"))["agent"]
for table in agents if isinstance(agents, list) else [agents]:
    harness = create_harness(AgentSpec(**table))
    print(harness.install_command())
    for step in harness.run_steps("Say hello."):
        print(step.command, sorted(step.env or {}))
EOF

# 2. The run loads the harness, and counts the task images still to build. Builds nothing.
mbrew doctor --harness harness/harness.toml --data data/data.toml --recipe recipe/recipe.toml

# 3. Builds the images of the first two tasks and runs two sessions on each. Trains nothing.
mbrew rollout --harness harness/harness.toml --data data/data.toml --recipe recipe/recipe.toml \
  --data.max_samples 2 --rollout.n_samples_per_task 2 --debug.keep_sessions
```

- Check 1: read what it prints. The version, the path of the agent's command, its flags and every setting
  should be there. An exception from `run_steps` is one every session would hit, and only this check finds it:
  `mbrew doctor` and the launch build the harness and its install snippet, and do not call `run_steps`.
- Check 2 judges a training run. If it stops on something check 3 does not need (too few tasks for a training
  step, GPUs to train on), add `--rollout.only`: it then judges the run of `mbrew rollout`.
- Check 3 loads the model on every GPU, since `mbrew rollout` trains nothing. Near its end, one line counts the
  sessions by how they ended: `[rollout] 4 sessions: 2 COMPLETED, 2 ERROR. Mean reward 1.000 over the 2 graded.`
  Then read a session file, `outputs/rollout/<run>/rollouts/task_*/ses_*.json` (the Board lists no session of a
  `mbrew rollout` run). `<run>` is named after the three files: `data-harness-recipe` for the template's.
  A good session has `status` `COMPLETED`, and the `response_messages` of its `trajectory.traces` hold the
  agent's tool calls.
- `--debug.keep_sessions` keeps what each command printed, in
  `outputs/rollout/<run>/rollouts/sessions/session-<session id>-<random>/logs/agent/step.00.stdout.log` and
  `step.00.stderr.log`. The session id is the one in the name of its session file, `ses_<session id>.json`. A
  stream that printed nothing leaves no file, and the built-in agents send both streams to stdout. On a
  workstation the kept folders belong to root. Where the host user gets `Permission denied`, put
  `docker exec -i -w "$PWD" minebrew` in front of the `ls` and `cat` that read them.
- With several agents, check 3 runs at most two of them, one per task. Prove each agent in a harness file of
  its own before you pool them.
- To run check 3 again after a change, pass a new folder (`--out outputs/rollout/try2`, which then stands in for
  `<run>`) or delete the old one (on a workstation: `docker exec -i -w "$PWD" minebrew rm -rf <folder>`).
  `mbrew rollout` skips a task that has a saved session, unless every one of them ended in `ERROR`.

| Where | What you see | Cause |
|---|---|---|
| Check 1 or 2 | `Cannot load harness '...': <error type>: ...` | The error type says which. `FileNotFoundError` is a wrong path (it counts from the folder `mbrew` runs in), `AttributeError` a wrong class name. Any other is what the file raised while it was imported |
| Check 2 or launch | `Task <name>: ...`, on the doctor's `tasks` line | The harness refused a setting in `__init__` or `install_command()`, as `pi` refuses a `model_name` without a provider. The text is what it raised, with the error type in front unless that is `ValueError` or `TypeError` |
| Launch | `[tasks] failed ...`, then `the first error:` | An image did not build, and its tasks are left out. If the error comes from the agent's install, run the snippet by hand in the task's image from before the agent was added (`runtime.image` of a JSONL task, or an image you build from the task's Dockerfile): save the snippet of check 1 as `install.sh`, then `docker run --rm -i --user root --entrypoint sh <image> < install.sh`. If the image lacks curl, put a line that installs it at the top, as MineBrew does on an image with `apt-get` |
| Launch | `The new image ... failed its check` | With `No bash in the image. MineBrew runs every command with bash.` under it: install bash in the task's Dockerfile, or add `"bash"` to `needs` in a harness of your own (of the built-in agents, `hermes`, `claude_code` and `openhands_sdk` add it). Otherwise the install snippet did something on its second run (wrap it in `install.ensure`), or the image lacks the task's `workdir` |
| Session `error` | `runtime initialization failed: ...` | The sandbox did not start, or a step before the agent failed. The install snippet is the last of those steps. `logs/prepare.NN.stdout.log` and `prepare.NN.stderr.log` in the session's kept working folder have what the step printed |
| Session `error` | `agent execution failed: ...` | `setup` or `run_steps` raised. The text is the exception |
| Session `error` | `step 0 exited with code ...` | The agent's command failed. Code 127 means it was not found: check the path under `self.prefix`. Read the step's log. If it shows a refused connection, a 401 or a 404, see the next row |
| Session `error` | `no completions` | The agent exited without one model call reaching the gateway. It does not read the gateway variables and needs a config file or a flag, it calls an endpoint the gateway does not serve (404), it replaced the API key (401), or the sandbox has no network and cannot reach the gateway (`runtime.network = "none"` or `runtime.allow_internet = false`) |
| Session `status` | `TIMEOUT` | The agent waits for input, or `rollout.session_timeout` (600 seconds unless the files set it) is too short for the task |
| Session file | A session stops after a call or two, and the reply holds a tool call as plain text | `vllm.tool_call_parser` in the recipe is not the one for this model |
| Session file, step log | Long sessions lose the start of the conversation, or calls fail with a context length error | The agent summarizes too late. It does not read `context_window`: pass `self.context_window` to your agent's own setting. Or the recipe writes `data.max_len` and the window is unset, which the launch does not check |

The `minebrew-run` skill lists the session errors that do not come from the agent.
