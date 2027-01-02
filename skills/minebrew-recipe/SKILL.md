---
name: minebrew-recipe
description: Writes or tunes the recipe file of a MineBrew run, which names the model and sets the GPU split between serving and training, batch sizes, sequence lengths, the learning algorithm and checkpoints. Use when the user asks which settings fit their GPUs, wants to use a different or larger model, hits out-of-memory in training or serving, wants faster steps, wonders which algorithm or learning rate to use, asks how much disk checkpoints take, or a launch is refused because values do not fit together.
compatibility: A MineBrew project folder and the mbrew CLI.
---

# Size the run

The recipe sets the model, algorithm, batch sizes and checkpoint schedule. MineBrew derives the GPU split,
context length and concurrency unless the recipe overrides them. Preview the result with `mbrew train`
plus the three files and `--dry-run`. Run `mbrew help <table>` for defaults.

Paths on this page that start with `docs/`, `examples/` or `minebrew/` are MineBrew's own files. Read them in
a MineBrew checkout, or inside the MineBrew image under `/opt/minebrew`.

## Read the machine, then ask

```bash
mbrew doctor --json
```

Run it in the project folder and read three facts: `facts.gpus` (how many, and `memory_gb` of each),
`facts.system.memory_gb` (host memory) and `facts.free_gb["."]` (free GB on the disk the run writes to).

On a workstation, type each `mbrew ...` and `python ...` line of this page as
`docker exec -i -w "$PWD" minebrew <line>`, from the project folder. The `minebrew-install` skill explains it.

Edit the file the project has: `recipe/recipe.toml` when it was made with the `minebrew-new-project` skill. A
project without one gets a copy from the MineBrew checkout in its `recipe/` folder:
`examples/skill2env/recipe/workstation/reinforcek_qwen35_9b.toml` for one machine or
`examples/skill2env/recipe/slurm/reinforcek_qwen38_27b.toml` for a cluster (`docs/slurm.md` copies that one with its
launcher). The template's recipe names Qwen3.5-9B and no GPU count. The workstation recipes name the same
model, and their `fsdp.cp_size` and `data.train_max_len` are written for the four training GPUs of an 8-GPU
machine. The Slurm folder has a recipe for Qwen3.8-27B and one for Qwen4-35B-A3B, both with sizes written for
32 nodes of 8.

Ask the user what the doctor cannot know, and do not guess it:

- Which checkpoint to train: a Hugging Face id or a local folder, and which model family it belongs to. With
  no model in mind, recommend `Qwen/Qwen3.5-9B`, the model the template names and the workstation recipes
  were run with.
- How many of the GPUs the run may take. Recommend all of them: a run splits every GPU it sees. For fewer,
  write `vllm.num_engines` and `actor.num_gpus_per_node`.
- For a Slurm job, how many nodes it gets. `docs/slurm.md` says what follows from the node count, and the
  one key to pass with it.

## The model keys

The model's keys are `model_name_or_path` under `[actor]`, the parsers under `[vllm]` and
`attn_implementation` under `[fsdp]`:

```toml
[actor]
model_name_or_path = "Qwen/Qwen3.5-9B"    # Hugging Face id, or a local folder

[vllm]
tool_call_parser = "qwen3_xml"            # required: how vLLM reads this model's tool calls
reasoning_parser = "qwen3"                # for a model that thinks before it answers; drop the line otherwise

[fsdp]
attn_implementation = "sdpa"              # the trainer's attention kernel; every shipped recipe sets this one
```

- For Qwen3.5 and Qwen3.8, keep the model keys of a shipped recipe. Its `[vllm.args]` table has the engine
  arguments those models were run with. For Qwen3.8-27B in a recipe that names the 9B, set
  `actor.model_name_or_path = "Qwen/Qwen3.8-27B"`: the other model keys are the same for both.
