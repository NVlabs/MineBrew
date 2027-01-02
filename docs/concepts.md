# How MineBrew works

MineBrew records the model calls your agent makes in a sandbox. You decide how to turn those calls into
training traces and how to reward them.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../assets/guide-dark.png">
    <img src="../assets/guide-light.png" alt="The training loop, and the five things you bring to it" width="820">
  </picture>
</p>

## One step of the loop

1. `rollout.batch_size` tasks are drawn from the dataset. Each is run `rollout.n_samples_per_task` times. The
   runs of one task are a task group.
2. Every run is a session. It gets a fresh sandbox: a container started from the task's image, with the agent
   already installed in it.
3. The agent works on the task. Its model calls go to a gateway, which forwards them to the engines that serve
   the policy (the model being trained) and records every call with its token ids and log-probabilities. From
   the second call on, the engine gets the recorded tokens of the session plus the agent's new messages, so the
   policy always answers the very tokens it is later trained on.
4. When the agent stops, a trajectory builder turns the recorded calls into training traces, and an evaluator
   scores the session.
5. The trainer turns the rewards into advantages (how much better a session did than a baseline, such as the
   mean of its group) and updates the policy.
6. The new weights are pushed to the engines, and the sessions that follow run on them.

`mbrew rollout` takes the same files, runs every task through steps 2 to 4 and trains nothing. Use it to
evaluate a model: when the tasks are done it prints one line, the sessions by status and the mean reward of the
graded ones.

## The pieces

| Piece | What it does | Package | You can swap it |
|---|---|---|---|
| Dataset reader | Turns a dataset on disk into tasks | `minebrew/datasets` | Yes: a function |
| Task images | A task's environment with the agent installed in it. Tasks with the same environment share one | `minebrew/datasets/images.py` | No |
| Runtime | Starts and stops a sandbox, runs commands in it | `minebrew/runtime` | Yes: a class |
| Harness | Installs one agent and starts it on a task | `minebrew/harness` | Yes: a class |
| Gateway | Runs the sessions, passes the agent's model calls to the engines and records them | `minebrew/gateway` | No |
| Trajectory builder | Recorded calls into training traces | `minebrew/trajectory/builder` | Yes: a class |
| Evaluator | Scores a session | `minebrew/trajectory/evaluator` | Yes: a class |
| Engines | vLLM servers that sample from the policy | `minebrew/engine` | No |
| Trainer | Advantages, the loss, training over several GPUs, checkpoints | `minebrew/trainer` | By config |
| Board | The live dashboard of a run | `minebrew/board` | No |

[plugins.md](plugins.md) shows how to write each of the swappable ones.

## A run is three files

```bash
mbrew train --harness h.toml --data d.toml --recipe r.toml
```

| File | Tables it usually holds | Answers |
|---|---|---|
| `--harness` | `[agent]`, `[builder]`, `[runtime]` | Which agent, and what sandbox its tasks run in |
| `--data` | `[dataset]`, `[evaluator]`, `[rollout]` | Which tasks, how a session is scored, how long it may take |
| `--recipe` | `[actor]`, `[vllm]`, `[data]`, `[rollout]`, `[algo]`, `[fsdp]`, `[ckpt]` | Which model (in `[actor]`, `[vllm]` and `[fsdp]`), the algorithm, batch sizes |

- MineBrew reads the harness, data and recipe files in order. Later values win. Relative paths start in
  the directory where you run `mbrew`.
- MineBrew derives the GPU split, engine context length and concurrency unless you set them explicitly.
- Command-line overrides such as `--actor.adam.lr 1e-6` and `--ckpt.load_enable` take precedence.
  Edit an `[[agent]]` pool in the file so each setting applies to the intended agent.
- Preview the config with `--dry-run`. See [the config reference](config.md) or use `mbrew help` for defaults.

[`examples/skill2env/`](../examples/skill2env/README.md) is a full set of working files.
[`examples/clm_deepresearch/`](../examples/clm_deepresearch/README.md) adds plugins of its own: an agent, a dataset and
a reward.

## What a launch does, in order

