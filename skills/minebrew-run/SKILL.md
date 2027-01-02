---
name: minebrew-run
description: Launches, watches, resumes, evaluates and debugs MineBrew runs, on a workstation or on Slurm. Use when the user wants to start or resume training, evaluate a checkpoint, open the Board, submit to a cluster, or when a run hangs, crashes, runs out of memory, shows flat or zero rewards, or sessions keep timing out or failing.
compatibility: A MineBrew project folder with its three config files (the minebrew-new-project skill writes one), on a machine where `mbrew doctor` passes (the minebrew-install skill).
---

# Run, watch and debug

A run takes three TOML files (harness, data, recipe) and writes everything into one folder.

On a workstation, type the `mbrew`, `python`, `pkill` and `apptainer` lines of this page from the project
folder as `docker exec -i -w "$PWD" minebrew <command>` (the `minebrew-install` skill explains the form). On
a cluster the launcher starts the container (see "On Slurm").

The commands below take the project's three files from one variable. Set it to the real names. The lines are
bash; in zsh write `${=FILES}` where they say `$FILES`.

```bash
FILES="--harness harness/harness.toml --data data/data.toml --recipe recipe/recipe.toml"
```

Paths on this page that start with `docs/`, `examples/` or `minebrew/` are MineBrew's own files. Read them in
a MineBrew checkout, or inside the MineBrew image under `/opt/minebrew`.

## Find out, then ask

```bash
ls harness data recipe                          # the files to choose from
mbrew train $FILES --dry-run | grep '^dir ='    # the folder this run writes to
```

Ask the user what the commands cannot tell you:

- Which three files, when a folder holds more than one.
- Whether to continue or start over, when the run's folder already holds a checkpoint (`state/_actor/latest`).
  Recommend continuing if the files are unchanged. A new run needs its own `--out`.
- Whether to spend one trial step before a long run. Recommend it whenever a file changed.
- For an evaluation: which checkpoint and which tasks. Recommend the final export, on tasks kept out of
  training.
- On Slurm: account, partition, time limit and node count. Recommend 4 nodes for the first job, which tests
  the launcher.

## Launch

```bash
mbrew train $FILES              # run the tasks and train on them
mbrew rollout $FILES            # run the tasks and save the sessions, train nothing
mbrew train $FILES --dry-run    # print the resolved config, start nothing
```

- A config key may follow the files and wins over them: `--actor.adam.lr 1e-6`, `--runtime.backend docker`.
  A yes/no key needs no value: `--ckpt.load_enable`. Any other key typed without one stops with
  `--<key> needs a value`, except a key under `agent.settings`, `evaluator.config`, `builder.config` or
  `runtime.options`, or a reader's own key under `dataset`, which becomes `true`. `mbrew help <table>`
  lists a table's keys with their defaults.
- A key inside a list of tables cannot follow the files. Where the harness file lists several agents as
  `[[agent]]` tables, `--agent.model_name x` is refused, since it cannot say which agent it means. A key of a
  `[[runtime.prepare]]` or `[[agent.mcp_servers]]` table the files hold is refused the same way. Set it in the
  file.
- The run folder is `outputs/<train|rollout>/<data>-<harness>-<recipe>/`, named after the three files.
  `--out DIR` names another. Keys typed after the files do not change the name, so two runs that differ only
  in those need `--out`.
- `mbrew` logs to the terminal and keeps no copy. For a run that must outlive the terminal:

  ```bash
  mkdir -p outputs && nohup mbrew train $FILES > outputs/train.log 2>&1 &
  ```

- Stop a run with Ctrl-C in its terminal, or from another shell in the container with
  `pkill -f 'mbrew (train|rollout)'`, which stops every run there. The run then removes its sandboxes, which
  can take a few minutes (none is up before the `[board]` line, and the run ends at once). With `-9` the
  sandboxes stay up. Under Slurm: `scancel <job id>`.
- Ctrl-C on a `docker exec` line without `-t` ends that line only: the run goes on in the container. Do not
  add `-INT` to the `pkill`: a run started with `&` from a script ignores that signal.

## Before a long run

Do both whenever a file changed.

```bash
mbrew doctor $FILES
mbrew train $FILES --data.max_samples 8 --rollout.batch_size 4 --rollout.n_samples_per_task 4 \
  --train.max_steps 1 --algo.dynamic_filtering_enable false --out outputs/trial
```

