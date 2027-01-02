# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Every table and key a run's TOML files may hold, with its default and what it does.

``Config`` is the whole run. A table in a TOML file is a class here, a key is a field, and the text under a field
is its documentation: `mbrew help` prints it, and `mbrew help --markdown` writes the tables of docs/config.md
from it. A key that is not listed is an error, so a typo never becomes a default.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal, get_args

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, TypeAdapter, ValidationInfo, model_validator

from minebrew.config.check import resolve
from minebrew.harness.models import AgentSpec
from minebrew.runtime.models import RuntimeSettings
from minebrew.trajectory.models import EvaluatorSettings, StrategySpec

Pair = tuple[float, float]


class Table(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=(), use_attribute_docstrings=True)


def table_of(annotation: Any) -> type[BaseModel] | None:
    """The table class a key's type holds: the type itself, or the one inside an optional, a union or a list."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    return next(filter(None, map(table_of, get_args(annotation))), None)


class Adam(Table):
    """AdamW. With ``optim = "muon"`` it trains the parameters Muon leaves alone: vectors, embeddings, the head."""

    lr: float = 1e-6
    """Peak learning rate. With Muon it is the rate of the vectors and embeddings; the output head follows
    ``muon.lr``."""
    betas: Pair = (0.9, 0.95)
    """Decay rates of the running averages of the gradient and of its square."""
    eps: float = 1e-8
    """Added to the denominator of the update, so that it never divides by zero."""
    weight_decay: float = 0.0
    """Decoupled weight decay on every trained weight. With Muon, embeddings and the output head get none, and
    the Muon weights take it unless ``muon.weight_decay`` is set."""


class CriticAdam(Adam):
    """AdamW of the value model, with the keys of ``[actor.adam]``."""

    lr: float = 5e-6
    """Peak learning rate of the critic, with the same meaning as ``actor.adam.lr``. The default is higher: a
    value model usually takes a higher rate than the policy."""


class Muon(Table):
    """Muon. With ``optim = "muon"`` it trains the weight matrices of linear layers and the MoE expert weights."""

    lr: float = 0.02
    """Learning rate of the weights Muon trains, which Muon scales by each matrix's shape. The output head, an
    AdamW group, takes this value divided by the square root of its input width."""
    momentum: float = 0.95
    """Share of the momentum buffer kept at each step: the buffer becomes ``momentum * buffer + gradient``."""
    weight_decay: float | None = None
    """Unset takes ``adam.weight_decay``."""
    nesterov: bool = True
    """Orthogonalize ``momentum * buffer + gradient``, the Nesterov look-ahead, in place of the buffer itself."""
    experts_adamw: bool = False
    """Train MoE expert weights with AdamW and leave the rest to Muon."""


class Optimizer(Table):
    """The optimizer and learning-rate schedule of a trained model: the keys the actor and the critic share."""

    optim: Literal["adam", "muon"] = "adam"
    """``adam`` trains every weight with AdamW. ``muon`` trains the weight matrices of linear layers and the MoE
    expert weights with Muon, and biases, norms, embeddings and the output head with AdamW. It does not run with
    ``fsdp.offload = "optimizer"``."""
    adam: Adam = Field(default_factory=Adam)
    muon: Muon = Field(default_factory=Muon)
    lr_scheduler: str = "constant"
    """Learning-rate schedule, by its name in Hugging Face Transformers: ``constant``, ``constant_with_warmup``,
    ``linear``, ``cosine``, ``cosine_with_min_lr`` and others."""
    lr_warmup_ratio: float = 0.03
    """Share of the run's steps over which the learning rate climbs from 0 to its peak. ``constant`` has no
    warmup and ignores it."""
    min_lr_ratio: float = 0.1
    """Where the learning rate ends, as a fraction of its peak. Read only by the schedules with ``min_lr`` in
    their name."""
    max_norm: float = 1.0
    """Gradient clipping norm."""


class Actor(Optimizer):
    """The policy being trained, its loss and its optimizer."""

    model_name_or_path: str
    """Hugging Face id or a local directory."""
    gradient_checkpoint: str = "full"
    """Activation checkpointing: ``full`` (whole blocks), ``selective`` (per operation) or ``none``."""
    aux_loss_coef: float = 0.0
    """Weight of the MoE load-balancing loss."""
    freezing_steps: int = 0
    """With a critic: steps the policy stays frozen while the value model fits the first rollouts."""
    freeze_visual_encoder: bool = True
    """Train the language model only: a vision tower keeps the weights it was loaded with. Saves memory and
    shortens every weight sync. It changes nothing for a model without one."""
    freeze_moe_router: bool = False
    """Do not train the MoE router, the layer that picks each token's experts. The critic's router is then
    frozen too."""
    language_model_only: bool = False
    """Build the model without its vision tower, in training and in the engines. A model whose config cannot
    leave the tower out (Muse Glimmer) keeps it in training, frozen. Agents are told that the model reads no
    images, unless their harness file sets ``vision``, and the gateways put a note in place of an image an agent
    sends all the same. For a model that cannot train on images under context parallel, such as Qwen4-35B-A3B,
    or whose images the engines cannot read."""
    routing_replay: bool = False
    """For a mixture-of-experts model: train each token through the experts the engine chose for it in the
    rollout, and do not choose them again. The engines return the choice with every turn. A router that chooses
    again in training picks other experts for part of the tokens, and their log-probs then differ from the
    rollout's."""
    freeze: dict[str, Any] = {}
    """AutoModel's freeze config, handed on as written. ``freeze_parameters`` takes exact parameter names and
    ``freeze_modules`` a list of ``{glob = "..."}``. A frozen weight is not trained and not sent to the engines,
    which keep the value they loaded."""
    loss_mode: Literal["ppo", "cispo", "gspo", "unclipped_is"] = "unclipped_is"
    """The policy-gradient surrogate.

    - ``ppo``: clipped surrogate, optionally with ``dual_clip``.
    - ``cispo``: clips only the upper side of the ratio and stops the gradient through it
      (https://arxiv.org/abs/2506.13585); the high value of ``eps_clip_low_high`` is the ratio's ceiling.
    - ``gspo``: clips one ratio per sequence, its geometric mean (https://arxiv.org/abs/2507.18071).
    - ``unclipped_is``: untruncated token importance sampling against the rollout log-probs. FlashREINFORCE
      gates it with ``rollout_kl_gate``; REINFORCE-K penalizes it with ``token_kl_penalty``.
    """
    eps_clip_low_high: Pair = (0.2, 0.2)
    """Policy clip range below and above 1."""
    dual_clip: float | None = None
    """``ppo``: a second, wider clip for negative advantages. Must be above 1."""
    rollout_kl_gate: float = 0.01
    """``unclipped_is``: a rollout whose mean KL to the learner on its sampled actions exceeds this loses its
    reward term. ``inf`` rejects nothing."""
    token_kl_penalty: float = 0.0
    """``unclipped_is``: weight of a penalty on every action token that pulls the learner back to the probability
    the rollout engine sampled it with."""
    entropy_coef: float | None = None
    """Any nonzero value computes and logs the entropy; a positive one rewards it."""
    num_nodes: int | None = Field(None, gt=0)
    """Nodes that train. Unset: 1 on one machine, half of a Slurm job's nodes."""
    num_gpus_per_node: int | None = Field(None, gt=0)
    """GPUs that train on each node. Unset: half of one machine's GPUs, the other half serve the model; every
    GPU of a node where a job has several."""


