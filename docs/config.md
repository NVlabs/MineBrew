# Config reference

See [How MineBrew works](concepts.md) for the three TOML files and their merge order.

- Run `mbrew help` to list tables, `mbrew help rollout` for one table, or `mbrew help rollout.batch_size` for one key.
- Preview resolved values with `mbrew train ... --dry-run`. It masks common credential fields by name.
  Keep secrets out of TOML and task files. Use `rollout.forward_env` to pass environment variables by name.
- Override a key on the command line with e.g. `--actor.adam.lr 1e-6`. Edit repeated tables such as `[[agent]]` in the file.
- In the default column, a blank means MineBrew derives the value at launch. Set every `required` key.
  An `unset` key has no value unless you supply one.

Regenerate [Tables](#tables) from the schema docstrings with `mbrew help --markdown`.

## What a recipe sets

The shipped recipes set these keys explicitly.

| Key | Why it is yours to set |
|---|---|
| `actor.model_name_or_path` | The model |
| `vllm.tool_call_parser`, `vllm.reasoning_parser` | How vLLM reads this model's tool calls and thinking. Nothing can derive them |
| `actor.adam.lr`, `actor.rollout_kl_gate`, `actor.token_kl_penalty` | The algorithm's own numbers |
| `rollout.n_samples_per_task`, `rollout.batch_size` | Sessions per task, and task groups per training step |
| `rollout.max_new_tokens` | The longest single response |
| `data.train_max_len` | Tokens of a trace that are trained on. What fits depends on the GPU's memory |
| `fsdp.cp_size`, `fsdp.offload` | How the training GPUs are used: see `cp_size` below |
| `algo.dynamic_filtering_enable` | Whether a task group whose sessions all score the same is replaced |
| `ckpt.save_steps`, `ckpt.max_num`, `ckpt.dcp_max_num` | How often to save, and how much disk the saves may take |

## Defaults that are derived

A key in this table may be left out. A value you write wins.

| Key | When unset |
|---|---|
| `actor.num_nodes`, `actor.num_gpus_per_node`, `vllm.num_engines` | Half of the GPUs train and the other half serve the model, one engine a GPU. In a Slurm job of several nodes, half of the nodes each. `mbrew rollout` gives every GPU to the engines |
| `fsdp.cp_size` | The training GPUs of one node: one long trace at a time. The recipes write it all the same, because halving it trains two traces at once, which is much faster where a trace still fits |
| `data.max_len` | The largest agent `context_window` plus `rollout.max_new_tokens` |
| `rollout.vllm_generate_batch_size` | 32 sessions an engine, and no more task groups than `rollout.batch_size`. Lower it when the engines' KV cache fills |
| `rollout.gateway_concurrency`, `rollout.gateway_count` | Twice `n_samples_per_task` and at least 32 sessions a gateway, and enough gateways to run every session with half of each one's places free |
| `algo.advantage.estimator`, `algo.kl.init_coef`, `train.steps_per_rollout` | Under the default loss, `unclipped_is`, the one value each that it takes: `dr_grpo` (`batch_mean` with one session a task), 0 and 1 |
| `train.partial_rollout_enable` | On where the loss corrects for it |
| `runtime.image_builder` | `docker`, or `buildah` under the apptainer backend where no Docker daemon answers |
| `runtime.build_workers` | One task image built at once for every four CPU cores of the machine, 32 at most |
| `ckpt.dcp_max_num`, `rollout.gateway_init_workers`, `rollout.gateway_postrun_workers`, `board.root`, `rollout.session_dir` | Taken from the key beside them: see their rows |

## Tables handed on as written

- `[vllm.args]` holds arguments of the vLLM engine under vLLM's own names, such as `max_num_batched_tokens`,
  `kv_cache_dtype` or `moe_backend`. MineBrew checks that vLLM has each name before an engine starts.
- `[fsdp.backend]` holds kernel choices of AutoModel's `BackendConfig`, such as `dispatcher` or `linear`.
- `[actor.freeze]` holds AutoModel's freeze config, such as `freeze_parameters`, a list of exact parameter
  names. A frozen weight is not sent to the engines.
- `[evaluator.config]`, `[builder.config]`, `[agent.settings]` and `[runtime.options]` belong to the reward, the
  trace builder, the harness and the sandbox backend you chose.

## What the command sets

`--out` decides where a run saves its sessions, checkpoints, export and Board files. Those four paths are no
keys of a file. `mbrew rollout` sets `rollout.only`, which `mbrew doctor` also takes typed after the files.

## Tables

### Top level

A run: three TOML files merged in order (harness, data, recipe), then command-line overrides.

| Key | Type | Default | What it does |
|---|---|---|---|
| `env` | table | `{}` | Environment variables for the launcher and every worker. A value already set in the shell wins. |

### `[actor]`

The policy being trained, its loss and its optimizer.

| Key | Type | Default | What it does |
|---|---|---|---|
| `optim` | "adam" \| "muon" | `"adam"` | `adam` trains every weight with AdamW. `muon` trains the weight matrices of linear layers and the MoE expert weights with Muon, and biases, norms, embeddings and the output head with AdamW. It does not run with `fsdp.offload = "optimizer"`. |
| `lr_scheduler` | string | `"constant"` | Learning-rate schedule, by its name in Hugging Face Transformers: `constant`, `constant_with_warmup`, `linear`, `cosine`, `cosine_with_min_lr` and others. |
| `lr_warmup_ratio` | float | `0.03` | Share of the run's steps over which the learning rate climbs from 0 to its peak. `constant` has no warmup and ignores it. |
| `min_lr_ratio` | float | `0.1` | Where the learning rate ends, as a fraction of its peak. Read only by the schedules with `min_lr` in their name. |
| `max_norm` | float | `1.0` | Gradient clipping norm. |
| `model_name_or_path` | string | `required` | Hugging Face id or a local directory. |
| `gradient_checkpoint` | string | `"full"` | Activation checkpointing: `full` (whole blocks), `selective` (per operation) or `none`. |
| `aux_loss_coef` | float | `0.0` | Weight of the MoE load-balancing loss. |
| `freezing_steps` | int | `0` | With a critic: steps the policy stays frozen while the value model fits the first rollouts. |
| `freeze_visual_encoder` | bool | `true` | Train the language model only: a vision tower keeps the weights it was loaded with. Saves memory and shortens every weight sync. It changes nothing for a model without one. |
| `freeze_moe_router` | bool | `false` | Do not train the MoE router, the layer that picks each token's experts. The critic's router is then frozen too. |
| `language_model_only` | bool | `false` | Build the model without its vision tower, in training and in the engines. A model whose config cannot leave the tower out (Muse Glimmer) keeps it in training, frozen. Agents are told that the model reads no images, unless their harness file sets `vision`, and the gateways put a note in place of an image an agent sends all the same. For a model that cannot train on images under context parallel, such as Qwen4-35B-A3B, or whose images the engines cannot read. |
| `routing_replay` | bool | `false` | For a mixture-of-experts model: train each token through the experts the engine chose for it in the rollout, and do not choose them again. The engines return the choice with every turn. A router that chooses again in training picks other experts for part of the tokens, and their log-probs then differ from the rollout's. |
| `freeze` | table | `{}` | AutoModel's freeze config, handed on as written. `freeze_parameters` takes exact parameter names and `freeze_modules` a list of `{glob = "..."}`. A frozen weight is not trained and not sent to the engines, which keep the value they loaded. |
| `loss_mode` | "ppo" \| "cispo" \| "gspo" \| "unclipped_is" | `"unclipped_is"` | The policy-gradient surrogate.<br>- `ppo`: clipped surrogate, optionally with `dual_clip`.<br>- `cispo`: clips only the upper side of the ratio and stops the gradient through it (https://arxiv.org/abs/2506.13585); the high value of `eps_clip_low_high` is the ratio's ceiling.<br>- `gspo`: clips one ratio per sequence, its geometric mean (https://arxiv.org/abs/2507.18071).<br>- `unclipped_is`: untruncated token importance sampling against the rollout log-probs. FlashREINFORCE gates it with `rollout_kl_gate`; REINFORCE-K penalizes it with `token_kl_penalty`. |
| `eps_clip_low_high` | [float, float] | `[0.2, 0.2]` | Policy clip range below and above 1. |
| `dual_clip` | float | `unset` | `ppo`: a second, wider clip for negative advantages. Must be above 1. |
| `rollout_kl_gate` | float | `0.01` | `unclipped_is`: a rollout whose mean KL to the learner on its sampled actions exceeds this loses its reward term. `inf` rejects nothing. |
| `token_kl_penalty` | float | `0.0` | `unclipped_is`: weight of a penalty on every action token that pulls the learner back to the probability the rollout engine sampled it with. |
| `entropy_coef` | float | `unset` | Any nonzero value computes and logs the entropy; a positive one rewards it. |
| `num_nodes` | int | `unset` | Nodes that train. Unset: 1 on one machine, half of a Slurm job's nodes. |
| `num_gpus_per_node` | int | `unset` | GPUs that train on each node. Unset: half of one machine's GPUs, the other half serve the model; every GPU of a node where a job has several. |

### `[actor.adam]`

AdamW. With `optim = "muon"` it trains the parameters Muon leaves alone: vectors, embeddings, the head.

| Key | Type | Default | What it does |
|---|---|---|---|
| `lr` | float | `1e-06` | Peak learning rate. With Muon it is the rate of the vectors and embeddings; the output head follows `muon.lr`. |
| `betas` | [float, float] | `[0.9, 0.95]` | Decay rates of the running averages of the gradient and of its square. |
| `eps` | float | `1e-08` | Added to the denominator of the update, so that it never divides by zero. |
| `weight_decay` | float | `0.0` | Decoupled weight decay on every trained weight. With Muon, embeddings and the output head get none, and the Muon weights take it unless `muon.weight_decay` is set. |

### `[actor.muon]`

Muon. With `optim = "muon"` it trains the weight matrices of linear layers and the MoE expert weights.

| Key | Type | Default | What it does |
|---|---|---|---|
| `lr` | float | `0.02` | Learning rate of the weights Muon trains, which Muon scales by each matrix's shape. The output head, an AdamW group, takes this value divided by the square root of its input width. |
| `momentum` | float | `0.95` | Share of the momentum buffer kept at each step: the buffer becomes `momentum * buffer + gradient`. |
| `weight_decay` | float | `unset` | Unset takes `adam.weight_decay`. |
| `nesterov` | bool | `true` | Orthogonalize `momentum * buffer + gradient`, the Nesterov look-ahead, in place of the buffer itself. |
| `experts_adamw` | bool | `false` | Train MoE expert weights with AdamW and leave the rest to Muon. |

### `[vllm]`

The rollout engines. Unset keys keep vLLM's own choice.

| Key | Type | Default | What it does |
|---|---|---|---|
| `num_engines` | int | `unset` | Engines started, each on its own GPUs. Unset: as many as fit on the GPUs that do not train. |
| `tensor_parallel_size` | int | `1` | GPUs one engine replica splits the model over. |
| `pipeline_parallel_size` | int | `1` | Stages the layers are split into, each on its own `tensor_parallel_size` GPUs. For a model too large for one node: tensor parallel inside a node, pipeline across nodes. Needs the `ray` backend, and cannot be combined with `data_parallel_size` above 1. |
| `data_parallel_size` | int | `1` | Replicas inside one engine. An engine takes `tensor * pipeline * data` GPUs. |
| `tool_call_parser` | string | `required` | vLLM's parser for the model's tool calls, such as `qwen3_xml`. |
| `reasoning_parser` | string | `unset` | vLLM's parser that separates the model's thinking from its answer, such as `qwen3`. Unset leaves the thinking in the answer text. |
| `gpu_memory_utilization` | float | `0.9` | Share of each GPU's memory an engine takes. What the weights leave of it is the KV cache. Lower it when something else uses the same GPU. |
| `dtype` | string | `"bfloat16"` | Precision the engines hold the weights and compute in: `bfloat16`, `float16`, `float32`, or `auto` for vLLM's pick from the checkpoint. The trainer's is `fsdp.param_dtype`. |
| `enable_prefix_caching` | bool | `true` | Reuse the KV cache of a shared prompt prefix, which an agent session resends at every call. The cache is cleared after every weight update. |
| `mtp_num_speculative_tokens` | int | `0` | Speculative decoding with the model's own multi-token head. Not with prefix caching. |
| `distributed_executor_backend` | "ray" \| "mp" \| "uni" | `unset` | How an engine runs its workers. Unset picks `uni` for a one-GPU engine, `mp` with `data_parallel_size` above 1, and `ray` otherwise. Only `ray` lets one engine span nodes. |
| `args` | table | `{}` | Arguments handed to each vLLM engine as written, under the names vLLM gives them (`AsyncEngineArgs`). A name vLLM does not know stops the launch before an engine starts, and what MineBrew sets itself (the model, the GPU counts, the keys above this one) cannot be set here. The ones runs have needed:<br>- `max_num_batched_tokens`: tokens the scheduler takes in one step. A longer prompt is read in chunks, and a model with recurrent state (Mamba, GDN) then carries that state from one chunk to the next.<br>- `gdn_prefill_backend`: the kernel the linear-attention (GDN) layers of Qwen3.5 and Qwen3.8 read a prompt with: `flashinfer`, `triton` or `cutedsl`.<br>- `mamba_ssm_cache_dtype`: `float32` keeps the rollout log-probs of Mamba hybrids close to the training recompute.<br>- `kv_cache_dtype`: such as `fp8`, which halves the KV cache at some loss of precision.<br>- `block_size`: tokens in one block of the KV cache. MiniMax-M3 needs 128.<br>- `attention_backend`: `TRITON_ATTN` is the one for a driver too old for the FlashAttention kernels.<br>- `moe_backend`: vLLM's kernel for MoE experts, such as `triton`.<br>- `enable_expert_parallel`: MoE models, each GPU of an engine holds whole experts.<br>- `disable_custom_all_reduce`: for a host where an engine with `tensor_parallel_size` above 1 crashes at start.<br>- `enforce_eager`: neither torch.compile nor CUDA graphs, to rule both out when an engine misbehaves. |

### `[ref]`

The frozen reference policy of a KL-to-reference term. Built only when `algo.kl.init_coef` is positive.

| Key | Type | Default | What it does |
|---|---|---|---|
| `model_name_or_path` | string | `unset` | Unset takes the actor's checkpoint. |
| `num_nodes` | int | `1` | Nodes that hold the reference model. |
| `num_gpus_per_node` | int | `8` | GPUs it takes on each of those nodes. With `train.colocate_fsdp_models` both counts must equal the actor's. |

### `[critic]`

The value model. Built only when `algo.advantage.estimator` is `gae`.

| Key | Type | Default | What it does |
|---|---|---|---|
| `optim` | "adam" \| "muon" | `"adam"` | `adam` trains every weight with AdamW. `muon` trains the weight matrices of linear layers and the MoE expert weights with Muon, and biases, norms, embeddings and the output head with AdamW. It does not run with `fsdp.offload = "optimizer"`. |
| `lr_scheduler` | string | `"constant"` | Learning-rate schedule, by its name in Hugging Face Transformers: `constant`, `constant_with_warmup`, `linear`, `cosine`, `cosine_with_min_lr` and others. |
| `lr_warmup_ratio` | float | `0.03` | Share of the run's steps over which the learning rate climbs from 0 to its peak. `constant` has no warmup and ignores it. |
| `min_lr_ratio` | float | `0.1` | Where the learning rate ends, as a fraction of its peak. Read only by the schedules with `min_lr` in their name. |
| `max_norm` | float | `1.0` | Gradient clipping norm. |
| `model_name_or_path` | string | `unset` | Unset takes the actor's checkpoint. |
| `value_clip` | float | `0.2` | PPO value clipping. The loss also scores the new value held within this distance of the value the critic gave when the rollout was collected, and takes the larger of the two errors. |
| `freeze_moe_router` | bool | `false` | Do not train the critic's MoE router. `actor.freeze_moe_router` freezes it as well. |
| `max_epochs` | int | `unset` | Passes over each batch. Unset takes `train.max_epochs`. |

### `[critic.adam]`

AdamW of the value model, with the keys of `[actor.adam]`.

| Key | Type | Default | What it does |
|---|---|---|---|
| `lr` | float | `5e-06` | Peak learning rate of the critic, with the same meaning as `actor.adam.lr`. The default is higher: a value model usually takes a higher rate than the policy. |
| `betas` | [float, float] | `[0.9, 0.95]` | Decay rates of the running averages of the gradient and of its square. |
| `eps` | float | `1e-08` | Added to the denominator of the update, so that it never divides by zero. |
| `weight_decay` | float | `0.0` | Decoupled weight decay on every trained weight. With Muon, embeddings and the output head get none, and the Muon weights take it unless `muon.weight_decay` is set. |

### `[critic.muon]`

Muon. With `optim = "muon"` it trains the weight matrices of linear layers and the MoE expert weights.

| Key | Type | Default | What it does |
|---|---|---|---|
| `lr` | float | `0.02` | Learning rate of the weights Muon trains, which Muon scales by each matrix's shape. The output head, an AdamW group, takes this value divided by the square root of its input width. |
| `momentum` | float | `0.95` | Share of the momentum buffer kept at each step: the buffer becomes `momentum * buffer + gradient`. |
| `weight_decay` | float | `unset` | Unset takes `adam.weight_decay`. |
| `nesterov` | bool | `true` | Orthogonalize `momentum * buffer + gradient`, the Nesterov look-ahead, in place of the buffer itself. |
| `experts_adamw` | bool | `false` | Train MoE expert weights with AdamW and leave the rest to Muon. |

### `[fsdp]`

How the trained model is loaded and spread over its GPUs.

| Key | Type | Default | What it does |
|---|---|---|---|
| `tp_size` | int | `1` | Tensor parallel size. |
| `cp_size` | int | `unset` | Context parallel size: one long sequence split over this many GPUs. Unset: the training GPUs of one node, which fits the longest traces. Each halving doubles the samples trained at once (data parallel), which is much faster where the traces still fit. |
| `ep_size` | int | `1` | Expert parallel size: how many training GPUs share the experts of a MoE model. A MoE model needs more than 1, and the count must divide the training GPUs. |
| `sequence_parallel` | bool | `false` | With `tp_size` above 1, also split the activations between tensor-parallel layers along the sequence. Not every model supports it, and a critic does not. |
| `offload` | "none" \| "optimizer" \| "full" | `"none"` | What moves to CPU memory. `optimizer` runs the AdamW step on CPU, the same numbers with a lower peak on the GPU. `full` also streams the parameters, which is slower. |
| `param_dtype` | "bf16" \| "fp16" | `"bf16"` | Precision the trained model computes its forward and backward passes in. The weights the optimizer updates stay in fp32. |
| `attn_implementation` | string | `"flash_attention_2"` | `sdpa`, `eager`, `flex`, `fa4`, `te`, `flash_attention_2` or `tilelang`. The sparse attention of Qwen4 runs on `fa4` or `flex`. |
| `packing_samples` | bool | `false` | Pack samples into one sequence without padding. A model with a native AutoModel implementation needs `te` or `tilelang` for it. One that loads through Hugging Face Transformers needs `flash_attention_2`. |
| `defer_grad_sync` | bool | `false` | Reduce gradients across GPUs once per step, not once per microbatch. Faster, with a higher memory peak. |
| `moe_reshard_after_forward` | bool | `false` | Free the gathered expert weights after each forward pass. |
| `backend` | table | `{}` | Kernel choices handed to AutoModel's `BackendConfig` as written, for a model AutoModel implements itself. MineBrew sets `dispatcher = "hybridep"` (how tokens reach MoE experts on other GPUs; `torch` is the other), `rms_norm = "torch_fp32"` and `gate_precision = "float32"` (the MoE router), and lets `linear` and `experts` follow `attn_implementation`. A key here wins over those. |

### `[algo]`

The learning algorithm: how advantages are estimated, the KL term, and which task groups a step keeps.

| Key | Type | Default | What it does |
|---|---|---|---|
| `dynamic_filtering_enable` | bool | `false` | Drop a task group whose rollouts all scored the same or whose mean reward is outside `dynamic_filtering_range`, and replace it with a new task. |
| `dynamic_filtering_range` | [float, float] | `[0.0, 1.0]` | `[low, high]`: with `dynamic_filtering_enable`, a task group is kept only when its mean reward lies strictly between the two. |

### `[algo.advantage]`

How rewards become advantages.

| Key | Type | Default | What it does |
|---|---|---|---|
| `estimator` | "reinforce" \| "rloo" \| "reinforce_baseline" \| "grpo" \| "dr_grpo" \| "gae" \| "batch_mean" | `unset` | `rloo`, `reinforce_baseline`, `grpo` and `dr_grpo` compare the rollouts of one task. `batch_mean` centers one rollout per task over the batch. `gae` trains a critic. Unset: under the `unclipped_is` loss `dr_grpo`, or `batch_mean` with one rollout per task; `reinforce` under the other losses. |
| `gamma` | float | `1.0` | Discount. |
| `lam` | float | `1.0` | GAE lambda. |
| `no_whiten` | bool | `false` | Skip mean and std normalization over the batch (`reinforce`, `reinforce_baseline`, `gae`). |
| `is_correction_level` | "off" \| "token" \| "seq" \| "geo" | `"off"` | Correct for the gap between the log-probs the rollout engine sampled with and the ones training recomputes: per token, per sequence (product) or per sequence (geometric mean). |
| `is_correction_mode` | "mask" \| "clip" \| "trunc" | `"mask"` | Out-of-range ratios are dropped (`mask`), clamped (`clip`) or clamped from above (`trunc`). |
| `is_correction_threshold` | [float, float] | `[0.5, 5.0]` | With `is_correction_level` on: the range `[low, high]` a correction ratio must stay in. `trunc` reads only the high value. |

### `[algo.kl]`

The KL term to the reference policy.

| Key | Type | Default | What it does |
|---|---|---|---|
| `init_coef` | float | `unset` | 0 builds no reference model. Unset: 0 under the `unclipped_is` loss, which carries its own correction, and 0.01 under the others. |
| `use_loss` | bool | `false` | Add the KL to the loss as a term of its own. Without it the KL is a penalty on each token's reward, and only the `reinforce` and `gae` estimators apply that penalty. |
| `estimator` | "k1" \| "k2" \| "k3" | `"k1"` | How each token's KL is estimated from `r`, the log ratio of learner to reference: `k1` is `r`, `k2` is `r^2 / 2`, `k3` is `exp(-r) - 1 + r`. `k1` suits the reward, `k2` and `k3` the loss. |
| `target` | float | `unset` | Set to adapt the coefficient so the measured KL moves toward this value. |
| `horizon` | int | `10000` | Rollout samples over which the adaptive coefficient moves. |

### `[reward]`

What is done to the rewards the evaluators return.

| Key | Type | Default | What it does |
|---|---|---|---|
| `clip_range` | [float, float] | `[-10.0, 10.0]` | Each reward is clamped to `[low, high]` before advantages are computed. |

### `[data]`

Token budgets and the task file.

| Key | Type | Default | What it does |
|---|---|---|---|
| `task_dataset` | string | `unset` | A JSONL file of tasks to run, for files without a `[dataset]` table. With one, leave it unset: `mbrew` writes the tasks it reads to `tasks.jsonl` in the run folder. |
| `max_samples` | int | `100000000` | Use the first this many tasks. |
| `max_len` | int | `unset` | Context window of the rollout engine: prompt plus response. Unset: the largest `context_window` of the agents plus `rollout.max_new_tokens`, or 2048 where one of the two is not set. |
| `train_max_len` | int | `unset` | Cut each trace to this many tokens for training only. Bounds memory on few GPUs. |
| `max_images_per_prompt` | int | `0` | Most images one prompt may hold, for a model that reads them. Above 0 the engines also drop vLLM's cache of image features, which a weight update makes stale. 0 sets no limit: the engines keep vLLM's own. |
| `disable_fast_tokenizer` | bool | `false` | The trainer loads the slow (Python) tokenizer in place of the fast one. It reads only special token ids from it and saves it with each Hugging Face export. Has no effect on a model that reads images. |

### `[rollout]`

How tasks are run.

| Key | Type | Default | What it does |
|---|---|---|---|
| `n_samples_per_task` | int | `1` | Sessions run for each task: the group. |
| `batch_size` | int | `1024` | Task groups per training step. |
| `vllm_generate_batch_size` | int | `unset` | Task groups running at once. Unset: 32 sessions an engine, and no more than `batch_size` groups. Lower it when the engines' KV cache fills. |
| `max_new_tokens` | int | `unset` | Longest single response. |
| `temperature` | float | `1.0` | Sampling temperature of every model call. It replaces whatever the agent asks for, and training recomputes the log-probs at the same value. |
| `top_p` | float | `1.0` | Nucleus sampling cutoff, also set for every model call. Must stay 1.0 with `algo.advantage.is_correction_level` on or `actor.loss_mode = "unclipped_is"`: both need log-probs over the whole vocabulary. |
| `session_timeout` | float | `600.0` | Seconds a session may take. |
| `drop_timeouts` | bool | `false` | A session that timed out is not graded, and its whole task group leaves the training step. Without it the session's final state is graded like any other. |
| `postrun_grace` | float | `900.0` | Seconds that building and grading a trajectory always get. They get what is left of `session_timeout` when that is more. |
| `gateway_count` | int | `unset` | Gateways started, spread over the nodes. Unset: enough to run every session at once with half of each gateway's places free. |
| `gateway_concurrency` | int | `unset` | Sessions each gateway runs at once. Further sessions wait for a place with their `session_timeout` already running. A task group goes to one gateway whole, so keep it at or above `n_samples_per_task`. Unset: twice `n_samples_per_task`, and at least 32. |
| `gateway_init_workers` | int | `unset` | Sessions each gateway starts at once. Unset takes `gateway_concurrency`. |
| `gateway_postrun_workers` | int | `unset` | Sessions each gateway grades at once. Unset takes `gateway_concurrency`. |
| `gateway_advertise_host` | string | `unset` | Host the agents reach the gateways at. Unset takes each gateway's node address. |
| `gateway_port` | int | `0` | Port of the first gateway; the next ones count up. 0 takes free ports. |
| `forward_env` | [string, ...] | `[]` | Shell variables handed to every worker by name, for what a harness or evaluator of yours reads there, such as an API key. Keeps the value out of the config files. |
| `session_dir` | string | `unset` | Working files of running sessions, on each node. Set a node-local path when the run folder is on Lustre or NFS. Unset takes `rollouts/sessions/` in the run folder. |
| `only` | bool | `false` | Run the tasks and train nothing. `mbrew rollout` sets it. |

### `[train]`

The training loop.

| Key | Type | Default | What it does |
|---|---|---|---|
| `steps_per_rollout` | int | `unset` | Split each rollout batch evenly into this many optimizer steps. Unset under the `unclipped_is` loss: 1, the one value it takes. |
| `batch_size` | int | `unset` | Samples per optimizer step. Derived when `steps_per_rollout` is set; otherwise 128. |
| `micro_batch_size` | int | `1` | Samples per GPU per forward pass. |
| `max_tokens_per_gpu` | int | `16192` | Token budget of one microbatch with `dynamic_batch_enable`. |
| `dynamic_batch_enable` | bool | `false` | Group samples into microbatches by `max_tokens_per_gpu`. |
| `max_epochs` | int | `1` | Passes over each batch. |
| `num_episodes` | int | `1` | Passes over the dataset. |
| `max_steps` | int | `unset` | Stop after this many steps. |
| `stop_at` | float | `unset` | Unix time the job ends. The run saves a checkpoint and stops before it. |
| `seed` | int | `42` | Random seed of the training workers (Python, NumPy, PyTorch). Rollout engine number `i` takes `seed + i`. The order tasks are drawn in is not seeded. |
| `full_determinism_enable` | bool | `false` | Training uses PyTorch's deterministic algorithms, which is slower. The rollout engines sample as they do without it. |
| `async_queue_size` | int | `1` | Rollout batches generated ahead of training. |
| `partial_rollout_enable` | bool | `unset` | Let sessions keep generating while weights are updated. Unset: on where the loss corrects for it (the `unclipped_is` loss, or `algo.advantage.is_correction_level`), off elsewhere. |
| `colocate_fsdp_models` | bool | `false` | Actor, reference and critic share the actor's GPUs. |

### `[ckpt]`

What a run saves and how it resumes.

| Key | Type | Default | What it does |
|---|---|---|---|
| `save_steps` | int | `-1` | Save a resumable checkpoint every this many steps. -1 saves none while the run trains. In both cases one is saved when training ends. |
| `save_hf` | bool | `true` | Also export a Hugging Face snapshot with each resumable checkpoint. |
| `save_hf_steps` | int | `unset` | Export the snapshot only every this many steps, a multiple of `save_steps`. |
| `disable_final_save` | bool | `false` | Skip the Hugging Face export to `hf/` in the run folder when training ends. |
| `max_num` | int | `3` | Snapshots kept; older ones are removed. 0 keeps all. |
| `dcp_max_num` | int | `unset` | Resumable checkpoints kept. They hold optimizer state and are large. Unset takes `max_num`. |
| `max_mem` | float | `inf` | Disk budget for kept checkpoints, in GB. |
| `load_enable` | bool | `false` | Resume from the latest checkpoint in `path`. |
| `load_model_only` | bool | `false` | Resume the weights but start the optimizer fresh, for a change of optimizer. |
| `open_tasks` | "skip" \| "rerun" \| "reuse" | `"rerun"` | What a resumed run does with the tasks its checkpoint left open: sent out, but not trained on.<br>- `skip`: they are not run again.<br>- `rerun`: they run again from the start.<br>- `reuse`: they run again, and each keeps the sessions its group had saved, so only the missing ones run. With `actor.routing_replay` the routed experts of each session are saved beside it, a byte for each token, layer and expert, and deleted at the first checkpoint that no longer needs them. |

### `[board]`

The dashboard a run starts.

| Key | Type | Default | What it does |
|---|---|---|---|
| `root` | string | `unset` | Folder whose runs are listed next to this one. Unset takes the parent of `dir`. |
| `port` | int | `6006` | A taken port falls back to a free one. |

### `[debug]`

Switches for looking inside a run. None of them changes training.

| Key | Type | Default | What it does |
|---|---|---|---|
| `keep_sessions` | bool | `false` | Leave each session's working folder where it ran, under `rollout.session_dir`: the agent's own logs and what the evaluator wrote. Without it the folder is removed when the session ends. For a small run; they add up. |
| `rollout_dump_dir` | string | `unset` | Save each rollout batch here. |
| `rollout_replay_dir` | string | `unset` | Train on batches saved by `rollout_dump_dir` and generate nothing. |
| `check_weight_update_equal` | bool | `false` | After each weight update, name the parameters the rollout engines did not receive. |
| `dump_rollout_logprobs` | string | `unset` | A file that gets, once, each token of the first trained sequence with its rollout log-prob and the one the trainer recomputes: the two disagree when rollout and training tokenize or template differently. |
| `routing_agreement` | bool | `false` | With `actor.routing_replay`: one more forward of each batch in which the model chooses its own experts. Logs how often they are the rollout's, and the log-prob gap to the rollout without the replay. |
| `grad_stats` | bool | `false` | Print the parameters with the largest gradients once before each optimizer step, ahead of clipping. |
| `grad_stats_topk` | int | `8` | How many parameters `grad_stats` lists. |
| `grad_stats_filter` | [string, ...] | `[]` | Only parameters whose name contains one of these. An empty list reports every parameter. |

### `[dataset]`

Where the tasks come from. Keys other than these two belong to the reader.

| Key | Type | Default | What it does |
|---|---|---|---|
| `format` | string | `required` | `harbor` (a folder of Harbor task folders), `jsonl` (one task per line), or your own reader as `package.module:function` or `path/file.py:function`. |
| `path` | string | `unset` | The folder of Harbor task folders, or the JSONL file. A relative one starts at the folder `mbrew` runs in. A reader of your own may read it too. |

### `[agent]`

The `[agent]` table: which harness runs a task, and how it is set up.

Several `[[agent]]` tables make a pool: every task image holds them all, and each task group runs one, drawn at random.

| Key | Type | Default | What it does |
|---|---|---|---|
| `harness` | string | `required` | A preset name, or your own harness as `package.module:Class` or `path/file.py:Class`. |
| `model_name` | string | `unset` | The model name the agent asks for. Presets that pick their tools by name need a real one. Unset, the agent asks for its preset's default or its own. `pi` has neither and needs one, as `provider/model`. |
| `settings` | table | `{}` | Read by the harness. `shell` reads none. Every other preset takes `version`, the agent release to install. `context_window` is the model's window. `openhands_sdk` and `mini_swe_agent` do not read it. `vision` says whether the policy reads images. `codex`, `claude_code`, `gemini_cli` and `mini_swe_agent` do not read it. |
| `env` | table | `{}` | Environment of the agent's process. |

### `[[agent.mcp_servers]]`

An MCP server handed to agents that take tool servers.

| Key | Type | Default | What it does |
|---|---|---|---|
| `name` | string | `required` | The name the agent lists the server under. |
| `transport` | "stdio" \| "sse" \| "streamable-http" | `required` | How the agent reaches the server. With `stdio` the agent starts it as a program; with `sse` and `streamable-http` it connects to a URL. |
| `command` | string | `unset` | `stdio`: the program to start. |
| `args` | [string, ...] | `[]` | `stdio`: its arguments. |
| `url` | string | `unset` | `sse` and `streamable-http`: where the server listens. |

### `[agent.custom_shell]`

A shell command to run in a sandbox.

The command the `shell` harness runs. The instruction is in `$MINEBREW_INSTRUCTION`.

| Key | Type | Default | What it does |
|---|---|---|---|
| `command` | string | `required` | The command line, as a shell takes it. |
| `cwd` | string | `unset` | Folder it runs in. Unset takes the sandbox's workdir. |
| `env` | table | `unset` | Environment for this command, on top of the sandbox's. |

### `[runtime]`

The sandbox each task runs in, and where task images are kept.

| Key | Type | Default | What it does |
|---|---|---|---|
| `backend` | string | `"docker"` | `docker`, `apptainer`, `agentenv`, or your own `BaseRuntime` as `package.module:Class` or `path/file.py:Class`. |
| `env` | table | `{}` | Environment of the prepare steps and the agent's commands. Under `apptainer` and `agentenv` every other command in the sandbox gets it too, such as a harness's setup and the evaluator's commands. Under `docker` those run without it. |
| `network` | string | `"host"` | The container network: `host`, `none`, or a network the backend knows (`ptp` for Apptainer). `none` cuts the sandbox off from the gateway as `allow_internet = false` does. |
| `workdir` | string | `unset` | Where the agent starts. A JSONL task built from a Dockerfile brings that file's last `WORKDIR`. A Harbor task always brings one, its Dockerfile's last `WORKDIR` or `/`, so a `workdir` in `[runtime]` never applies to it. Unset by the run and the task, it is `/minebrew/session`. |
| `skills` | string | `unset` | A host folder of Agent Skills, one per subfolder. The harness installs them into its agent. |
| `cpus` | int | `unset` | CPU cores of one sandbox. Docker caps its CPU time at that many cores. Apptainer pins it to that many host cores. `agentenv`, and Apptainer with `options.rootless`, refuse a task that sets it. Unset is no limit. |
| `memory_mb` | int | `unset` | Memory cap of one sandbox, in MB. Unset is no cap. `agentenv` refuses a task that sets it. Apptainer does not apply it when the launcher itself runs in an unprivileged container, as in a Slurm job. |
| `gpus` | int | `0` | GPUs of one sandbox. Docker passes the count (`--gpus`). Apptainer reads only whether it is above 0 (`--nv`). `agentenv` refuses a task that asks for one. |
| `allow_internet` | bool | `true` | False runs the sandbox without a network. Under `docker` and `apptainer` that also cuts it off from the gateway, so an agent in it reaches no model: there it is for a sandbox that only grades, such as a Harbor task's offline verifier. `agentenv` keeps the gateway reachable. |
| `volumes` | [string, ...] | `[]` | Host paths bound into the sandbox, each as `source:target` or `source:target:ro`. |
| `options` | table | `{}` | Settings of one backend. Apptainer reads three. `rootless` (default false) runs the sandbox as an unprivileged host user in a user namespace, for which the launcher must provide uidmap, squashfuse, an `/etc/subuid` range and a home for that user. `uid` (default 1000) is that user. `cgroup` (default `/sys/fs/cgroup/minebrew`) is the cgroup folder where a rootless sandbox's memory cap is kept. |
| `image_dir` | string | `unset` | Folder of the SIF files the apptainer backend runs. |
| `build_workers` | int | `unset` | Task images built at once. Unset: a quarter of this machine's CPU cores, 32 at most. |
| `image_builder` | "docker" \| "buildah" | `unset` | `buildah` builds without a Docker daemon, for a launcher that runs inside an unprivileged container. Unset: `docker`, or `buildah` under the apptainer backend where no Docker daemon answers. |
| `registry_mirror` | string | `unset` | A Docker Hub mirror the buildah builder asks first. |

### `[[runtime.prepare]]`

One step of setting up a new sandbox, run before anything else in it: an upload or a command. Steps run in the order listed.

| Key | Type | Default | What it does |
|---|---|---|---|
| `type` | "upload_file" \| "upload_dir" \| "exec" | `required` | `upload_file` and `upload_dir` copy a host path into the sandbox. `exec` runs a command in it. |
| `source` | string | `unset` | Uploads: the host path. |
| `target` | string | `unset` | Uploads: the path in the sandbox. |
| `command` | string | `unset` | `exec`: the shell command. |
| `cwd` | string | `unset` | `exec`: folder it runs in. Unset is `/minebrew/session`, the session's own folder. The sandbox's `workdir` does not apply to a prepare step. |
| `env` | table | `unset` | `exec`: environment for this command. |

### `[builder]`

How a session's model calls become training traces.

| Key | Type | Default | What it does |
|---|---|---|---|
| `strategy` | string | `"prefix_merging_exclude_compaction"` | `per_request` (one trace per model call), `prefix_merging` (calls that extend one conversation become one trace), `prefix_merging_exclude_compaction` (the same, leaving out the agent's own summarizing calls), or your own `BaseTrajectoryBuilder` as `package.module:Class` or `path/file.py:Class`. |
| `config` | table | `{}` | Keyword arguments of the builder. |

### `[evaluator]`

How a session is scored. Keys a task brings of its own win over these.

| Key | Type | Default | What it does |
|---|---|---|---|
| `strategy` | string | `unset` | `harbor` (the task's own `tests/test.sh`), `command` (one command that passes or fails), `session_completed`, or your own `BaseTrajectoryEvaluator` as `package.module:Class` or `path/file.py:Class`. |
| `config` | table | `{}` | Keyword arguments of the evaluator. |
| `env` | table | `{}` | Environment of the commands the evaluator runs. |
| `refresh_runtime` | bool | `false` | Grade in a new sandbox of the task, not in the one the agent used. |
