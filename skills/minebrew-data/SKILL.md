---
name: minebrew-data
description: Prepares the tasks of a MineBrew run, from a Harbor dataset or from the user's own source (repos, bug reports, a benchmark, a CSV) written as a JSONL file with one task per line. Use when the user wants to train or evaluate on their own tasks or data, convert a dataset, set up task environments, images or Dockerfiles, give tasks Agent Skills, or when the launch stops while reading the tasks, tasks are left out, or task images fail to build.
compatibility: A MineBrew project folder (see the minebrew-new-project skill) and the mbrew CLI.
---

# Prepare the tasks

A task is an instruction for the agent, an environment (a container image) the agent works in, and what the
reward needs to score the result. The data file of a run (`--data`) says where the tasks are, how a session is
scored and how long it may take:

```toml
[dataset]
format = "jsonl"                # or "harbor"
path = "tasks/train.jsonl"      # read from the folder `mbrew` runs in

[evaluator]
strategy = "command"            # the reward: 1 when the task's command exits 0, else 0

[rollout]
session_timeout = 1800          # seconds one session may take
```

A project made by the `minebrew-new-project` skill has this file as `data/data.toml`.

On a workstation `mbrew` is inside the MineBrew container. Type each `mbrew` line of this page with
`docker exec -i -w "$PWD" minebrew` in front, from the project folder (the `minebrew-install` skill explains
the form). `harbor` is a host command, and `make_tasks.py` runs on either side.

At launch `mbrew` reads the tasks and builds one image per distinct environment, with the agent installed in it.
The images stay in Docker's store, or under Apptainer in the folder `runtime.image_dir` names, and later launches
reuse them. A task whose image fails to build is left out of the run: the launch log names the image and shows
the first error.

Paths on this page that start with `docs/`, `examples/` or `minebrew/` are MineBrew's own files. Read them in
a MineBrew checkout, or inside the MineBrew image under `/opt/minebrew`.

## Find the case

Ask the user where their tasks are. Then look at the source (`ls`, the first lines of a file) before you choose.

| The source is | Do |
|---|---|
| A folder of task folders, each with a `task.toml` (Harbor's layout) | "A Harbor dataset" below. Nothing is converted |
| Anything else: repos, bug reports, a benchmark, a CSV | "Your own tasks" below: write a JSONL file |
| Not decided yet | Offer the example data, to see a run first: `harbor download skill2env/skill2env-lite -o data` (1,508 tasks), and a copy of `examples/skill2env/data/harbor_s2elite.toml` from the MineBrew checkout in the project's `data/` folder. A launch builds one image per task, 1,508 here, so start with the rollout under "Check the tasks", which caps the tasks with `--data.max_samples` |

## A Harbor dataset

Write this as the data file and set `path`:

```toml
[dataset]
format = "harbor"
path = "data/my-dataset"        # the folder that holds one folder per task
skills = "environment/skills"   # optional: a folder inside each task that holds Agent Skills for the agent

[evaluator]
strategy = "harbor"             # runs the task's tests/test.sh and reads the reward it writes

[rollout]
session_timeout = 1800
```

- Each task folder holds `task.toml`, `instruction.md`, `tests/test.sh`, and `environment/Dockerfile` or a
  `docker_image` under `[environment]` in `task.toml`.
- `harbor download <org>/<name> -o data` fetches a dataset from Harbor Hub into `data/<name>/` in this layout.
  The Harbor CLI is a separate install (`uv tool install harbor`).
- A task's memory and CPU limits, environment variables and verifier settings (its timeout, a container of its
  own) are read from `task.toml` and win over the run's `[runtime]` and `[evaluator]`.
- The agent's time limit in `task.toml` is not read. `session_timeout` is the limit of every task.
- A task that starts more than one container (`environment/docker-compose.yaml`) is left out. The launch log
  names it. When every task of the folder starts more than one, the doctor's `tasks` line and the launch stop
  with `Every Harbor task under <path> runs more than one container, so MineBrew runs none of them`.

## Your own tasks

Write the tasks with a script, so the user can make the file again when the source changes.