| Stage | What happens | Stops here |
|---|---|---|
| Config | The files are merged and checked | A typo, values that do not fit together |
| Tasks | The dataset is read. Every harness, runtime, builder and evaluator the tasks name is loaded | A plugin that does not load, a `config` key it does not take, a task without `metadata` of its own |
| Images | Missing task images are built and checked. An image is named by a hash of what builds it, so one that exists is reused | No image could be built. A task whose image fails to build is left out, and the log names the image. `mbrew train` stops when the tasks that are left do not fill one training step |
| Cluster | Ray starts: it runs the engines, the gateways and the trainer as its workers. The GPUs the run asks for are counted | More GPUs asked for than present |
| Board | The dashboard comes up, before the models load | |
| Engines | vLLM loads the policy on the rollout GPUs | A model that does not fit, a wrong parser name |
| Gateways | They start and reach the engines | |
| Trainer | The policy is loaded again, on the training GPUs. `mbrew rollout` skips this | A model that does not fit |
| Loop | Rollouts and training steps, with checkpoints | |

Run `mbrew doctor` with the same three files to check the config, load plugins and count missing images
before building them. It also checks GPU counts, vLLM parsers and whether the dataset can fill a step.
Use `--nodes N` to check a planned Slurm allocation from one representative node.

## A session

The gateway uses separate worker pools for setup, execution and scoring. Each session gets a fresh sandbox.

| Stage | What happens |
|---|---|
| INIT | The sandbox starts, and the task's `runtime.prepare` steps run in it |
| RUN | The harness's `setup` runs, then its commands run the agent. The agent's model calls pass through the gateway |
| POSTRUN | The builder makes the trajectory, the evaluator scores it, the sandbox stops |

- A session ends as `COMPLETED`, `TIMEOUT` or `ERROR`. An `ERROR` is, for example, a sandbox that did not
  start, an agent command that failed or an evaluator that raised.
- A session has `rollout.session_timeout` seconds, counted from the start of INIT. One that runs out is stopped
  and scored as it stands, with at least `rollout.postrun_grace` seconds for the builder and the evaluator.
  With `rollout.drop_timeouts` it is not scored.
- A session that ends without rewards (a sandbox that did not start, an evaluator that raised, a dropped
  timeout) takes its whole task group out of the training step.
- The gateway turns a scored session into training samples and keeps their tensors on its own node. The trainer
  fetches them when it needs them.

## The run folder

The default run directory is `outputs/<train|rollout>/<data>-<harness>-<recipe>/`. Override it with `--out`.

Keep this directory private. The Board can show conversations and delete runs. Task files can contain
environment values, so pass credentials to workers by name with `rollout.forward_env`.

| Path | Holds |
|---|---|
| `run.json` | Start time and config for the Board. All `env` values and common credential fields appear as `***` |
| `tasks.jsonl` | The tasks as they ran, one per line, each with its image |
| `rollouts/task_<group id>/ses_<session id>.json` | One file per session: status, error, timing, and the trajectory with its rewards |
| `rollouts/task_<group id>/ses_<session id>.routes.npz` | The experts the engine chose for the session's tokens. Only with `actor.routing_replay` and `ckpt.open_tasks = "reuse"`, and only until a checkpoint no longer needs them |
| `rollouts/sessions/` | The working folder of each running session: the agent's logs and what the evaluator wrote. It is removed when the session ends, unless the run has `--debug.keep_sessions`: a kept folder is named `session-<session id>-<random>`, with the id of its session file. `rollout.session_dir` names another place |
| `metrics.jsonl`, `samples/` | The curves of a training run and the sessions of each step, for the Board |
| `hardware.jsonl` | GPU load and memory over time, for the Board |
| `state/` | Resumable checkpoints under `_actor/`: weights, optimizer and scheduler state. One is saved every `ckpt.save_steps` steps, and one when training ends. Hugging Face snapshots are saved with them under `_hf/`, so a stopped run leaves a model to load. `ckpt.save_hf = false` leaves them out |
| `hf/` | The Hugging Face export written when training ends |

- `--ckpt.load_enable` resumes training from the latest checkpoint in `state/`, so a resumed run needs the same
  run folder. Without it, `mbrew train` into a folder that holds a checkpoint starts at step 0 and prints a
  warning.
- `mbrew rollout` launched again on the same folder skips the tasks that have a saved session, unless it ended
  in `ERROR`.
- `mbrew board outputs/` serves the Board for every run under a folder.

## Words used in this project

| Word | Meaning |
|---|---|
| Task | An instruction, an environment to work in, and a way to score the result |
| Task group | The sessions of one task in one step. Estimators such as `rloo` and `dr_grpo` compare their rewards with each other |
| Trace | One stretch of tokens the policy generated, with the prompt it saw: the unit of training |
| Trajectory | The traces of one session and their rewards |
| Step | One batch of task groups rolled out and trained on |
