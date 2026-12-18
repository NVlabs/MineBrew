---
name: minebrew-new-project
description: Sets up a new MineBrew project by interviewing the user about their tasks, reward, agent, model and hardware, then writing the project folder with its three config files and proving they work. Use when the user wants to train or evaluate an agent of their own with MineBrew, start a new project or experiment, or adapt the shipped example to their data or agent.
compatibility: A machine where `mbrew doctor` ends with `Ready to brew.` (see the minebrew-install skill).
---

# Set up a MineBrew project

A MineBrew run trains a model by letting an agent work on tasks with it. Every session, one run of the agent on
one task, gets its own sandbox (a container started from the task's image). A gateway serves the model to the
agent and records each call. A reward scores the session, and the trainer updates the model from the scored
sessions.

A run is described by three TOML files. A project is a folder that holds them:

```
my-project/
  harness/harness.toml    the agent, and the sandbox its tasks run in
  data/data.toml          the tasks, the reward, the session time limit
  recipe/recipe.toml      the model, the algorithm and batch sizes
  plugins/                your own harness or reward, if you write one
  tasks/                  your own tasks, if they are not a Harbor dataset
  outputs/                runs (created by mbrew)
```

- `mbrew` runs from the project folder, and the paths in the files are relative to it.
- Nothing in the folder is installed: a harness or reward of your own is loaded from its file.
- A second agent, dataset or recipe is a second file beside the first, such as `harness/codex.toml`. A second
  model is a copy of the recipe with its model keys changed, such as `recipe/qwen-27b.toml`. Any three go
  together, and a run's folder is named after its three files.
- Paths on this page that start with `examples/` or `docs/` are MineBrew's own files. Read them in a MineBrew
  checkout, or inside the MineBrew image under `/opt/minebrew`.

## 1. Look at the machine

`mbrew` is a command inside the MineBrew image. Take the first row that matches:

| You find | Then |
|---|---|
| `command -v mbrew` prints a path | You are inside the image. Run the commands on this page as written |
| `docker ps --format '{{.Names}}'` lists `minebrew` | Put `docker exec -i -w "$PWD" minebrew` in front of each `mbrew` and `python` command, and run it from the project folder. With `-i`, a script given on stdin reaches the command |
| `command -v sbatch` prints a path | A Slurm cluster, where `mbrew` runs only inside a job: skip the doctor below. Do step 2, then step 3 for the model, the harness file and the data file. `docs/slurm.md` takes the place of the recipe section and of step 4: it has the recipe of a job, where the model keys go, what the harness file needs, and how to run `mbrew doctor` inside the image on a node |
| None of these | Use the `minebrew-install` skill first |

Ask the user where the project should go, and create the folder. Runs are written under it. A checkpoint that
a run can resume from is about six times the size of the model's weights (102 GB for Qwen3.5-9B, whose weights
are 18 GB). The template's recipe keeps two of them and up to ten exported copies of the model: about 380 GB
in all for that model.

With `docker exec`, the folder must exist at the same path inside the container: `docker exec minebrew ls "$PWD"`
shows whether it does. If it does not, put the project under the folder the container was started from
(`docker inspect minebrew --format '{{.Config.WorkingDir}}'`), or start the container again with one more `-v`
(step 3 of the `minebrew-install` skill).

Read what the machine has:

```bash
mbrew doctor --json
```

It prints `facts` and `checks`. A check with the level `fail` is for the `minebrew-install` skill. A `gpu`
check with the level `warn` means one GPU, which cannot train: tell the user, and see the recipe section of
step 3 for what it can run. If `mbrew` refuses `doctor` as an invalid choice, the container runs an older
MineBrew than the checkout: steps 2 and 3 of that skill build the image again and start a new container. These
facts decide what you recommend:

| Fact | Decides |
|---|---|
| `gpus`: how many a run would see, and the `memory_gb` of each | The GPU split a run derives, and how long a trace training can read |
| `apptainer`, `limits.cap_sys_admin` and `limits.cgroup_memory_delegated` | Whether the tasks run under Apptainer or Docker |
| `system.memory_gb` | How many sandboxes may run at once |
| `free_gb` | Whether the project's disk has room for runs and, under Apptainer, for task images (about half a GB each). `mbrew doctor --path /other/disk` adds a folder to the list |