- For Qwen4-35B-A3B, start from `examples/skill2env/recipe/workstation/reinforcek_qwen4_35a3b.toml`: almost every
  model key differs. `examples/skill2env/recipe/slurm/reinforcek_qwen4_35a3b_128h200.toml` is its cluster recipe,
  for 16 nodes. It is a mixture of experts with a 20B n-gram table beside it, and the recipe says what
  that takes:
  - `actor.language_model_only = true` builds no vision tower, in the trainer and in the engines. The model
    cannot train on images under context parallel. Agents are told it reads no images.
  - `[actor.freeze]` freezes the table by its exact parameter name. That is the one form in which AutoModel
    holds it in bf16, 38 GB over the training GPUs. A frozen weight is never sent to the engines.
  - `fsdp.ep_size` splits the experts over the training GPUs. It must be above 1 for a mixture of experts,
    and divide both 256 and the training GPUs.
  - `fsdp.attn_implementation = "fa4"` is the kernel of its sparse attention. One GPU's share of a trace
    times `data.train_max_len` must stay under 2^31: up to 92k tokens with `cp_size = 4`, and up to
    131040 with `cp_size = 8`, 32 short of a full 128k window. `"flex"` has no such limit and compiles for minutes at the first step.
  - The table is split by rows over all the training GPUs, so their count must divide its 160,003,584 rows:
    2, 4 and 8 do, and so do the 128 of the Slurm recipe.
  - `actor.routing_replay = true` trains each token through the experts the engine chose for it in the
    rollout. Left to choose again, the trainer picked other experts for half of the tokens, and its log-probs
    were 0.04 from the rollout's, against 0.015 with the replay. The key needs the prefix cache and takes no
    images and no `fsdp.packing_samples`. It fits any mixture of experts whose router AutoModel can replay,
    and a model without one stops the launch.
  - `tool_call_parser` and `reasoning_parser` are both `qwen4`. The reasoning effort is `xhigh`, `high`,
    `low` or `none`.
- For Muse Glimmer 1.5 (30B), start from `examples/skill2env/recipe/slurm/reinforcek_muse_glimmer_32h200.toml`,
  written for 4 nodes. It is a dense model that also reads images:
  - `tool_call_parser` and `reasoning_parser` are both `muse`. vLLM's `muse_glimmer` pair is for Glimmer 1.0. On
    1.5 it drops the note the model writes beside a tool call, and turns JSON text in a string argument into an
    object. Sessions still complete under it, but the next prompt then lacks a note the model sampled, and the
    log-probs the trainer recomputes are far from the rollout's (`rollout_gate_kl` 0.010 against 0.002).
  - `actor.language_model_only = true`: the pinned vLLM reads images as Glimmer 1.0 does. The model's config
    has no switch that leaves the vision tower out, so the trainer builds it, frozen, and the export holds it
    unchanged.
  - `fsdp.attn_implementation = "te"`: Transformer Engine runs the model's sliding-window layers under context
    parallel.
  - The reasoning effort is `xhigh`, `high`, `medium` or `low`.
  - Its chat template writes the day into the system prompt. The gateway gives a session the day it started on
    for all of its calls, so one that runs over midnight keeps its prompt.
- `[vllm.args]` holds arguments of the vLLM engine under vLLM's own names, handed over as written, such as
  `kv_cache_dtype = "fp8"` for a KV cache half the size. `mbrew help vllm.args` lists the ones runs have
  needed. After the files it is typed as `--vllm.args.kv_cache_dtype fp8`. A name this vLLM does not have
  stops the launch before an engine loads:
  `vllm.args.<name>: vLLM <version> has no such engine argument. Did you mean ...?`.
- `[fsdp.backend]` does the same for the trainer's kernels, in a model AutoModel implements itself:
  `dispatcher`, `linear`, `experts`, `rms_norm` and `gate_precision`. `mbrew help fsdp.backend` says what
  MineBrew sets them to. The shipped recipes leave the table out.
- A model that also reads images trains its language part alone. `actor.freeze_visual_encoder` is true by
  default, and changes nothing for a text-only model.
- The parsers are vLLM's, one per model family. List the names this vLLM has:

  ```bash
  python -c "from vllm.tool_parsers import ToolParserManager as M; print(M.list_registered())"
  python -c "from vllm.reasoning import ReasoningParserManager as M; print(M.list_registered())"
  ```

  If no name matches the family, ask the user, or read the model card for the parser it is served with. A
  parser of the wrong family loads without an error and shows later, as sessions whose model calls carry no
  tool calls.