- The doctor starts nothing. It checks the config, the GPUs the run asks for against the GPUs present, the
  model path, the vLLM parser names, the tasks and the memory the sandboxes may take. It ends with
  `Ready to brew.` or a count of things to fix, each with its fix. It takes the same keys after the files
  as `mbrew train`. With `--rollout.only` it checks the files for `mbrew rollout`. With `--nodes N` it holds
  the run's GPUs and sandboxes against N nodes like the one it runs on. Without the flag that is the nodes of
  the Slurm job it runs in, or one.
- Its `tasks` line counts the task images still to build. The first launch builds them before the model
  loads, `runtime.build_workers` at a time, and later launches reuse them. Tell the user the count, so the
  wait is expected.
- The trial builds the images of the first 8 tasks, starts 4 sessions of each and trains one step on 4 of the
  tasks. It passed when the log has a `Global step 1` line.
- `--algo.dynamic_filtering_enable false` lets the step happen whatever the rewards are. With the filter
  on, a model that passes or fails every task leaves no group to train on, and the trial ends without a
  step.
- `--out` keeps the trial out of the real run's folder. Without it the trial's checkpoint lands there, and a
  real run launched with `ckpt.load_enable` goes on from the trial.
- The trial ends by saving a checkpoint as large as a real one, about six times the model's weights: 102 GB
  for Qwen3.5-9B, whose weights are 18 GB. The final Hugging Face export adds 18 GB, and the snapshot saved
  with the checkpoint (`ckpt.save_hf`, on by default) 18 GB more: about 140 GB in all. Check `df -h .` first.
  `--ckpt.save_hf false --ckpt.disable_final_save` leaves the exports out. Once the trial passed, offer to
  delete `outputs/trial`, and delete it before another trial. On a workstation the folder belongs to root,
  so remove it through the container: `docker exec -i -w "$PWD" minebrew rm -rf outputs/trial`.
- A trial that ends with `Skipping final incomplete batch` and no `Global step 1` kept fewer than 4 task
  groups. A group is dropped when one of its sessions failed before it was graded. Run the script under
  "Evaluate" on `outputs/trial`. If it counts `ERROR` sessions, see "Sessions end in `ERROR`" below.

## Watch

Open the Board at `http://127.0.0.1:6006` on the Docker host. For a remote host, run
`ssh -L 6006:127.0.0.1:6006 <host>` first. Check the published port with `docker port minebrew 6006`.
If the Board picked a free port because `board.port` was taken, Docker won't publish it automatically.
Forward the address from the `[board]` log line with `ssh -L 6006:<address>:<port> <host>`.

- The Board lists every run in the same parent folder, so a second run needs no Board of its own. With no run
  going, `mbrew board outputs/` serves the runs under a folder.
- "overview" has the reward curve, the sessions trained at each step ("samples") and the load of the GPUs.
  Click a session to read it turn by turn. "metrics" has every curve and "config" the resolved config.
- Sessions appear once their step is trained. A `mbrew rollout` run has no steps, so the Board shows only its
  GPUs.
- In the run list, the star keeps a run at the top. The bin above the list removes the selected runs, the one
  shown and the ticked ones, from disk: the whole run folder, checkpoints and sessions included. It asks first,
  and a run that is still written to stays. Anyone who can open the Board can do this.

What a healthy run shows in its first steps:

| Look at | Healthy | Otherwise |
|---|---|---|
| The rewards under "samples" | The sessions of a task differ in reward | All 0 or all 1: fix the tasks or the reward before anything else. With `algo.dynamic_filtering_enable` such tasks are dropped before training and never show here: `rollout/group_all_fail_rate` and `rollout/group_all_pass_rate`, under "metrics", give their share in percent |
| `session/timeout`, under "metrics" | A small share of the trained sessions ran out of time | See "Many sessions end in `TIMEOUT`" below |
| `rollout/calls_dropped_rate` | 0, or close to it | The share of the model calls that no training trace took in. The agent calls the model for something beside its conversation, or `[builder]` leaves those calls out |
| `rollout/calls_drifted_rate` | 0 for text sessions of an agent that only appends to its history | The share of the trained calls whose prompt did not repeat the tokens sampled before it: the agent rewrites its history, or the chat template does |
| `rollout_abs_logratio` | Small, and level from step to step | A jump or a steady climb: the trainer scores the sampled tokens differently from the engines. `--debug.check_weight_update_equal` names weights the engines did not receive. `--debug.dump_rollout_logprobs <file>` writes both log-probs of one sequence, token by token. On a mixture of experts it is several times that of a dense model unless the recipe sets `actor.routing_replay`; `--debug.routing_agreement true` then logs how often the trainer's own choice of experts is the rollout's |