class Reference(Table):
    """The frozen reference policy of a KL-to-reference term. Built only when ``algo.kl.init_coef`` is positive."""

    model_name_or_path: str | None = None
    """Unset takes the actor's checkpoint."""
    num_nodes: int = Field(1, gt=0)
    """Nodes that hold the reference model."""
    num_gpus_per_node: int = Field(8, gt=0)
    """GPUs it takes on each of those nodes. With ``train.colocate_fsdp_models`` both counts must equal the
    actor's."""


class Critic(Optimizer):
    """The value model. Built only when ``algo.advantage.estimator`` is ``gae``."""

    model_name_or_path: str | None = None
    """Unset takes the actor's checkpoint."""
    adam: CriticAdam = Field(default_factory=CriticAdam)
    value_clip: float = 0.2
    """PPO value clipping. The loss also scores the new value held within this distance of the value the critic
    gave when the rollout was collected, and takes the larger of the two errors."""
    freeze_moe_router: bool = False
    """Do not train the critic's MoE router. ``actor.freeze_moe_router`` freezes it as well."""
    max_epochs: int | None = Field(None, gt=0)
    """Passes over each batch. Unset takes ``train.max_epochs``."""


class Fsdp(Table):
    """How the trained model is loaded and spread over its GPUs."""

    tp_size: int = Field(1, gt=0)
    """Tensor parallel size."""
    cp_size: int | None = Field(None, gt=0)
    """Context parallel size: one long sequence split over this many GPUs. Unset: the training GPUs of one node,
    which fits the longest traces. Each halving doubles the samples trained at once (data parallel), which is
    much faster where the traces still fit."""
    ep_size: int = Field(1, gt=0)
    """Expert parallel size: how many training GPUs share the experts of a MoE model. A MoE model needs more
    than 1, and the count must divide the training GPUs."""
    sequence_parallel: bool = False
    """With ``tp_size`` above 1, also split the activations between tensor-parallel layers along the sequence.
    Not every model supports it, and a critic does not."""
    offload: Literal["none", "optimizer", "full"] = "none"
    """What moves to CPU memory. ``optimizer`` runs the AdamW step on CPU, the same numbers with a lower peak on
    the GPU. ``full`` also streams the parameters, which is slower."""
    param_dtype: Literal["bf16", "fp16"] = "bf16"
    """Precision the trained model computes its forward and backward passes in. The weights the optimizer
    updates stay in fp32."""
    attn_implementation: str = "flash_attention_2"
    """``sdpa``, ``eager``, ``flex``, ``fa4``, ``te``, ``flash_attention_2`` or ``tilelang``. The sparse attention
    of Qwen4 runs on ``fa4`` or ``flex``."""
    packing_samples: bool = False
    """Pack samples into one sequence without padding. A model with a native AutoModel implementation needs
    ``te`` or ``tilelang`` for it. One that loads through Hugging Face Transformers needs ``flash_attention_2``."""
    defer_grad_sync: bool = False
    """Reduce gradients across GPUs once per step, not once per microbatch. Faster, with a higher memory peak."""
    moe_reshard_after_forward: bool = False
    """Free the gathered expert weights after each forward pass."""
    backend: dict[str, Any] = {}
    """Kernel choices handed to AutoModel's ``BackendConfig`` as written, for a model AutoModel implements
    itself. MineBrew sets ``dispatcher = "hybridep"`` (how tokens reach MoE experts on other GPUs; ``torch`` is
    the other), ``rms_norm = "torch_fp32"`` and ``gate_precision = "float32"`` (the MoE router), and lets
    ``linear`` and ``experts`` follow ``attn_implementation``. A key here wins over those."""