- A local folder must be visible inside the container at the same path. A Hugging Face id is downloaded at the
  first launch: mount a cache into the container, and pass `HF_TOKEN` for a gated model (the `minebrew-install`
  skill has both flags). The doctor's `model` line in check 2 says whether the model is already in the cache.
  It warns about a relative path that does not exist inside a folder that does, such as `models/qwen-9` beside
  a `models/` folder: that looks like a mistyped local path, and the launch would read it as a Hugging Face id.
  With `HF_HUB_OFFLINE=1` set, a model that is not in the cache fails the line, since nothing is downloaded.

## Split the GPUs

Engines serve the model to the agents while trainers update it, on separate GPUs. Serving takes
`vllm.num_engines` x `vllm.tensor_parallel_size` GPUs, training `actor.num_nodes` x `actor.num_gpus_per_node`.
A recipe that writes none of these gets the split from the machine, half and half:

| Key | Derived as | 8 GPUs | 4 GPUs | 2 GPUs |
|---|---|---|---|---|
| `actor.num_gpus_per_node` | Half the GPUs, rounded down | 4 | 2 | 1 |
| `vllm.num_engines` | The GPUs that do not train, one engine each | 4 | 2 | 1 |
| `fsdp.cp_size` | The training GPUs | 4 | 2 | 1 |
| `rollout.vllm_generate_batch_size` | 32 sessions an engine: two task groups of 16 | 8 | 4 | 2 |
| `rollout.gateway_count` | Gateways of 32 places, for twice the sessions running at once | 8 | 4 | 2 |

`data.train_max_len` is not derived. Start at 16384 x `cp_size`: 65536, 32768 and 16384 for the three machines.

- A written value wins, and the keys left out follow it. With `actor.num_gpus_per_node = 2` on 8 GPUs, six
  engines serve and `cp_size` is 2. To give training more or fewer GPUs, write that one key.
- The shipped workstation recipes write `fsdp.cp_size = 4`. On fewer than 8 GPUs they stop with
  `fsdp.cp_size * fsdp.tp_size (4) must divide the training GPUs`: remove the line or set it, and lower
  `data.train_max_len` with it. The template's recipe writes no `cp_size`.
- An odd GPU serves: in the recorded run below, the trainers were the side that waited. Six GPUs give a
  `cp_size` of 3, which has not been run, so check 3 under "Check it" is its test.
- One GPU cannot train: `mbrew train` stops with `No GPU is left to serve the model`. `mbrew rollout` trains
  nothing and gives every GPU to the engines. On a machine that trains with half of them, twice as many
  sessions then run at once.
- An engine holds the weights in bf16, about 2 GB per billion parameters (18 GB for Qwen3.5-9B, 52 GB for
  Qwen3.8-27B). What is left of its share of the GPU (`vllm.gpu_memory_utilization`, 0.9 by default) is the KV
  cache, the memory that holds the sessions' contexts. A model too large for one GPU needs
  `vllm.tensor_parallel_size` of 2 or more. Every engine then takes that many GPUs, and as many engines start
  as fit on the GPUs that do not train.
- `fsdp.cp_size` (context parallel) splits one long sequence over that many GPUs. The training GPUs divided by
  `cp_size` are the data-parallel groups, each training its own sessions. Derived, it is every training GPU
  of a node: one group a node, which fits the longest traces. Data parallel is much faster. Where a trace of
  `data.train_max_len` fits on half of the training GPUs, write half the `cp_size`, and two traces train at
  once: `cp_size = 2` on four training GPUs. Each GPU then holds twice the tokens, so read "Set the lengths"
  first. `cp_size` must divide the training GPUs: the launch refuses one that does not.
- In a Slurm job of several nodes, half of the nodes train (`actor.num_nodes`), each with all its GPUs, and
  the other half serve. An odd node serves.
- A recipe that writes counts for more GPUs than the machine has is refused at launch
  (`This run needs N GPUs and the cluster has M`).