1. Settle the two questions below with the user. Do not guess a path, an image or a check.
2. Copy `assets/make_tasks.py` from this skill to `tasks/make_tasks.py` in the project. Replace its `SOURCE` with
   a loop over the user's data, and fill `task()` from the answers.
3. Run `python3 tasks/make_tasks.py`. It needs only the standard library, and writes `tasks/train.jsonl`
   with one JSON object per line.

A training step takes `rollout.batch_size` tasks (32 in the project template), and one pass over the file gives
the number of tasks divided by `batch_size` steps, rounded down. With fewer tasks than `batch_size`,
`mbrew train` stops at launch: write more tasks, or lower `batch_size` (the `minebrew-recipe` skill).

What does a task need in its environment?

| The tasks | Put in each line | Images built |
|---|---|---|
| All work in one environment | The same `runtime.image`. Recommended when it fits | One |
| Share an environment, and each needs files of its own | The same `runtime.image`, and `runtime.prepare` steps that copy the task's files in when a session starts | One |
| Share an environment that no published image has | The same `runtime.dockerfile` in every line, and `runtime.prepare` steps for a task's own files | One |
| Each needs packages or a repo of its own | A `runtime.dockerfile` per task: `FROM`, `WORKDIR`, then `COPY` or `git clone` | One per task |

Every image is built once and takes disk, so prefer the first three rows for thousands of tasks. Images are
built `runtime.build_workers` at a time: unless set, one for every four CPU cores of the machine, 32 at most.

How is the result checked?

| The check is | Set |
|---|---|
| One shell command per task that passes or fails | `strategy = "command"`, and the command in each line. Start here |
| The same command for every task | `config = { command = "..." }` under `[evaluator]`, and no `evaluator` in the lines |
| Test files the agent must not see, or partial credit | A reward of the user's own: the `minebrew-reward` skill has a template that copies hidden tests in |

The agent can read and change every file in its sandbox. The `command` reward keeps its command on the host
until the agent has stopped, but the command can only use what is in the sandbox by then.

A line holds what is special to one task. What it leaves out comes from the run's `[runtime]`, `[agent]`,
`[builder]` and `[evaluator]` tables, so shared settings stay in the TOML files. Inside `runtime.env`,
`evaluator.env` and `evaluator.config` a line's keys are laid over the run's, and its `prepare` steps run after
the run's.

```json
{"instruction": "Write fizzbuzz.py. `python fizzbuzz.py 15` prints the first 15 lines of FizzBuzz.",
 "runtime": {"image": "python:3.12-slim", "workdir": "/workspace"},
 "evaluator": {"config": {"command":
   "python fizzbuzz.py 15 | paste -sd, | grep -qx 1,2,Fizz,4,Buzz,Fizz,7,8,Fizz,Buzz,11,Fizz,13,14,FizzBuzz"}},
 "metadata": {"task_name": "fizzbuzz"}}
```

The object is wrapped here to fit the page. In the file it is one line.

| Field | Meaning |
|---|---|
| `instruction` | The prompt the agent gets. Required |
| `runtime.image` | An image Docker can pull. Required, unless `runtime.dockerfile` is given |
| `runtime.dockerfile` | A Dockerfile, by its path from the JSONL file. Its folder is the build context, and the image is named after that folder's path: `envs/parser-17/Dockerfile` gives `minebrew-task/envs-parser-17:<hash>`, or `envs-parser-17-<hash>.sif` under Apptainer |
| `runtime.workdir` | Where the agent starts and the reward's command runs. With `image`, set it in the line: the folder is then created if missing. A `workdir` under `[runtime]` is not created, and an image without that folder fails its check. With `dockerfile`, leave it out: the Dockerfile's last `WORKDIR` is taken, when that is a full path without a variable. With no `workdir` from the line, the Dockerfile or `[runtime]`, the agent starts in `/minebrew/session`, a folder of MineBrew's own |
| `runtime.prepare` | Steps run in each new sandbox before the agent starts, in order. `{"type": "upload_dir", "source": "/host/folder", "target": "/workspace"}` copies a folder's contents in. `{"type": "exec", "command": "...", "cwd": "/workspace"}` runs a command. A command without `cwd` runs in `/minebrew/session`, whatever the task's `workdir` |
| `runtime.env`, `cpus`, `memory_mb` | This task's environment variables and limits |
| `runtime.skills` | A host folder of Agent Skills for this task, one skill per subfolder. Every built-in agent except `mini_swe_agent` and `shell` installs them |
| `evaluator.config` | This task's settings for the reward. The `command` reward takes `command` and `timeout` (seconds, 600 unless set) |
| `evaluator.env` | Environment variables for the reward's command. Under Docker the command does not get `runtime.env` |
| `metadata` | What tells this task from the others, such as `{"task_name": "parser-17"}`. It is saved with every session, and a reward reads it as `context.task.metadata` |