## The run folder

| Path | Holds |
|---|---|
| `run.json` | The resolved config and the start time. The value of every entry of an `env` table (`[env]`, `[evaluator.env]`, `[runtime.env]`, an agent's `env`) is stored as `***`, and the Board shows the same |
| `tasks.jsonl` | One task per line, including its image and unmasked task environment. Keep this file private |
| `rollouts/task_<id>/ses_<id>.json` | One file per session. A folder is one task group: the sessions of a task that ran together, under an id made for that group |
| `metrics.jsonl`, `samples/`, `hardware.jsonl` | What the Board shows: the numbers of each step, the sessions trained at each step, GPU polls |
| `state/_actor/global_step<N>/` | Resumable checkpoints, one every `ckpt.save_steps` steps and one when the run ends by itself. `state/_actor/latest` names the newest. The last `ckpt.dcp_max_num` are kept |
| `state/_hf/global_step<N>/` | A Hugging Face snapshot with each checkpoint, or every `ckpt.save_hf_steps` steps. `ckpt.save_hf = false` in the recipe leaves them out. The last `ckpt.max_num` are kept |
| `hf/` | The final Hugging Face export, written when training finishes. A run that was stopped, or ran out of job time, has none |

In a session file, `status` (`COMPLETED`, `TIMEOUT` or `ERROR`) and `error` say how the session ended,
`metadata` names its task, `timing` has the milliseconds of each stage, and `trajectory.metadata.evaluation`
holds what the reward returned. The `command` and `harbor` rewards keep the end of their test output there,
as `output_tail`.

## Resume

Send the same command again with `--ckpt.load_enable`:

```bash
mbrew train $FILES --ckpt.load_enable
```

- The run loads the newest checkpoint in its folder and goes on at the next step. The folder must be the same
  one: the same three file names, or the same `--out`.
- A run that was stopped or killed can resume only if its recipe sets `ckpt.save_steps`. Without that key a
  checkpoint is written only when the run ends by itself: its steps are done, its tasks are used up, or
  `train.stop_at` is reached. Steps trained after the newest checkpoint are trained again.
- With no checkpoint in the folder the flag changes nothing, so it may be on the first launch too.
- Without the flag, a second launch of the same files starts at step 0 inside the old run's folder, and
  warns: `[mbrew] <run folder>/state holds a checkpoint, and this run starts at step 0 in the same folder.`
  A fresh run of the same files needs a new `--out`.
- Tasks that were sent out but not yet trained on when the run stopped run again from the start.
  `ckpt.open_tasks = "reuse"` keeps the sessions they had finished and runs only the missing ones. `"skip"`
  leaves the tasks out, for a task that brought the run down. The key is read when the run resumes. With
  `actor.routing_replay`, write `"reuse"` for the first launch too: the run then saves each session's experts
  beside it, which a resume needs, and deletes them when it no longer does.

## Evaluate

`mbrew rollout` runs every task and saves the sessions. Score the base model and the trained one on the same
tasks:

```bash
mbrew rollout $FILES --out outputs/rollout/base --data.max_samples 200
mbrew rollout $FILES --out outputs/rollout/trained --data.max_samples 200 \
  --actor.model_name_or_path "$PWD/outputs/train/<run>/hf"
```

- Give each evaluation its own `--out`. The two commands have the same three files, so without it they share
  one folder, and `mbrew rollout` leaves out every task that already has a session there, unless all of them
  ended in `ERROR`. That rule also lets an evaluation that was stopped go on: send the same command again. A
  task that was running when it stopped keeps the sessions it had finished, and is run again only when it
  had none.
- `hf/` exists once training finished. For a run that is still going or was stopped, use a snapshot,
  `state/_hf/global_step<N>`.
- Each task runs `rollout.n_samples_per_task` sessions, as in training. Lower it for a cheaper pass, down to
  `--rollout.n_samples_per_task 1`.
- Training draws from every task of the data file. For a fair comparison, score on tasks it never saw: a
  second data file whose `path` under `[dataset]` holds tasks kept aside, passed as `--data`. Ask the user
  whether they kept some.

The Board plots no reward for these runs. An evaluation prints one line with it when it ends:

```
[rollout] 15 sessions: 5 COMPLETED, 5 ERROR, 5 TIMEOUT. Mean reward 0.625 over the 10 graded.
```

The line counts the sessions of that launch. An evaluation that was stopped or failed prints it too, for the
tasks that had finished. For an evaluation that was stopped and sent again, for a trial, or for the `error`
of the sessions that failed, read the session files:

```bash
python - outputs/rollout/trained <<'EOF'
import collections, json, pathlib, statistics, sys
ends, errors, rewards = collections.Counter(), collections.Counter(), []
for file in pathlib.Path(sys.argv[1], "rollouts").glob("task_*/ses_*.json"):
    session = json.loads(file.read_text())
    ends[session["status"]] += 1
    if session["status"] == "ERROR":
        errors[(session["error"] or "")[:40]] += 1
    grade = session["trajectory"]["metadata"].get("evaluation") or {}
    if grade.get("outcome_reward") is not None:
        rewards.append(grade["outcome_reward"])
print(ends)
print(errors.most_common(5))
print(f"mean reward {statistics.fmean(rewards):.3f} over {len(rewards)} sessions" if rewards else "no session was graded")
EOF
```

The first line counts the sessions by how they ended. The second has the most frequent `error` of those that
ended in `ERROR`, cut to 40 characters. A session that failed before it was graded is left out of the mean.

## On Slurm

One job holds the whole run. `examples/skill2env/recipe/slurm/mbrew.sbatch`, in the MineBrew checkout, starts
a Ray cluster over the job's nodes, each inside the MineBrew image, and runs `mbrew` on the first. The cluster
needs enroot and its Pyxis plugin, which run container images under `srun`. The launcher has run on one such
cluster, and not since it was generalized for others: treat the first job as a test of it.

Set up once, as `docs/slurm.md` describes step by step: the image as an enroot file, the launcher's folder
copied to `recipe/slurm/`, the cluster's values in `slurm.env`, and the Apptainer backend in the harness
file. Then send jobs from the project folder:

```bash
sbatch -A <account> -p <partition> -t <time> --nodes 4 recipe/slurm/mbrew.sbatch train \
  --harness harness/harness.toml --data data/data.toml --recipe recipe/slurm/reinforcek_qwen38_27b.toml \
  --rollout.vllm_generate_batch_size 16
```

- What follows the script name is the `mbrew` command line. `rollout` in place of `train` evaluates.
- The recipe names the model too, Qwen3.8-27B as shipped. For the project's own, change its model keys to
  those of `recipe/recipe.toml`: `model_name_or_path` under `[actor]`, the `[vllm]` and `[vllm.args]` tables,
  and `attn_implementation` under `[fsdp]`.
- The script asks for 32 nodes of 8 GPUs, and `--nodes` on the `sbatch` line wins. The split follows from the
  job: half of its nodes train and half serve, one engine a GPU. The recipe writes its task groups running at
  once for 32 nodes, one an engine, and the key above keeps that on 4 nodes. `docs/slurm.md` has the reason.
- For the first job, add
  `--data.max_samples 32 --rollout.batch_size 8 --train.max_steps 1 --algo.dynamic_filtering_enable false --out outputs/launcher-test`:
  32 task images to build and one small step, in a folder of its own. Delete the folder afterwards.
- `mbrew doctor` and `--dry-run` need the image as well: "Check before you queue" in `docs/slurm.md` has the
  `srun` line. It runs the doctor on one node, so give it the job's node count, `--nodes 4`, and the same
  key after the three files as the `sbatch` line has. Its `run gpus` line then shows the split the job gets.
- The log is `slurm-<job id>.out` in the project folder. Its `[board]` line has the Board's address and port.
  Reach it through the login node: `ssh -L 6006:<address>:<port> <login host>`, then open
  `http://localhost:6006`.
- The recipe saves a checkpoint after every step and sets `ckpt.load_enable`. A preempted job goes on by
  itself, where the cluster queues such jobs again. A job that runs out of time saves a checkpoint, then ends
  as failed with `--train.stop_at: no time for another step`. That is the planned end: send the same line
  again. Slurm tells a job its end time from version 23.02 on. An older one cuts the job at its limit, and
  the next job goes on from the last step's checkpoint.
- Sandboxes have no memory cap in a job. A watchdog on every node ends a task that is about to take the node,
  and logs the node's memory to `outputs/memwatch/<job id>/<node>.log` (to `memwatch/` in the run folder when
  `--out` names it).