- The shipped recipes train one model. A loss with a KL term to a reference model (`algo.kl.init_coef` above 0,
  the default under every loss but `unclipped_is`) adds `ref.num_nodes` x `ref.num_gpus_per_node` GPUs, 1 x 8
  by default. A critic (`algo.advantage.estimator = "gae"`) adds as many as the actor has. Both count as
  training GPUs, and the derived split may then leave none to serve
  (`No GPU is left to serve the model: 8 here, 12 train`): write `actor.num_gpus_per_node` and the two `ref`
  keys so that some are left. `train.colocate_fsdp_models = true` puts all three on the actor's GPUs, and
  then `ref.num_nodes` and `ref.num_gpus_per_node` must equal the actor's: the launch refuses a run where
  they differ.

After a few steps, the Board's metrics tab shows which side waits for the other:

| Metric | It means | Change |
|---|---|---|
| `timing/actor_idle_wait` is a large part of `timing/step_total` | The trainers wait for sessions | Write `actor.num_gpus_per_node` one lower, and the engines take the GPU. Each training GPU then holds more of a sequence, so check its memory |
| `timing/vllm_idle_wait` is a large part of it | The engines wait for the trainer | Write `actor.num_gpus_per_node` one higher, halve `fsdp.cp_size` where the traces fit, or lower `data.train_max_len` |

In a recorded run of 21 steps (Qwen3.5-9B, the 4 and 4 split, `data.train_max_len = 131072`, twice the shipped
value), the trainers waited for half of a step on average, between 19% and 79% of it, and the engines for
under a second.

## Size the batch

| Key | Meaning | Shipped value |
|---|---|---|
| `rollout.n_samples_per_task` | Sessions per task: the group whose mean reward is the baseline. Needs 2 or more, and more gives a steadier baseline | 16 |
| `rollout.batch_size` | Task groups per training step | 32 |
| `rollout.vllm_generate_batch_size` | Task groups running at once | Derived: 8 on 8 GPUs |
| `rollout.gateway_count` x `rollout.gateway_concurrency` | Sessions the gateways run at once | Derived: 8 x 32 on 8 GPUs |

- Sessions at once = `vllm_generate_batch_size` x `n_samples_per_task`. Derived, that is 32 sessions an engine
  and no more task groups than `batch_size`: 128 sessions on 8 GPUs. Each is a sandbox on the host.
  `mbrew doctor` with the three files prints the count, and warns when that many sandboxes at their memory
  cap (`runtime.memory_mb`, in the harness file) exceed the host's memory. It counts no more task groups than
  the run has tasks, so a small task set prints fewer: 3 tasks give `48 at once (3 task groups of 16)`.
- Sessions per engine decide the throughput. The derived 32 is what an engine's KV cache held in the
  workstation runs. The Slurm recipe writes `rollout.vllm_generate_batch_size = 128` for 16 an engine, because
  at 32 its KV cache filled and half the sessions ran into their timeout. `session/timeout` on the Board's
  metrics tab is the share of sessions that timed out: when it climbs, write a lower
  `vllm_generate_batch_size`.
- A task group goes whole to the gateway that runs the fewest sessions, and a gateway runs
  `gateway_concurrency` sessions at once while the rest wait for a place, with their `session_timeout`
  already running. A session that waited long ends in `TIMEOUT` with little of that time spent on the task.
  The two gateway keys are derived to keep sessions from waiting: `gateway_concurrency` is twice
  `n_samples_per_task` and at least 32, and `gateway_count` is enough gateways for every session with half
  of each gateway's places free. If you write them, keep `gateway_concurrency` at or above
  `n_samples_per_task`, and count x concurrency at or above the sessions at once.
- A step trains `batch_size` x `n_samples_per_task` sessions, 512 as shipped. That number must be a multiple of
  the number of data-parallel groups.
- The steps in a run are the number of tasks divided by `batch_size`, rounded down, for each pass over the
  tasks (`train.num_episodes`, default 1). Dynamic filtering makes it fewer, since a replaced group uses up a
  task. With fewer tasks than `batch_size` there is no step, and `mbrew train` stops before a model loads
  (`N task(s) do not fill one training step`), so lower `batch_size` for a small dataset. Fewer groups a step
  make a noisier gradient.