class Checkpoint(Table):
    """What a run saves and how it resumes."""

    path: str = "./ckpt/checkpoints_rl_ray"
    """Resumable checkpoints: weights, optimizer and scheduler state. ``--out`` places it."""
    output_dir: str = "./ckpt"
    """The final Hugging Face export. ``--out`` places it."""
    save_steps: int = -1
    """Save a resumable checkpoint every this many steps. -1 saves none while the run trains. In both cases one is
    saved when training ends."""
    save_hf: bool = True
    """Also export a Hugging Face snapshot with each resumable checkpoint."""
    save_hf_steps: int | None = None
    """Export the snapshot only every this many steps, a multiple of ``save_steps``."""
    disable_final_save: bool = False
    """Skip the Hugging Face export to ``hf/`` in the run folder when training ends."""
    max_num: int = 3
    """Snapshots kept; older ones are removed. 0 keeps all."""
    dcp_max_num: int | None = None
    """Resumable checkpoints kept. They hold optimizer state and are large. Unset takes ``max_num``."""
    max_mem: float = float("inf")
    """Disk budget for kept checkpoints, in GB."""
    load_enable: bool = False
    """Resume from the latest checkpoint in ``path``."""
    load_model_only: bool = False
    """Resume the weights but start the optimizer fresh, for a change of optimizer."""
    open_tasks: Literal["skip", "rerun", "reuse"] = "rerun"
    """What a resumed run does with the tasks its checkpoint left open: sent out, but not trained on.

    - ``skip``: they are not run again.
    - ``rerun``: they run again from the start.
    - ``reuse``: they run again, and each keeps the sessions its group had saved, so only the missing ones run.
      With ``actor.routing_replay`` the routed experts of each session are saved beside it, a byte for each token,
      layer and expert, and deleted at the first checkpoint that no longer needs them."""