## When something is wrong

Find the stage first. The log passes these marks in order, and the last one printed tells how far the launch
got:

1. `[tasks] N tasks, M images to build`: the config held and the tasks were read.
2. `[board] http://...`: the task images exist.
3. `[rollout] run <id>: gateways at ...`: the engines loaded the model.
4. `Task <id> completed with N results`: the first sessions ended.
5. `Global step 1: {...}`: the first training step ended.

| Symptom | Look at | Usual cause |
|---|---|---|
| `The config has N problem(s)` | The message: it names each key, and the key you may have meant | A typo, or values that do not fit together. Repeat with `--dry-run` until it prints the config |
| `Task <name>: ...` before any image is built | The message | A harness, builder or reward that does not load, or a setting or `config` key it refuses: see the `minebrew-harness` and `minebrew-reward` skills |
| `[tasks] failed i/M: <image>` | The first error, printed after the last build | The task's Dockerfile, a base image that cannot be pulled, or the agent's install in that image. The run goes on without those tasks: see the `minebrew-data` skill |
| `N task(s) do not fill one training step` | `data.max_samples`, and the tasks left out by failed builds | Fewer tasks than one step trains on. Lower the key the message names, or run more tasks |
| `This run needs N GPUs and the cluster has M` | The recipe | It writes `vllm.num_engines` or `actor.num_gpus_per_node`, and they add up to more GPUs than the machine has. Without the two keys the split follows from the machine: see the `minebrew-recipe` skill |
| `No GPU is left to serve the model` | `mbrew doctor`, for the GPUs a run sees | One GPU cannot train: run `mbrew rollout`. With more, a reference model or a critic takes the GPUs that would serve: see the `minebrew-recipe` skill |
| `vllm.args.<name>: vLLM <version> has no such engine argument` | The message: it names the closest argument | A name under `[vllm.args]` that is mistyped, or that this vLLM does not have. The table is handed to vLLM as written |
| `A run needs 65536 open files` | `ulimit -n` | The container was started without `--ulimit nofile=65536:65536`: see the `minebrew-install` skill |
| The log stops before mark 3 | The first traceback, from a `RolloutRayActor` | The model with a context of `data.max_len` does not fit the engine's GPU, or the model path is wrong: see the `minebrew-recipe` skill |
| `0 tasks to run` from `mbrew rollout` | The run folder | An earlier evaluation saved its sessions there: give this one its own `--out` |
| `Task <id> completed` lines keep coming, far more than `rollout.batch_size`, and no `Global step` | The `Filtered out group` lines in the log, and the script under "Evaluate" | Every task group is dropped: its sessions all score the same, or one of them failed. Fix the reward or the tasks, or see "Sessions end in `ERROR`" |
| Out of memory in training | The traceback of a `PolicyModelActor` | Lower `data.train_max_len`: see the `minebrew-recipe` skill |
| The host runs out of memory | `dmesg` in the container, for `Out of memory: Killed process` lines (on the host it needs `sudo`). Under Slurm, the watchdog's log | Too many sandboxes at once, `rollout.vllm_generate_batch_size` times `rollout.n_samples_per_task`. The first is derived as 32 sessions an engine: write a lower one in the recipe, or lower `runtime.memory_mb` |
| Connections on one host break for a minute: `Server disconnected without sending a response`, a Ray actor that is suddenly unavailable | `sudo dmesg` on the host, for `neighbor table overflow` | More than about 500 sandboxes with a network of their own (`runtime.network = "ptp"`). Each takes two entries of the kernel's neighbor table, which holds 1024 by default. Run fewer, or have the host's owner raise `net.ipv4.neigh.default.gc_thresh3` (and `gc_thresh2` with it) |
| Many sessions end in `TIMEOUT` | `session/run_ms` on the Board, `error` and `timing` in a session file | `rollout.session_timeout` is too short for the tasks, or the engines serve too many sessions: write a lower `rollout.vllm_generate_batch_size` than the run resolved to. Timed-out sessions with the error `session execution timeout`, whose `init_ms` and `run_ms` together are far below `session_timeout`, have a third cause: their gateway got more sessions than it runs at once, and they waited for a place with their time already running. The derived gateway keys leave a place for every session, so look for `rollout.gateway_count` or `rollout.gateway_concurrency` in the recipe: remove them, or keep `rollout.gateway_concurrency` at or above `rollout.n_samples_per_task` (the `minebrew-recipe` skill has the rule) |
| Sessions end in `ERROR` | `error` in a session file | The next table |
| Reward flat after many steps | "samples" over several steps | Tasks too hard or too easy for this model, a reward that can be gamed, or a learning rate too low: see the `minebrew-recipe` skill |