Docker's own disk is not in `free_gb`, because the container does not see it. On the host, `docker system df`
and `df -h "$(docker info --format '{{.DockerRootDir}}')"` show what it holds and what is free. Under Docker the
task images go there. Under Apptainer, Docker still builds each image first and keeps its build cache, about
half a GB an image.

`mbrew help <table>` prints every key of a table with its default and what it does, such as
`mbrew help rollout`. Read it before you set a key this page does not name.

## 2. Interview the user

Ask about these five topics in this order, one at a time. Give the choices with your recommendation first and
one line of why. Skip what the user already told you. Do not guess a path, a model name or a reward: ask until
you can fill every file.

| Topic | Ask | Choices |
|---|---|---|
| Tasks | What should the agent practice on, and where is it? | A Harbor dataset, which is a folder with one folder per task that each hold a `task.toml`: it is used as it is. Their own source, such as repos, bug reports, a benchmark or a CSV: the `minebrew-data` skill writes it as `tasks/train.jsonl`. Nothing yet: the public Skill2Env set, which the `minebrew-data` skill downloads into the project (its "Not decided yet" row) |
| Reward | What makes a session good? | For a Harbor dataset, the tests each task ships (`harbor`). For their own tasks, one shell command per task that passes or fails (`command`): recommend it as the start. Anything else, such as partial credit or tests the agent must not see: the `minebrew-reward` skill |
| Agent | Which agent will the trained model work in? | With no preference, `pi`: the template is set for it. Another built-in one: `python -c "from minebrew.harness import HARNESSES; print(HARNESSES.names())"` lists them. Their own agent or command-line tool: the `minebrew-harness` skill |
| Model | Which checkpoint is trained? | A Hugging Face id, or a local folder. With no preference, `Qwen/Qwen3.5-9B`: the template is set for it |
| Hardware | How many GPUs may the run use? | All the GPUs the doctor lists, which are the ones a run sees. `CUDA_VISIBLE_DEVICES`, if the container was started with it, hides the others from both. Step 3 says what a run makes of 2, 4 and 8 |

Settle these inside the topics:

- For tasks of their own: whether the tasks share one image or each has a Dockerfile, and whether the tests must
  stay hidden from the agent. The `minebrew-data` skill needs both answers.
- For the model: its family, its context length in tokens, whether it thinks before it answers, and whether it
  reads images. The model card has these when the user does not know.

## 3. Write the folder

Copy `assets/project/` from this skill's folder into the project folder. As it comes it is a full set: Qwen3.5-9B,
the pi agent with its tasks under Docker, tasks read from `tasks/train.jsonl`, and the shipped REINFORCE-K
recipe. Change what the answers call for. The comments in each file say what a line is for.

### The model

The model's keys are in the recipe file, `recipe/recipe.toml`: `model_name_or_path` under `[actor]`, the
`[vllm]` and `[vllm.args]` tables, and `attn_implementation` under `[fsdp]`.

- `model_name_or_path` is the id or the folder. A local folder must be visible inside the container at the
  same path. A Hugging Face id is downloaded at the first launch, to `/root/.cache/huggingface` in the
  container. Unless a folder of the host is mounted there, the download is lost with the container:
  `docker inspect minebrew --format '{{range .Mounts}}{{.Destination}} {{end}}'` lists the mounts. A gated
  model also needs `HF_TOKEN` in the container. Step 3 of the `minebrew-install` skill has both flags.
- `tool_call_parser` is required, and a model that thinks before it answers needs `reasoning_parser`. Both are
  vLLM's, one per model family. List the names this vLLM has (each command takes about 15 seconds):

  ```bash
  python -c "from vllm.tool_parsers import ToolParserManager as M; print(M.list_registered())"
  python -c "from vllm.reasoning import ReasoningParserManager as M; print(M.list_registered())"
  ```

  Take the name of the model's family. If none matches, ask the user, or read the model card for the parser the
  model is served with.
- For a model that does not think, drop `reasoning_parser` in the recipe and the reasoning effort in the
  harness file (`thinking` for pi, `reasoning_effort` for the other three agents below).
- For a model that reads no images, add `vision = false` under `[agent.settings]` in the harness file. Without
  that line pi, Hermes and OpenCode take the model to read images, and may send it one. Codex does not read
  the setting.