class Board(Table):
    """The dashboard a run starts."""

    dir: str = Field(default_factory=lambda: f"./runs/rl_{datetime.now():%m%d-%H%M%S}")
    """The run directory: metrics, samples and GPU polls. Its name is the run's name. ``--out`` places it."""
    root: str | None = None
    """Folder whose runs are listed next to this one. Unset takes the parent of ``dir``."""
    port: int = 6006
    """A taken port falls back to a free one."""


class Data(Table):
    """Token budgets and the task file."""

    task_dataset: str | None = None
    """A JSONL file of tasks to run, for files without a ``[dataset]`` table. With one, leave it unset: ``mbrew``
    writes the tasks it reads to ``tasks.jsonl`` in the run folder."""
    max_samples: int = Field(100_000_000, gt=0)
    """Use the first this many tasks."""
    max_len: int | None = Field(None, gt=0)
    """Context window of the rollout engine: prompt plus response. Unset: the largest ``context_window`` of the
    agents plus ``rollout.max_new_tokens``, or 2048 where one of the two is not set."""
    train_max_len: int | None = None
    """Cut each trace to this many tokens for training only. Bounds memory on few GPUs."""
    max_images_per_prompt: int = 0
    """Most images one prompt may hold, for a model that reads them. Above 0 the engines also drop vLLM's cache of
    image features, which a weight update makes stale. 0 sets no limit: the engines keep vLLM's own."""
    disable_fast_tokenizer: bool = False
    """The trainer loads the slow (Python) tokenizer in place of the fast one. It reads only special token ids
    from it and saves it with each Hugging Face export. Has no effect on a model that reads images."""


class Advantage(Table):
    """How rewards become advantages."""

    estimator: Literal["reinforce", "rloo", "reinforce_baseline", "grpo", "dr_grpo", "gae", "batch_mean"] | None = None
    """``rloo``, ``reinforce_baseline``, ``grpo`` and ``dr_grpo`` compare the rollouts of one task. ``batch_mean``
    centers one rollout per task over the batch. ``gae`` trains a critic. Unset: under the ``unclipped_is`` loss
    ``dr_grpo``, or ``batch_mean`` with one rollout per task; ``reinforce`` under the other losses."""
    gamma: float = 1.0
    """Discount."""
    lam: float = 1.0
    """GAE lambda."""
    no_whiten: bool = False
    """Skip mean and std normalization over the batch (``reinforce``, ``reinforce_baseline``, ``gae``)."""
    is_correction_level: Literal["off", "token", "seq", "geo"] = "off"
    """Correct for the gap between the log-probs the rollout engine sampled with and the ones training recomputes:
    per token, per sequence (product) or per sequence (geometric mean)."""
    is_correction_mode: Literal["mask", "clip", "trunc"] = "mask"
    """Out-of-range ratios are dropped (``mask``), clamped (``clip``) or clamped from above (``trunc``)."""
    is_correction_threshold: Pair = (0.5, 5.0)
    """With ``is_correction_level`` on: the range ``[low, high]`` a correction ratio must stay in. ``trunc`` reads
    only the high value."""