| `error` starts with | What failed | Next |
|---|---|---|
| `runtime initialization failed` | The sandbox did not start, or one of its set-up steps failed | The set-up logs of a kept session, and a command in the task's image by hand (both below) |
| `agent execution failed` | The harness raised while it set up the agent | The `minebrew-harness` skill |
| `step N exited with code C` | The agent's command ended with an error. The session is still graded | The agent's log in a kept session (below). Codes 137 and -9 mean it was killed, as a sandbox over its memory cap is |
| `evaluator failed` | The reward raised | The `minebrew-reward` skill |
| `session cancelled` | The run was ending | Nothing |

To see what an agent printed and what a reward wrote, run a few sessions and keep their working folders:

```bash
mbrew rollout $FILES --out outputs/debug --data.max_samples 2 --rollout.n_samples_per_task 2 --debug.keep_sessions
```

- The folders are under `outputs/debug/rollouts/sessions/`, or under `rollout.session_dir` when the recipe
  sets it. Without the flag a folder is removed when its session ends.
- A folder is named `session-<session id>-<random>`, with the id of its session file, `ses_<session id>.json`.
- On a workstation the kept folders belong to root. Where the host user gets `Permission denied`, list and
  read them through the container: `docker exec -i -w "$PWD" minebrew ls <folder>`, and `cat <file>` the same
  way.