## Set the lengths

| Key | Meaning | Shipped value |
|---|---|---|
| `context_window` under `[agent.settings]`, in the harness file | The agent compacts its history near this many tokens | 131072 |
| `rollout.max_new_tokens` | Longest single response | 32768 |
| `data.max_len` | The engine's context: prompt plus response | Derived: the two above added, 163840 |
| `data.train_max_len` | Training reads only the first this many tokens of a trace. Sessions are not cut | 65536 |

`data.max_len` is the largest `context_window` of the run's agents plus `rollout.max_new_tokens`. It cannot be
longer than the model's own context: for a model with a shorter one, lower the window or `max_new_tokens`
until the sum fits. The sum needs both numbers, so always write `context_window`. Without it the engine's
context falls back to 2048 tokens, and the launch stops:
`rollout.max_new_tokens (32768) leaves no room for a prompt in data.max_len (2048)`. A recipe that writes
`data.max_len` holds the window to `data.max_len - rollout.max_new_tokens`, and the config check refuses a
larger one.

Training memory grows with `data.train_max_len` and with the model. These peaks were measured on MineBrew's
own runs, on 179 GB GPUs with four training GPUs, `cp_size = 4` and `offload = "optimizer"`. The first number
is what the tensors took (`perf/gpu_mem_peak_gb`), the second what PyTorch reserved
(`perf/gpu_mem_reserved_gb`). Size the GPU for the second.

| Model | `data.train_max_len` | Peak per training GPU, tensors / reserved |
|---|---|---|
| Qwen3.5-9B | 65536 | 73 / 85 GB |
| Qwen3.5-9B | 131072 | 131 / 139 GB |
| Qwen3.8-27B | 65536 | 135 / 146 GB |
| Qwen4-35B-A3B | 65536 | 137 / 140 GB |

A training GPU holds `data.train_max_len` / `cp_size` tokens of a sequence. With a smaller `cp_size`, lower
`data.train_max_len` in the same proportion to stay near these peaks, and let check 3 confirm: no recorded
run trained on fewer than four GPUs.

When training runs out of GPU memory:

1. Keep `fsdp.offload = "optimizer"`, which the workstation recipes set (the AdamW step runs on CPU, in host
   memory), and three defaults: `fsdp.defer_grad_sync = false`, `train.micro_batch_size = 1` and
   `actor.gradient_checkpoint = "full"`. The Slurm recipe leaves `offload` at its default, `"none"`: set it
   to `"optimizer"` first.
2. If the recipe writes a `fsdp.cp_size` below the training GPUs, remove the line: one trace is then split
   over all of them.
3. Lower `data.train_max_len`.
4. Give training more GPUs: write a higher `actor.num_gpus_per_node`, and the derived `fsdp.cp_size` follows.

When an engine does not fit: raise `vllm.tensor_parallel_size`, or shorten its context with a lower
`context_window` or `rollout.max_new_tokens`. Lower `vllm.gpu_memory_utilization` (0.9 by default) only when
something else uses the same GPU.

## Pick the algorithm

The shipped recipes are all group REINFORCE with `actor.loss_mode = "unclipped_is"`, the default loss: each
token is weighted by its probability now over the probability it was sampled with, without clipping. They
come in two kinds, which differ in how they keep the model close to the one that ran the sessions:

| Recipe | Idea | Under `[actor]` |
|---|---|---|
| REINFORCE-K | A small penalty pulls every action token back toward the probability it was sampled with. No session is rejected | `rollout_kl_gate = inf`, `token_kl_penalty = 1e-3` |
| FlashREINFORCE | A session that drifted too far from the current model loses its reward term | `rollout_kl_gate = 0.01`, `token_kl_penalty = 0.0` |