class Kl(Table):
    """The KL term to the reference policy."""

    init_coef: float | None = None
    """0 builds no reference model. Unset: 0 under the ``unclipped_is`` loss, which carries its own correction,
    and 0.01 under the others."""
    use_loss: bool = False
    """Add the KL to the loss as a term of its own. Without it the KL is a penalty on each token's reward, and
    only the ``reinforce`` and ``gae`` estimators apply that penalty."""
    estimator: Literal["k1", "k2", "k3"] = "k1"
    """How each token's KL is estimated from ``r``, the log ratio of learner to reference: ``k1`` is ``r``,
    ``k2`` is ``r^2 / 2``, ``k3`` is ``exp(-r) - 1 + r``. ``k1`` suits the reward, ``k2`` and ``k3`` the loss."""
    target: float | None = None
    """Set to adapt the coefficient so the measured KL moves toward this value."""
    horizon: int = 10000
    """Rollout samples over which the adaptive coefficient moves."""


class Algo(Table):
    """The learning algorithm: how advantages are estimated, the KL term, and which task groups a step keeps."""

    advantage: Advantage = Field(default_factory=Advantage)
    kl: Kl = Field(default_factory=Kl)
    dynamic_filtering_enable: bool = False
    """Drop a task group whose rollouts all scored the same or whose mean reward is outside
    ``dynamic_filtering_range``, and replace it with a new task."""
    dynamic_filtering_range: Pair = (0.0, 1.0)
    """``[low, high]``: with ``dynamic_filtering_enable``, a task group is kept only when its mean reward lies
    strictly between the two."""


class Reward(Table):
    """What is done to the rewards the evaluators return."""

    clip_range: Pair = (-10.0, 10.0)
    """Each reward is clamped to ``[low, high]`` before advantages are computed."""


class Vllm(Table):
    """The rollout engines. Unset keys keep vLLM's own choice."""

    num_engines: int | None = Field(None, gt=0)
    """Engines started, each on its own GPUs. Unset: as many as fit on the GPUs that do not train."""
    tensor_parallel_size: int = 1
    """GPUs one engine replica splits the model over."""
    pipeline_parallel_size: int = 1
    """Stages the layers are split into, each on its own ``tensor_parallel_size`` GPUs. For a model too large
    for one node: tensor parallel inside a node, pipeline across nodes. Needs the ``ray`` backend, and cannot be
    combined with ``data_parallel_size`` above 1."""
    data_parallel_size: int = 1
    """Replicas inside one engine. An engine takes ``tensor * pipeline * data`` GPUs."""
    tool_call_parser: str
    """vLLM's parser for the model's tool calls, such as ``qwen3_xml``."""
    reasoning_parser: str | None = None
    """vLLM's parser that separates the model's thinking from its answer, such as ``qwen3``. Unset leaves the
    thinking in the answer text."""
    gpu_memory_utilization: float = 0.9
    """Share of each GPU's memory an engine takes. What the weights leave of it is the KV cache. Lower it when
    something else uses the same GPU."""
    dtype: str = "bfloat16"
    """Precision the engines hold the weights and compute in: ``bfloat16``, ``float16``, ``float32``, or
    ``auto`` for vLLM's pick from the checkpoint. The trainer's is ``fsdp.param_dtype``."""
    enable_prefix_caching: bool = True
    """Reuse the KV cache of a shared prompt prefix, which an agent session resends at every call. The cache is
    cleared after every weight update."""
    mtp_num_speculative_tokens: int = 0
    """Speculative decoding with the model's own multi-token head. Not with prefix caching."""
    distributed_executor_backend: Literal["ray", "mp", "uni"] | None = None
    """How an engine runs its workers. Unset picks ``uni`` for a one-GPU engine, ``mp`` with
    ``data_parallel_size`` above 1, and ``ray`` otherwise. Only ``ray`` lets one engine span nodes."""
    args: dict[str, Any] = {}
    """Arguments handed to each vLLM engine as written, under the names vLLM gives them (``AsyncEngineArgs``). A
    name vLLM does not know stops the launch before an engine starts, and what MineBrew sets itself (the model,
    the GPU counts, the keys above this one) cannot be set here. The ones runs have needed:

    - ``max_num_batched_tokens``: tokens the scheduler takes in one step. A longer prompt is read in chunks, and
      a model with recurrent state (Mamba, GDN) then carries that state from one chunk to the next.
    - ``gdn_prefill_backend``: the kernel the linear-attention (GDN) layers of Qwen3.5 and Qwen3.8 read a prompt
      with: ``flashinfer``, ``triton`` or ``cutedsl``.
    - ``mamba_ssm_cache_dtype``: ``float32`` keeps the rollout log-probs of Mamba hybrids close to the training
      recompute.
    - ``kv_cache_dtype``: such as ``fp8``, which halves the KV cache at some loss of precision.
    - ``block_size``: tokens in one block of the KV cache. MiniMax-M3 needs 128.
    - ``attention_backend``: ``TRITON_ATTN`` is the one for a driver too old for the FlashAttention kernels.
    - ``moe_backend``: vLLM's kernel for MoE experts, such as ``triton``.
    - ``enable_expert_parallel``: MoE models, each GPU of an engine holds whole experts.
    - ``disable_custom_all_reduce``: for a host where an engine with ``tensor_parallel_size`` above 1 crashes at
      start.
    - ``enforce_eager``: neither torch.compile nor CUDA graphs, to rule both out when an engine misbehaves."""