- For Qwen3.8-27B, set `actor.model_name_or_path = "Qwen/Qwen3.8-27B"`: the other model keys are the same.
- For Qwen4-35B-A3B, replace `recipe/recipe.toml` with a copy of
  `examples/skill2env/recipe/workstation/reinforcek_qwen4_35a3b.toml` from the MineBrew checkout: almost every
  model key differs. It needs 8 GPUs of 179 GB as shipped. The `minebrew-recipe` skill explains its keys.
  For a model of another family, drop the two lines under `[vllm.args]` that the file marks as Qwen's.

### The harness file

| Agent | Do |
|---|---|
| pi | Keep `[agent]` as it is |
| Hermes, OpenCode or Codex | Copy `[agent]` and `[agent.settings]` from that agent's file in `examples/skill2env/harness/` |
| Another built-in agent, or the user's own | Use the `minebrew-harness` skill |

| The doctor shows | Sandbox |
|---|---|
| `apptainer` is set, and `limits.cap_sys_admin` and `limits.cgroup_memory_delegated` are true | Apptainer, recommended: the task images are kept as files in `image_dir`, a folder on a disk you choose. The comment at the end of the harness file has the three lines |
| Anything else | Docker, as the file comes: the task images stay in Docker's own store |

On Slurm, where you ran no doctor, this table does not apply: `docs/slurm.md` sets Apptainer, the one backend a
job can build task images for.

### The data file

| Tasks | Set |
|---|---|
| A Harbor dataset | `format = "harbor"`, `path` to its folder, and `strategy = "harbor"` under `[evaluator]` |
| Their own | Keep the file. The `minebrew-data` skill writes `tasks/train.jsonl`, each line with its own command |
| A reward of their own | `strategy` names its file and class, such as `"plugins/reward.py:MyReward"`. The `minebrew-reward` skill writes it |

Ask how long the agent should get for one task, and set `session_timeout` to it in seconds. A session that runs
out is stopped and graded as it stands. With no answer, recommend the 1800 the file comes with (the shipped
example gives its tasks 3600), and check it against the trial of step 4: in a session file, `timing.run_ms` is
the time the agent took, in milliseconds, and a session that ran out has the `status` `TIMEOUT`.

### The recipe file

The recipe names no GPU count. A run reads the machine: half of the GPUs serve the model, one engine each with
32 sessions, and the other half train it. An odd GPU serves. Check 1 of step 4 prints every value. This is
what comes out, and the one key to set for a smaller machine:

| GPUs | Engines | Training GPUs | `fsdp.cp_size` | Task groups at once | Set `data.train_max_len` to |
|---|---|---|---|---|---|
| 2 | 1 | 1 | 1 | 2 | 16384 |
| 4 | 2 | 2 | 2 | 4 | 32768 |
| 8 | 4 | 4 | 4 | 8 | 65536, as it comes |

A training GPU holds `data.train_max_len` divided by `fsdp.cp_size` tokens of a trace, 16384 in every row. In
the 8-GPU row, one training step peaked at 73 GB a GPU for Qwen3.5-9B (PyTorch reserved 85 GB) and at 135 GB
for Qwen3.8-27B (146 GB). The other two rows keep that load, and no run of them was recorded. On GPUs with less
memory than the peak (`memory_gb` in step 1), halve `data.train_max_len` again.

A key written in the recipe wins over the derived value. For a run that may take only some of the GPUs the
doctor lists, write both counts, half of them each: `vllm.num_engines` and `actor.num_gpus_per_node`. The
`minebrew-recipe` skill covers any other split, and a model too large for one GPU.

One GPU cannot train, since one serves the model while another trains it: `mbrew train` stops with
`No GPU is left to serve the model`. It runs `mbrew rollout`, which gives every GPU to the engines. In step 4,
run check 1 as `mbrew rollout` with the same three files and `--dry-run`, put `--rollout.only` after the three
files of check 2, and for check 3 run `mbrew rollout` with
`--data.max_samples 8 --rollout.n_samples_per_task 4 --out outputs/trial` after them. It has passed when it
prints the line that counts 4 sessions for each task, few of them `ERROR`:
`[rollout] 32 sessions: 30 COMPLETED, 2 TIMEOUT. Mean reward ...`. A rollout that failed prints the line too,
for the sessions that came back. The Board lists no session of a rollout: read the trial's sessions in their
files, `outputs/trial/rollouts/task_*/ses_*.json`.