- `mbrew help runtime` lists the other fields a line may set under `runtime`, such as `network` and `gpus`.
  `image_dir`, `build_workers`, `image_builder` and `registry_mirror` belong to the whole run and are refused in
  a line.
- A line takes no other top-level field, apart from an `agent` or `builder` table of its own. The user's other
  columns go under `metadata`.
- No two tasks may have the same `metadata`: a rollout that is started again tells by it which tasks already
  ran. The doctor and the launch stop on two that are equal. A line without `metadata`, or with an empty one, is
  named after the file and its place in it: `train-3` for the third task of `tasks/train.jsonl`.
- Write host paths (`source`, `skills`, a tests folder for the reward) as absolute paths: the gateways on every
  node read them. Only `dockerfile` is read from the JSONL file's folder.
- An image's name carries a hash of its Dockerfile's text and the agent, and one that exists is not built again.
  After a change to the files a Dockerfile copies, change the Dockerfile too (a comment line will do).

What a task image needs:

- x86_64 Linux with `bash`: every command in the sandbox runs through it.
- glibc 2.28 or newer, or musl. The built-in agents do not install on older systems.
- `curl` and `git` in `/usr/bin`, or `apt-get` so that MineBrew can add them. It adds them after the Dockerfile's
  own lines: a Dockerfile that runs `git clone` has to install git first.
- No agent. MineBrew installs it on top, and runs it as root with `HOME=/root`.

## Check the tasks

The file names are the project template's. Use the project's own.

```bash
# 1. Reads every task and names its image. Loads the reward once for each set of setting names the tasks use.
#    Builds nothing.
mbrew doctor --harness harness/harness.toml --data data/data.toml --recipe recipe/recipe.toml

# 2. Builds the images of the first four tasks and runs two sessions on each. Trains nothing.
mbrew rollout --harness harness/harness.toml --data data/data.toml --recipe recipe/recipe.toml \
  --data.max_samples 4 --rollout.n_samples_per_task 2
```

The doctor's `tasks` line reads `N tasks; X of Y images still to build` (`1 task`, `1 image` at a count of one).
N is the number of tasks read: the whole source, or the first `data.max_samples`. Y is the number of distinct
environments: if it is larger than the user expects, lines differ in `image`, `workdir` or Dockerfile. The line
fails when the tasks do not fill one training step, and names the key to lower. For the rollout of command 2
that does not matter: the same check with `--rollout.only` added passes. Under Apptainer the doctor also prints
the free space of the `runtime.image_dir` folder, on its `task image folder` line.

After the rollout, with the user:

- Read the launch log: `[tasks] N tasks, M images to build`, then one `built` or `failed` line per image. At
  the end, one line counts the sessions by how they ended and gives the mean reward of the graded ones:
  `[rollout] 8 sessions: 7 COMPLETED, 1 ERROR. Mean reward 0.286 over the 7 graded.`
- Read a session in its file, `outputs/rollout/<run>/rollouts/task_*/ses_*.json` (the Board lists the sessions
  of training runs only). `metadata` names the task, `status` and `error` say how the session ended, and
  `trajectory.metadata.evaluation` holds what the reward returned. For `command` that is `return_code` and
  `output_tail`, the end of the command's output. `harbor` keeps the end of the test output there too.
- Could the agent do the task with what the instruction says? Is the reward right for a session that solved it
  and for one that did not?