class Rollout(Table):
    """How tasks are run."""

    n_samples_per_task: int = 1
    """Sessions run for each task: the group."""
    batch_size: int = Field(1024, gt=0)
    """Task groups per training step."""
    vllm_generate_batch_size: int | None = None
    """Task groups running at once. Unset: 32 sessions an engine, and no more than ``batch_size`` groups. Lower
    it when the engines' KV cache fills."""
    max_new_tokens: int | None = None
    """Longest single response."""
    temperature: float = 1.0
    """Sampling temperature of every model call. It replaces whatever the agent asks for, and training recomputes
    the log-probs at the same value."""
    top_p: float = 1.0
    """Nucleus sampling cutoff, also set for every model call. Must stay 1.0 with
    ``algo.advantage.is_correction_level`` on or ``actor.loss_mode = "unclipped_is"``: both need log-probs over
    the whole vocabulary."""
    session_timeout: float = 600.0
    """Seconds a session may take."""
    drop_timeouts: bool = False
    """A session that timed out is not graded, and its whole task group leaves the training step. Without it the
    session's final state is graded like any other."""
    postrun_grace: float = 900.0
    """Seconds that building and grading a trajectory always get. They get what is left of ``session_timeout``
    when that is more."""
    gateway_count: int | None = Field(None, gt=0)
    """Gateways started, spread over the nodes. Unset: enough to run every session at once with half of each
    gateway's places free."""
    gateway_concurrency: int | None = Field(None, gt=0)
    """Sessions each gateway runs at once. Further sessions wait for a place with their ``session_timeout``
    already running. A task group goes to one gateway whole, so keep it at or above ``n_samples_per_task``.
    Unset: twice ``n_samples_per_task``, and at least 32."""
    gateway_init_workers: int | None = None
    """Sessions each gateway starts at once. Unset takes ``gateway_concurrency``."""
    gateway_postrun_workers: int | None = None
    """Sessions each gateway grades at once. Unset takes ``gateway_concurrency``."""
    gateway_advertise_host: str | None = None
    """Host the agents reach the gateways at. Unset takes each gateway's node address."""
    gateway_port: int = 0
    """Port of the first gateway; the next ones count up. 0 takes free ports."""
    save_dir: str = "./rollout_results"
    """Where sessions are saved, shared by all nodes. ``--out`` places it."""
    forward_env: list[str] = []
    """Shell variables handed to every worker by name, for what a harness or evaluator of yours reads there,
    such as an API key. Keeps the value out of the config files."""
    session_dir: str | None = None
    """Working files of running sessions, on each node. Set a node-local path when the run folder is on Lustre
    or NFS. Unset takes ``rollouts/sessions/`` in the run folder."""
    only: bool = False
    """Run the tasks and train nothing. ``mbrew rollout`` sets it."""