Check these against the answers:

| Key | As it comes | Change it when |
|---|---|---|
| `context_window` in the harness file | 131072 | The model's context is shorter than 163840 tokens. The engine's context, `data.max_len`, is derived: `context_window` plus `rollout.max_new_tokens`. An engine does not load with more than the model has, so lower one of the two until the sum fits |
| `rollout.batch_size` | 32 | The dataset is small. One pass over the tasks makes as many steps as there are tasks divided by this, rounded down, and fewer when task groups are dropped. Fewer than 32 tasks make no step: check 2 of step 4 fails on it, and the launch stops. For a few hundred tasks, lower it to 8 or 16 (a step is noisier), or raise `train.num_episodes` for more passes |
| `rollout.vllm_generate_batch_size` | Not written. Derived as 32 sessions an engine: 8 task groups of 16 on 8 GPUs | The host is short of memory. Each session runs in a sandbox of up to `runtime.memory_mb` (16 GB as it comes). Check 2 of step 4 does the sum, for no more groups than the run has tasks: 3 tasks give `48 at once (3 task groups of 16)`. Write a lower number of task groups |
| `data.train_max_len` | 65536 | The machine has fewer than 8 GPUs (the table above), or training runs out of GPU memory in check 3: lower it first |

Leave the rest of the recipe as it comes for a first run.

## 4. Prove it works

Three checks, cheapest first. Fix what each one reports before the next. Check 2 needs the tasks in place:
until `tasks/train.jsonl` exists, its `tasks` line fails with `No JSONL file at` and the path.

Check 3 loads the model on the GPUs, builds task images, and ends by saving a checkpoint and the model, about
140 GB for Qwen3.5-9B. Tell the user before you start it. Once the images are built it runs for a quarter of an
hour or more and prints thousands of long lines, and `mbrew` keeps no log. Run it in the background with
`> outputs/trial.log 2>&1` after the command (`mkdir -p outputs` first), and search that file.

```bash
# 1. The three files make a run: every key exists and the values fit together. Prints the config, starts nothing.
mbrew train --harness harness/harness.toml --data data/data.toml --recipe recipe/recipe.toml --dry-run

# 2. The machine can run it. Reads the tasks and loads the agent and the reward. Builds and starts nothing.
mbrew doctor --harness harness/harness.toml --data data/data.toml --recipe recipe/recipe.toml

# 3. One small training step, end to end: 8 tasks, 4 sessions each, in a run folder of its own.
mbrew train --harness harness/harness.toml --data data/data.toml --recipe recipe/recipe.toml \
  --data.max_samples 8 --rollout.batch_size 4 --rollout.n_samples_per_task 4 --train.max_steps 1 \
  --algo.dynamic_filtering_enable false --out outputs/trial
```

- Check 2 ends with `Ready to brew.` or a count of things to fix, and each failed line has its fix under it.
  Its `tasks` line counts the task images still to build, which is what the first launch of the real run does
  before a model loads. Tell the user the count. Its `model` line shows a local folder by its path alone, and
  says of a Hugging Face id whether it is in the cache or will be downloaded at the first launch. A warning
  there, `no folder models/qwen-9, and no such model in the Hugging Face cache`, means a relative path that
  does not exist inside a folder that does: a mistyped local path, which the launch would take for a Hugging
  Face id. Correct it.
- A key typed after the files wins over them, so the trial is small without a change to a file. 8 tasks keep
  its image build short.
- The step trains 4 task groups, so the trial needs 4 tasks or more. With fewer, the launch stops with
  `N task(s) do not fill one training step`.
- The recipe drops a task group whose sessions all scored the same. In a trial that can leave fewer than 4
  groups and no step, so `--algo.dynamic_filtering_enable false` keeps every group.
- `--out outputs/trial` keeps the trial out of the real run's folder, where `--ckpt.load_enable` would later
  resume from the trial's checkpoint. Delete `outputs/trial/` before a second trial: `mbrew` warns when the
  folder holds a checkpoint, and the first trial's sessions would stay among the new ones. With `docker exec`
  the folder belongs to root, so remove it through the container:
  `docker exec -i -w "$PWD" minebrew rm -rf outputs/trial`.
- The first launch builds an image for each task environment, with the agent installed in it. Later launches
  reuse the images.