- `logs/agent/` has what each agent command printed (`step.NN.stdout.log`, `step.NN.stderr.log`) and the
  agent's own output (`pi.txt` for pi). `logs/prepare.NN.stdout.log` and `logs/prepare.NN.stderr.log` have
  the sandbox's set-up steps. `artifacts/` has what the reward wrote: `command.log` for `command`,
  `verifier.stdout.log` for `harbor`.

To look inside a sandbox, run a command in a task's image by hand. `tasks.jsonl` names the image:

```bash
python -c "import json; print(json.loads(open('outputs/debug/tasks.jsonl').readline())['runtime']['image'])"
docker run --rm <image> bash -c '<command>'                                                       # Docker backend
apptainer exec --writable-tmpfs --no-mount home,cwd,tmp --pwd / <file.sif> bash -c '<command>'    # Apptainer backend
```

These need no terminal. A shell (`docker run --rm -it <image> bash`, or `apptainer shell` with the same
flags and no `bash -c '<command>'`) works only for a user at one.

After a run was killed with `-9`, or its log has `gateway(s) did not close in 300s`, sandboxes may still be
up. The log line `[rollout] run <id>: gateways at ...` has the run's id:

```bash
docker ps -a --filter label=minebrew.run=<id>    # Docker backend
apptainer instance list                          # Apptainer backend: minebrew-<id>-...
```

Ask the user before you remove them, with `docker rm -f <names>` or `apptainer instance stop 'minebrew-<id>-*'`.

## Prove it worked

| After | Proof | If it is missing |
|---|---|---|
| A launch | `Global step 1` in the log, and a first line in `metrics.jsonl` | The last mark in the log names the stage: see "When something is wrong" |
| A resume | `Loading the checkpoint` in the log, then `checkpoint_states: {... 'global_step': N}`, and the next `Global step` is N + 1 | The folder is another one (file names, `--out`), or it holds no checkpoint (`ckpt.save_steps`) |
| An evaluation | The log has a `[rollout] N sessions: ...` line, where N is the tasks this launch ran times `rollout.n_samples_per_task`, few of them `ERROR` | `error` in the session files: the script under "Evaluate" counts the most frequent |
| A Slurm job | `squeue -j <job id>` lists it, and `slurm-<job id>.out` reaches `[board]` | The table of start-up failures in `docs/slurm.md` |