class Train(Table):
    """The training loop."""

    steps_per_rollout: int | None = None
    """Split each rollout batch evenly into this many optimizer steps. Unset under the ``unclipped_is`` loss: 1,
    the one value it takes."""
    batch_size: int | None = Field(None, gt=0)
    """Samples per optimizer step. Derived when ``steps_per_rollout`` is set; otherwise 128."""
    micro_batch_size: int = Field(1, gt=0)
    """Samples per GPU per forward pass."""
    max_tokens_per_gpu: int = 16192
    """Token budget of one microbatch with ``dynamic_batch_enable``."""
    dynamic_batch_enable: bool = False
    """Group samples into microbatches by ``max_tokens_per_gpu``."""
    max_epochs: int = Field(1, gt=0)
    """Passes over each batch."""
    num_episodes: int = Field(1, gt=0)
    """Passes over the dataset."""
    max_steps: int | None = Field(None, gt=0)
    """Stop after this many steps."""
    stop_at: float | None = None
    """Unix time the job ends. The run saves a checkpoint and stops before it."""
    seed: int = 42
    """Random seed of the training workers (Python, NumPy, PyTorch). Rollout engine number ``i`` takes
    ``seed + i``. The order tasks are drawn in is not seeded."""
    full_determinism_enable: bool = False
    """Training uses PyTorch's deterministic algorithms, which is slower. The rollout engines sample as they do
    without it."""
    async_queue_size: int = Field(1, gt=0)
    """Rollout batches generated ahead of training."""
    partial_rollout_enable: bool | None = None
    """Let sessions keep generating while weights are updated. Unset: on where the loss corrects for it (the
    ``unclipped_is`` loss, or ``algo.advantage.is_correction_level``), off elsewhere."""
    colocate_fsdp_models: bool = False
    """Actor, reference and critic share the actor's GPUs."""


class Debug(Table):
    """Switches for looking inside a run. None of them changes training."""

    keep_sessions: bool = False
    """Leave each session's working folder where it ran, under ``rollout.session_dir``: the agent's own logs and
    what the evaluator wrote. Without it the folder is removed when the session ends. For a small run; they add up."""
    rollout_dump_dir: str | None = None
    """Save each rollout batch here."""
    rollout_replay_dir: str | None = None
    """Train on batches saved by ``rollout_dump_dir`` and generate nothing."""
    check_weight_update_equal: bool = False
    """After each weight update, name the parameters the rollout engines did not receive."""
    dump_rollout_logprobs: str | None = None
    """A file that gets, once, each token of the first trained sequence with its rollout log-prob and the one the
    trainer recomputes: the two disagree when rollout and training tokenize or template differently."""
    routing_agreement: bool = False
    """With ``actor.routing_replay``: one more forward of each batch in which the model chooses its own experts.
    Logs how often they are the rollout's, and the log-prob gap to the rollout without the replay."""
    grad_stats: bool = False
    """Print the parameters with the largest gradients once before each optimizer step, ahead of clipping."""
    grad_stats_topk: int = 8
    """How many parameters ``grad_stats`` lists."""
    grad_stats_filter: list[str] = []
    """Only parameters whose name contains one of these. An empty list reports every parameter."""


class Dataset(Table):
    """Where the tasks come from. Keys other than these two belong to the reader."""

    model_config = ConfigDict(extra="allow")

    format: str
    """``harbor`` (a folder of Harbor task folders), ``jsonl`` (one task per line), or your own reader as
    ``package.module:function`` or ``path/file.py:function``."""
    path: str | None = None
    """The folder of Harbor task folders, or the JSONL file. A relative one starts at the folder ``mbrew`` runs in.
    A reader of your own may read it too."""