The trial has passed when `outputs/trial.log` has a `Global step 1` line and the run ends by itself. Then look
at the sessions with the user:

- `mbrew board outputs/` serves the Board, MineBrew's dashboard, and does not return: run it in the
  background. On the Docker host, open `http://127.0.0.1:6006` or the local port shown by `docker port minebrew 6006`.
  For remote access, see "Watch" in the `minebrew-run` skill.
  Open the trial and read one session together: its tool calls and its reward. Ask whether that reward is what
  they meant, since the model learns whatever earns it.
- Each session is also a file, `outputs/trial/rollouts/task_*/ses_*.json`, with its `status`, its `error`, and
  what the reward returned under `trajectory.metadata.evaluation`. The script under "Evaluate" in the
  `minebrew-run` skill, given `outputs/trial`, counts the sessions by status and prints the mean reward.
- If the sessions of every task scored the same as each other, fix the tasks or the reward before the real
  run. Its recipe drops such task groups, so it would train on nothing.

| It says | Meaning | Do |
|---|---|---|
| Check 1: `The config has N problem(s)` | Each line names a key: one that does not exist (with the key that was meant), or values that do not fit together | Fix the key. `mbrew help <table>` lists the keys of a table |
| Check 1: `No GPU is left to serve the model` | The machine has one GPU, or the recipe gives every GPU to training | With one GPU, run `mbrew rollout` (step 3). Otherwise remove `actor.num_gpus_per_node` from the recipe, and the split follows from the machine |
| Check 2: `run gpus` | The recipe writes `vllm.num_engines` or `actor.num_gpus_per_node`, and they add up to more GPUs than the machine has | Remove both keys, and the split follows from the machine |
| Check 2: `model` | The local folder does not exist inside the container, or has no `config.json`. Or `HF_HUB_OFFLINE` is set and the model is not in the Hugging Face cache | Fix the path, or mount the folder. Offline, download the model into the cache first, or unset the variable |
| Check 2: `vllm.tool_call_parser` or `vllm.reasoning_parser` | This vLLM has no parser of that name. The line lists the ones it has | Pick one from the list |
| Check 2: `tasks` | The line names the cause: no tasks at `path`, a task without an image, an agent or a reward that does not load, a setting the reward does not take | The `minebrew-data`, `minebrew-harness` or `minebrew-reward` skill |
| Check 2: `tasks`, with `A training step takes N tasks` | The dataset has fewer tasks than `rollout.batch_size`, the N. The launch stops on it too | Lower `rollout.batch_size` in the recipe (the table in step 3), or add tasks |
| Check 2: `runtime.backend` | The harness file asks for Apptainer, which cannot start a sandbox in a container started without `--privileged` | Put back the Docker lines the harness file came with, or start the container again with the flag (step 3 of the `minebrew-install` skill) |
| Check 2: `task images`, or `tasks` with `Docker lists no images` | The container reaches no Docker daemon, so no task image can be built | Start it again with the Docker socket mounted (step 3 of the `minebrew-install` skill) |
| Check 2: `sandboxes`, a warning | The memory caps of the sandboxes running at once add up to more than the host has | Nothing if the tasks use less than their cap. Otherwise lower `rollout.vllm_generate_batch_size` |
| Check 3: `Skipping final incomplete batch`, and no `Global step 1` | Fewer than 4 task groups had all 4 sessions usable, so no step was trained | Read `status` and `error` in the session files |
| Check 3: sessions have model calls and no tool calls | The tool-call parser is of the wrong family | Fix `tool_call_parser` in the recipe |

For anything else in check 3, the `minebrew-run` skill has the table of what goes wrong in a run.

## 5. Hand over

Offer to delete `outputs/trial/`, with the command of step 4: it holds a full checkpoint of the model. Then
tell the user:

- The command of the real run is check 3 with nothing after the three files. `--ckpt.load_enable` after them
  resumes a run that stopped.
- The run lives in `outputs/train/data-harness-recipe/`, named after the three files: sessions under
  `rollouts/`, resumable checkpoints under `state/`, the final model under `hf/`.
- `mbrew rollout` with the same three files runs the tasks and trains nothing. That is how a checkpoint is
  measured: when it is done it prints one line with the sessions by status and the mean reward of the graded
  ones.

The `minebrew-run` skill covers launching, resuming, evaluating and Slurm.