- Once more sessions have run, look at the reward spread. A task that every session passes, or none does,
  teaches the model nothing. `algo.dynamic_filtering_enable` drops such a group and runs another task in its
  place, but its sessions are spent.

`mbrew rollout` started again in the same run folder skips the tasks that already have a saved session. A
session that ended in `ERROR` does not count. After a fix to the tasks, send the next try to a new folder with
`--out`.

A message below comes from the doctor's `tasks` line, from the launch log, or from a session's `error`. A
message of the table that fails the `tasks` line stops a launch too, in the same words. A message names a task
by its `task_name`, or by its place among the tasks when it has none.

| Symptom | Cause |
|---|---|
| "[dataset] and data.task_dataset (...) are both set ...", on the doctor's `config` line | The files name two sources of tasks: a `[dataset]` table, and `data.task_dataset`, a ready task file for a run without that table. Remove one of the two |
| "[dataset] has no path ..." or "No JSONL file at ..." | `path` under `[dataset]` is missing or wrong. A relative one is read from the folder `mbrew` runs in |
| "[runtime] backend: Unknown runtime backend ..." | `runtime.backend` is mistyped. The message lists the built-in names |
| "... is not a text file of JSON lines. Unpack it, or save it as UTF-8." | The JSONL file is compressed, or in another encoding |
| "Line N of ... is not a JSON object" | Line N of the JSONL file is not one whole JSON object, such as an object spread over several lines |
| "No tasks in ..." | The JSONL file is empty |
| "No Harbor tasks under ..." | `path` is not a folder of task folders, or the tasks are a JSONL file and `format` says `harbor` |
| "Incomplete Harbor task ..." | That task lacks what the message names: `instruction.md` or `tests/test.sh` |
| "Task ...: no Dockerfile and no published image to build its image from" | A Harbor task has neither `environment/Dockerfile` nor a `docker_image` under `[environment]` in `task.toml`. `docker` and `apptainer` build each task's image from one of the two |
| "Harbor task ...: ..." | A file of that task cannot be read. `task.toml does not parse` is a TOML mistake. `UnicodeDecodeError` is a file that is not UTF-8 text. Any other error type is a table of `task.toml` in another shape, such as `environment = 5` |
| "Task N of ... needs runtime.image" or "no Dockerfile at ..." | The Nth task of the file has neither field, or its `dockerfile` path does not start at the JSONL file's folder |
| "Task ...: ...: Extra inputs are not permitted" or "Task ...: instruction: Field required" | A line has a field it may not hold, or lacks `instruction`. The message names the field |
| "Task ...: ... is ..., not a table" | A line holds a string or a number where an object belongs: under `evaluator`, `evaluator.config`, `evaluator.env`, `evaluator.runtime`, `evaluator.runtime.env`, `runtime.env`, `builder` or `agent` |
| "Task ...: ... missing ... 'command'" | That task has no `command` in its `evaluator.config`, and `[evaluator]` gives none |
| "Task ...: ... unexpected keyword argument" | A setting under `evaluator.config` that the chosen reward does not take |
| "docker build of ... failed" (or "buildah build") | The Dockerfile fails, the base image cannot be pulled, or the agent does not install on the image (see "What a task image needs"). The end of the build's output follows |
| "The new image ... failed its check" | With `No bash in the image. MineBrew runs every command with bash.` under it, the image has no bash. With an installer's output under it, such as `Read-only file system`, the check ran the agent's install a second time and it had work left to do: the `minebrew-harness` skill. With neither, `runtime.workdir` is not a folder in the image: a Dockerfile that does not create it, or a `workdir` that sits under `[runtime]` and not in the line |
| A session's `error` reads `runtime initialization failed: ...`, and the rest names a `prepare action`, an upload or a source path | A `prepare` step of the line failed: its command exits non-zero, or its `source` is not a folder on the host. The doctor does not open the host paths a line names |
| A session's `error` reads `agent execution failed: source path does not exist: ...` | `runtime.skills` names a folder that is not on the host |
| Every reward is 0 | The reward's command fails for a reason other than the agent's work, such as a missing test runner or a wrong path. Read `output_tail`, then run the command by hand in the task image (the `minebrew-run` skill shows how to open one) |