- Start with REINFORCE-K, the one the project template uses. `docs/algorithms/` has the math of both.
- Both use the `dr_grpo` advantage (a session's reward minus the mean reward of its group), which
  `algo.advantage.estimator` is under this loss unless the recipe writes another. Both set
  `algo.dynamic_filtering_enable = true`, which drops a group whose sessions all scored the same and runs a
  new task in its place.
- `token_kl_penalty = 1e-3` was chosen for rewards between 0 and 1. For another range, scale it with the range
  and set `algo.dynamic_filtering_range` to the range's ends: a group whose mean reward is at or beyond either
  end is dropped. Raise the penalty if `rollout_gate_kl` on the Board keeps rising from step to step.
- This loss needs `train.steps_per_rollout = 1`, `train.micro_batch_size = 1`, `algo.kl.init_coef = 0`,
  `rollout.top_p = 1.0` and `algo.advantage.is_correction_level = "off"`. A recipe that leaves them out gets
  exactly these, with `train.partial_rollout_enable` on: sessions keep running while the weights are updated.
  The config check refuses anything else and says why.
- `mbrew help actor` and `mbrew help algo.advantage` describe the other losses and estimators (PPO-style
  clipping, GAE with a critic). Under another loss the derived values change with it: the `reinforce`
  estimator, and `algo.kl.init_coef = 0.01`, which builds a reference model.
- Learning rate: the workstation recipes use `actor.adam.lr = 2e-6` with a constant schedule at 32 groups a
  step. The Slurm recipe uses 4e-6 with a warmup and a cosine decay at 64 groups a step. Both clip gradients
  at `actor.max_norm = 1.0`. Change the rate by factors of 2, and watch the reward and `rollout_abs_logratio`
  (the gap between a token's log-probability at sampling and at training) on the Board for a few steps before
  a long run.

## Checkpoints and resuming

| Key | Meaning | Shipped value |
|---|---|---|
| `ckpt.save_steps` | A resumable checkpoint every this many steps. The default, -1, saves one only when the run ends | 10 |
| `ckpt.save_hf` | Also export a Hugging Face snapshot each time: the folder you serve or evaluate later | true, the default |
| `ckpt.dcp_max_num` | Resumable checkpoints kept | 2 |
| `ckpt.max_num` | Snapshots kept | 10 |

- A resumable checkpoint holds the weights in fp32 and Adam's two moments, about 11 GB per billion parameters,
  six times the snapshot. For Qwen3.5-9B that is 102 GB, against 18 GB for its snapshot. Compare `dcp_max_num`
  checkpoints plus `max_num` snapshots with `facts.free_gb["."]`: the shipped values keep about 380 GB for
  that model, and one more of each while a new one is written. Qwen4-35B-A3B is far larger: 534 GB for a
  resumable checkpoint and 104 GB for a snapshot, so its recipe keeps one and two.
- Both go to `state/` in the run folder. The final model is exported to `hf/` when the run ends.
- `--ckpt.load_enable` after the three files resumes from the latest checkpoint of the same run folder. Without
  it, `mbrew train` into a folder that holds a checkpoint starts at step 0 and prints a warning that says so.

## Check it

Cheapest first, with the project's own file names. Fix what each one reports before the next.

```bash
# 1. The values fit together. Prints the resolved config and starts nothing.
mbrew train --harness harness/harness.toml --data data/data.toml --recipe recipe/recipe.toml --dry-run

# 2. GPUs asked for against GPUs present, the model path, the parser names, the tasks against one training
#    step, sandboxes against host memory.
mbrew doctor --harness harness/harness.toml --data data/data.toml --recipe recipe/recipe.toml

# 3. One small training step, in a run folder of its own: the engines load, and a step fits in GPU memory.
mbrew train --harness harness/harness.toml --data data/data.toml --recipe recipe/recipe.toml \
  --data.max_samples 8 --rollout.batch_size 4 --rollout.n_samples_per_task 4 --train.max_steps 1 \
  --algo.dynamic_filtering_enable false --out outputs/trial
```

- Tell the user before check 3. It builds the images of 8 tasks (few, so that the first build is short),
  loads the model on the GPUs and trains one step of 4 task groups with 4 sessions each. In MineBrew's own
  trials, which had the filter on, that step took 15 to 25 minutes with Qwen3.5-9B (4 or 5 groups ran to keep
  4) and 55 with Qwen3.8-27B (11 ran to keep 4).
- `--algo.dynamic_filtering_enable false` makes the step happen whatever the rewards are. With the filter on,
  a model that passes or fails every task leaves no group to train on, and the trial ends without a step.
- `--out outputs/trial` keeps the trial out of the real run's folder. Without it the trial's checkpoint lands
  there, and a real run with `ckpt.load_enable` goes on from it.
- The trial has passed when its output has a `Global step 1` line and the run ends by itself. It writes a
  checkpoint, a snapshot and the final export, about 140 GB for Qwen3.5-9B. Delete `outputs/trial` once you
  have read its metrics. On a workstation it belongs to root, so remove it through the container:
  `docker exec -i -w "$PWD" minebrew rm -rf outputs/trial`.
- On Slurm, `mbrew` runs inside the image on a node. `docs/slurm.md` has the `srun` line for the doctor, which
  checks the config as check 1 does, and the `minebrew-run` skill has the small first job that takes the place
  of check 3.

| It says | Meaning | Fix |
|---|---|---|
| `N samples a step do not divide over G data-parallel groups` | `batch_size` x `n_samples_per_task` is not a multiple of G | Change `rollout.batch_size` so that the product is a multiple of G. On one machine, a recipe that writes no `fsdp.cp_size` has one group |
| `fsdp.cp_size * fsdp.tp_size (...) must divide the training GPUs` | The recipe writes a `cp_size` that does not divide `actor.num_nodes` x `actor.num_gpus_per_node`. The shipped workstation recipes write 4, for a machine of 8 GPUs | Remove `fsdp.cp_size` from the recipe, or set it to a number that divides the training GPUs of a node |
| `The agent's context_window (...) must fit in data.max_len - rollout.max_new_tokens` | The recipe writes a `data.max_len` too short for the window | Remove `data.max_len` from the recipe if the model's context allows the sum, else lower `context_window` in the harness file |
| `rollout.max_new_tokens (...) leaves no room for a prompt in data.max_len (2048)` | The harness file sets no `context_window`, so the engine's context could not be derived | Write `context_window` under `[agent.settings]` in the harness file |
| `No GPU is left to serve the model` | The machine has one GPU, or a reference model or a critic takes the GPUs the split left for serving | With one GPU, run `mbrew rollout`. Otherwise write `actor.num_gpus_per_node` and `vllm.num_engines` |
| `N task(s) do not fill one training step` at launch, or `A training step takes M tasks` on the doctor's `tasks` line | The data file gives fewer tasks than one step takes | Lower `rollout.batch_size`, or add tasks |
| `run gpus` fails in the doctor | The recipe writes `vllm.num_engines` or `actor.num_gpus_per_node`, and they add up to more GPUs than the machine has | Remove them, and the split follows from the machine. Or lower them, and a written `fsdp.cp_size` with them |
| `sandboxes` warns in the doctor | The memory caps of all sandboxes add up to more than the host has | Nothing if the tasks use less than their cap. Else write a `rollout.vllm_generate_batch_size` below the derived one |
| Out of memory in the trainer, in check 3 | A sequence does not fit on the training GPUs | The list under "Set the lengths" |
| `Skipping final incomplete batch` and no `Global step 1`, in check 3 | Fewer than 4 of the 8 task groups had all 4 sessions usable, so no step was trained | Read `status` and `error` in the session files, `outputs/trial/rollouts/task_*/ses_*.json`. The `minebrew-run` skill covers sessions that fail |

After check 3, read `perf/gpu_mem_peak_gb` and `perf/gpu_mem_reserved_gb` on the Board's metrics tab
(`mbrew board outputs/` serves a run that has ended). They are the real peaks only when `response_clip_ratio`
is above 0, which means a trace reached `data.train_max_len`. The trial runs no more task groups at once
than its step trains, 16 sessions in all, so it does not show the throughput or the host memory of the full
run: watch `session/timeout` and the two `timing/` metrics above in the first steps of the real one.