class Runtime(RuntimeSettings):
    """The sandbox each task runs in, and where task images are kept."""

    image_dir: str | None = None
    """Folder of the SIF files the apptainer backend runs."""
    build_workers: int | None = Field(None, gt=0)
    """Task images built at once. Unset: a quarter of this machine's CPU cores, 32 at most."""
    image_builder: Literal["docker", "buildah"] | None = None
    """``buildah`` builds without a Docker daemon, for a launcher that runs inside an unprivileged container.
    Unset: ``docker``, or ``buildah`` under the apptainer backend where no Docker daemon answers."""
    registry_mirror: str | None = None
    """A Docker Hub mirror the buildah builder asks first."""


class Builder(StrategySpec):
    """How a session's model calls become training traces."""

    strategy: str = Field(
        "prefix_merging_exclude_compaction", description=StrategySpec.model_fields["strategy"].description
    )


class Evaluator(EvaluatorSettings):
    """How a session is scored. Keys a task brings of its own win over these."""


# Keys the launcher sets from --out. No file and no typed key may hold them, and the reference leaves them out.
PLACED = {("rollout", "save_dir"), ("ckpt", "path"), ("ckpt", "output_dir"), ("board", "dir")}

_AGENTS = TypeAdapter(list[AgentSpec])


def _agent(value: Any) -> Any:
    """Read ``[agent]`` as the shape it was written in, so a mistake in it is reported once, under its own key."""
    if isinstance(value, list):
        return _AGENTS.validate_python(value)
    return value if value is None else AgentSpec.model_validate(value)


class Config(Table):
    """A run: three TOML files merged in order (harness, data, recipe), then command-line overrides."""

    actor: Actor
    vllm: Vllm
    ref: Reference = Field(default_factory=Reference)
    critic: Critic = Field(default_factory=Critic)
    fsdp: Fsdp = Field(default_factory=Fsdp)
    algo: Algo = Field(default_factory=Algo)
    reward: Reward = Field(default_factory=Reward)
    data: Data = Field(default_factory=Data)
    rollout: Rollout = Field(default_factory=Rollout)
    train: Train = Field(default_factory=Train)
    ckpt: Checkpoint = Field(default_factory=Checkpoint)
    board: Board = Field(default_factory=Board)
    debug: Debug = Field(default_factory=Debug)

    dataset: Dataset | None = None
    agent: Annotated[AgentSpec | list[AgentSpec] | None, BeforeValidator(_agent)] = None
    """Several ``[[agent]]`` tables make a pool: every task image holds them all, and each task group runs one,
    drawn at random."""
    runtime: Runtime = Field(default_factory=Runtime)
    builder: Builder = Field(default_factory=Builder)
    evaluator: Evaluator = Field(default_factory=Evaluator)
    env: dict[str, str] = {}
    """Environment variables for the launcher and every worker. A value already set in the shell wins."""

    @property
    def agents(self) -> list[AgentSpec]:
        """The ``[agent]`` table, or every ``[[agent]]`` of a pool."""
        return self.agent if isinstance(self.agent, list) else [self.agent] if self.agent else []

    @property
    def task_tables(self) -> dict[str, Any]:
        """What ``datasets.load`` lays under each task: ``[dataset]``, ``[runtime]``, ``[agent]`` and ``[evaluator]``
        as written, and ``[builder]`` with its default strategy."""
        tables = self.model_dump(include={"dataset", "runtime", "agent", "builder", "evaluator"}, exclude_unset=True)
        tables["builder"] = self.builder.model_dump()
        tables.setdefault("runtime", {}).update(
            image_builder=self.runtime.image_builder, build_workers=self.runtime.build_workers
        )
        return {name: tables.get(name) or {} for name in ("dataset", "runtime", "agent", "builder", "evaluator")}

    @model_validator(mode="after")
    def _resolve(self, info: ValidationInfo) -> Config:
        resolve(self, (info.context or {}).get("machine"))
        return self
