# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Defaults that follow from other keys, and the combinations a run cannot start with.

``resolve`` runs once, when a ``Config`` is built: a run that would fail an hour in, after the engines have
loaded, fails here.
"""

from __future__ import annotations

import sys
from typing import NamedTuple

GROUP_ESTIMATORS = ("rloo", "reinforce_baseline", "grpo", "dr_grpo")
SESSIONS_PER_ENGINE = 32  # what one engine's KV cache held in the shipped runs; a recipe sets its own count


class Machine(NamedTuple):
    """What a run starts on, as far as a default depends on it."""

    gpus: int = 0
    """GPUs of one node."""
    nodes: int = 1
    docker: bool = True
    """Whether a Docker daemon answers."""
    cpus: int = 1
    """CPU cores of this node."""


def training_gpus(cfg) -> int:
    """GPUs the trained models take: the actor's, and a reference model's and a critic's where they are built."""
    if cfg.rollout.only:
        return 0
    actor = cfg.actor.num_nodes * cfg.actor.num_gpus_per_node
    if cfg.train.colocate_fsdp_models:  # actor, reference and critic take turns on the actor's GPUs
        return actor
    reference = cfg.ref.num_nodes * cfg.ref.num_gpus_per_node if cfg.algo.kl.init_coef > 0 else 0
    return actor + reference + (actor if cfg.algo.advantage.estimator == "gae" else 0)


def _layout(cfg, machine: Machine | None) -> None:
    """The GPU split, where the files leave it open: half train and half serve on one machine, half of the nodes
    each on several."""
    actor, vllm = cfg.actor, cfg.vllm
    unset = [
        name
        for name, value in (
            ("actor.num_nodes", actor.num_nodes),
            ("actor.num_gpus_per_node", actor.num_gpus_per_node),
            ("vllm.num_engines", vllm.num_engines),
        )
        if value is None and not (cfg.rollout.only and name.startswith("actor."))
    ]
    if unset and not (machine and machine.gpus):
        raise ValueError(f"{', '.join(unset)}: not set, and no GPU is found here to derive from. Set in the recipe")
    gpus, nodes = (machine.gpus, machine.nodes) if machine else (1, 1)
    if actor.num_nodes is None:
        actor.num_nodes = max(1, nodes // 2)
    if actor.num_gpus_per_node is None:
        actor.num_gpus_per_node = gpus if nodes > 1 else max(1, gpus // 2)
    if vllm.num_engines is None:
        per_engine = vllm.tensor_parallel_size * vllm.pipeline_parallel_size * vllm.data_parallel_size
        vllm.num_engines = (gpus * nodes - training_gpus(cfg)) // per_engine
        if vllm.num_engines < 1:
            raise ValueError(
                f"No GPU is left to serve the model: {gpus * nodes} here, {training_gpus(cfg)} train. Training takes "
                "at least two GPUs. With more, set actor.num_gpus_per_node and vllm.num_engines in the recipe, and "
                "ref.num_gpus_per_node where the loss builds a reference model"
            )


def _remark(text: str) -> None:
    print(f"[config] {text}", file=sys.stderr)  # stdout is the config itself under --dry-run


def resolve(cfg, machine: Machine | None = None) -> None:
    actor, algo, ckpt, data, fsdp, ref, rollout, train, vllm = (
        cfg.actor, cfg.algo, cfg.ckpt, cfg.data, cfg.fsdp, cfg.ref, cfg.rollout, cfg.train, cfg.vllm,
    )  # fmt: skip
    advantage, kl = algo.advantage, algo.kl

    # --- Defaults taken from other keys ---
    # The algorithm first: whether a reference model or a critic is built decides the GPU split.
    own_correction = actor.loss_mode == "unclipped_is"
    if advantage.estimator is None:
        group = "dr_grpo" if rollout.n_samples_per_task > 1 else "batch_mean"
        advantage.estimator = group if own_correction else "reinforce"
    if kl.init_coef is None:
        kl.init_coef = 0.0 if own_correction else 0.01
    if train.steps_per_rollout is None and own_correction:
        train.steps_per_rollout = 1
    if train.partial_rollout_enable is None:
        train.partial_rollout_enable = own_correction or advantage.is_correction_level != "off"
    _layout(cfg, machine)
    if fsdp.cp_size is None:
        fsdp.cp_size = max(1, actor.num_gpus_per_node // fsdp.tp_size) if actor.num_gpus_per_node else 1
    if cfg.runtime.image_builder is None:
        no_daemon = machine is not None and not machine.docker
        cfg.runtime.image_builder = "buildah" if cfg.runtime.backend == "apptainer" and no_daemon else "docker"
    if cfg.runtime.build_workers is None:
        cfg.runtime.build_workers = min(32, max(1, (machine.cpus if machine else 1) // 4))
    if ckpt.dcp_max_num is None:
        ckpt.dcp_max_num = ckpt.max_num
    if not rollout.vllm_generate_batch_size:
        in_flight = SESSIONS_PER_ENGINE * vllm.num_engines // rollout.n_samples_per_task
        rollout.vllm_generate_batch_size = min(rollout.batch_size, max(1, in_flight))
    if rollout.gateway_concurrency is None:
        rollout.gateway_concurrency = max(2 * rollout.n_samples_per_task, SESSIONS_PER_ENGINE)
    if rollout.gateway_count is None:
        sessions = rollout.vllm_generate_batch_size * rollout.n_samples_per_task
        rollout.gateway_count = max(1, -(-2 * sessions // rollout.gateway_concurrency))
    if rollout.gateway_init_workers is None:
        rollout.gateway_init_workers = rollout.gateway_concurrency
    if rollout.gateway_postrun_workers is None:
        rollout.gateway_postrun_workers = rollout.gateway_concurrency
    if actor.language_model_only:
        for agent in cfg.agents:
            agent.settings = {"vision": False, **agent.settings}
    windows = [agent.settings["context_window"] for agent in cfg.agents if "context_window" in agent.settings]
    try:
        window = max(map(int, windows), default=0)  # int() is how the harness reads it
    except (TypeError, ValueError, OverflowError):
        raise ValueError("agent.settings.context_window must be a number of tokens") from None
    no_window = "" if data.max_len or (window and rollout.max_new_tokens) else (
        ", the default where no agent sets a context_window: set it under [agent.settings], or set data.max_len"
    )
    if data.max_len is None:
        data.max_len = 2048 if no_window else window + rollout.max_new_tokens
    if train.steps_per_rollout is not None:
        if train.steps_per_rollout < 1 or train.max_epochs != 1:
            raise ValueError("train.steps_per_rollout must be positive and needs train.max_epochs = 1")
        batch_size = rollout.batch_size * rollout.n_samples_per_task // train.steps_per_rollout
        if train.batch_size not in (None, batch_size):
            raise ValueError(
                f"train.batch_size {train.batch_size} conflicts with train.steps_per_rollout "
                f"{train.steps_per_rollout}, which derives {batch_size}; set only one of them"
            )
        if not batch_size:
            raise ValueError(
                f"train.steps_per_rollout ({train.steps_per_rollout}) is more than the "
                f"{rollout.batch_size * rollout.n_samples_per_task} samples of a rollout batch"
            )
        train.batch_size = batch_size
    elif train.batch_size is None:
        train.batch_size = 128

    # --- Model and engines ---
    if not actor.model_name_or_path:
        raise ValueError("actor.model_name_or_path is required")
    if not vllm.tool_call_parser:
        raise ValueError("vllm.tool_call_parser is required, for example qwen3_xml")
    if vllm.enable_prefix_caching and vllm.mtp_num_speculative_tokens > 0:
        # Each is clean alone. Together the rollout log-probs drift about tenfold from the training recompute.
        raise ValueError("vllm.mtp_num_speculative_tokens cannot be combined with vllm.enable_prefix_caching")
    if data.max_images_per_prompt > 0 and actor.language_model_only:
        raise ValueError("data.max_images_per_prompt must be 0 with actor.language_model_only: no vision tower is built")
    if actor.routing_replay:
        if not vllm.enable_prefix_caching:
            raise ValueError("actor.routing_replay needs vllm.enable_prefix_caching: vLLM keeps the experts it chose with its prefix cache")
        if data.max_images_per_prompt > 0:
            raise ValueError("data.max_images_per_prompt must be 0 with actor.routing_replay: image tokens are rewritten for training")
        if fsdp.packing_samples:
            raise ValueError("fsdp.packing_samples cannot be combined with actor.routing_replay")
    if cfg.debug.routing_agreement and not actor.routing_replay:
        raise ValueError("debug.routing_agreement needs actor.routing_replay")
    if data.max_images_per_prompt > 0 and fsdp.packing_samples:
        _remark("fsdp.packing_samples is off for this run: packing does not support images")
        fsdp.packing_samples = False
    if fsdp.packing_samples and fsdp.attn_implementation not in ("te", "flash_attention_2", "tilelang"):
        raise ValueError("fsdp.packing_samples needs fsdp.attn_implementation te, flash_attention_2 or tilelang")

    # --- Rollout ---
    if min(
        rollout.gateway_count,
        rollout.gateway_concurrency,
        rollout.gateway_init_workers,
        rollout.gateway_postrun_workers,
    ) <= 0:
        raise ValueError("rollout.gateway_count and the gateway worker counts must be positive")
    if not 0 <= rollout.gateway_port <= 65535 - rollout.gateway_count + 1:
        raise ValueError("rollout.gateway_port leaves no room for every gateway's port")
    if rollout.session_timeout <= 0:
        raise ValueError("rollout.session_timeout must be positive")
    room = data.max_len - (rollout.max_new_tokens or 0)
    if room <= 0:
        raise ValueError(
            f"rollout.max_new_tokens ({rollout.max_new_tokens}) leaves no room for a prompt in data.max_len "
            f"({data.max_len}){no_window}"
        )
    if windows and window > room:
        raise ValueError(
            f"The agent's context_window ({window}) must fit in data.max_len - rollout.max_new_tokens ({room}): "
            "the engine cuts the start of a longer prompt, or refuses it when rollout.max_new_tokens is unset"
        )

    # --- Checkpoints ---
    if ckpt.save_steps == 0 or ckpt.save_steps < -1:
        raise ValueError("ckpt.save_steps is a number of steps, or -1 to save only when training ends")
    if ckpt.save_hf_steps and ckpt.save_steps > 0 and ckpt.save_hf_steps % ckpt.save_steps:
        raise ValueError(
            f"ckpt.save_hf_steps ({ckpt.save_hf_steps}) must be a multiple of ckpt.save_steps ({ckpt.save_steps}): "
            "the snapshot is exported with a resumable checkpoint"
        )
    if ckpt.open_tasks == "reuse" and actor.routing_replay:
        raise ValueError(
            'ckpt.open_tasks = "reuse" cannot be combined with actor.routing_replay: a saved session holds no '
            'routed experts. Set ckpt.open_tasks = "rerun"'
        )

    if rollout.only:
        return  # the rules below are about training steps, and this run makes none

    # --- Trained models ---
    gpus, parallel = actor.num_nodes * actor.num_gpus_per_node, fsdp.cp_size * fsdp.tp_size
    if gpus % parallel:
        raise ValueError(
            f"fsdp.cp_size * fsdp.tp_size ({parallel}) must divide the training GPUs, actor.num_nodes * "
            f"actor.num_gpus_per_node ({gpus}): lower fsdp.cp_size, or leave it out"
        )
    if gpus % fsdp.ep_size:
        raise ValueError(f"fsdp.ep_size ({fsdp.ep_size}) must divide the training GPUs ({gpus})")
    layout = (actor.num_nodes, actor.num_gpus_per_node)
    if train.colocate_fsdp_models and kl.init_coef > 0 and (ref.num_nodes, ref.num_gpus_per_node) != layout:
        raise ValueError(
            "train.colocate_fsdp_models keeps the reference model on the actor's GPUs: ref.num_nodes and "
            f"ref.num_gpus_per_node must equal the actor's ({layout[0]} and {layout[1]})"
        )

    # --- Batch sizing ---
    groups = gpus // parallel
    # The trainer checks this too, but only once every engine has loaded.
    if not train.dynamic_batch_enable and groups and train.batch_size % (train.micro_batch_size * groups):
        raise ValueError(
            f"{train.batch_size} samples a step do not divide over {groups} data-parallel groups of "
            f"{train.micro_batch_size} a microbatch; change rollout.batch_size or actor.num_nodes"
        )
    if rollout.n_samples_per_task * rollout.batch_size < groups:
        raise ValueError(f"A step's {rollout.n_samples_per_task * rollout.batch_size} samples cannot feed {groups} GPUs")

    # --- Algorithm ---
    if advantage.estimator in GROUP_ESTIMATORS and rollout.n_samples_per_task <= 1:
        raise ValueError(f"{advantage.estimator} compares the rollouts of a task: set rollout.n_samples_per_task > 1")
    if algo.dynamic_filtering_enable:
        if not algo.dynamic_filtering_range[0] < algo.dynamic_filtering_range[1]:
            raise ValueError("algo.dynamic_filtering_range must be [low, high] with low < high")
        if rollout.n_samples_per_task <= 1:
            raise ValueError("algo.dynamic_filtering_enable needs rollout.n_samples_per_task > 1")
    if kl.use_loss != (kl.estimator in ("k2", "k3")):
        wanted = "k2 or k3" if kl.use_loss else "k1"
        _remark(f"algo.kl.estimator {kl.estimator}: {wanted} is the usual choice here")

    # The policy loss refuses these too, but only once the engines and the model have loaded. unclipped_is
    # builds no policy loss.
    if actor.loss_mode != "unclipped_is":
        if actor.dual_clip is not None and not actor.dual_clip > 1.0:
            raise ValueError(f"actor.dual_clip ({actor.dual_clip}) must be above 1")
        if actor.loss_mode == "cispo" and not actor.eps_clip_low_high[1] >= 1.0:
            raise ValueError(
                f"cispo reads the high value of actor.eps_clip_low_high ({actor.eps_clip_low_high[1]}) as the "
                "ratio's ceiling: set it to 1 or more, for example [0.2, 1.2]"
            )
        if actor.dual_clip is not None and actor.loss_mode != "ppo":
            raise ValueError(
                f"actor.dual_clip is a bound of the ppo loss: leave it unset with actor.loss_mode {actor.loss_mode}"
            )
        if advantage.is_correction_level in ("seq", "geo") and advantage.is_correction_mode != "mask":
            raise ValueError(
                f"algo.advantage.is_correction_level {advantage.is_correction_level} drops whole sequences: set "
                "algo.advantage.is_correction_mode to mask"
            )

    corrected = advantage.is_correction_level != "off"
    if actor.loss_mode == "unclipped_is":
        if not actor.rollout_kl_gate >= 0 or not actor.token_kl_penalty >= 0:
            raise ValueError("unclipped_is needs actor.rollout_kl_gate and actor.token_kl_penalty >= 0")
        if advantage.estimator not in ("batch_mean", "dr_grpo"):
            raise ValueError("unclipped_is needs algo.advantage.estimator batch_mean or dr_grpo")
        if advantage.estimator == "batch_mean" and rollout.n_samples_per_task != 1:
            raise ValueError("batch_mean needs rollout.n_samples_per_task = 1")
        if train.steps_per_rollout != 1 or train.micro_batch_size != 1:
            raise ValueError("unclipped_is takes one full-batch update: train.steps_per_rollout = 1 and train.micro_batch_size = 1")
        if kl.init_coef != 0 or corrected or actor.dual_clip is not None:
            raise ValueError(
                "unclipped_is carries its own correction: set algo.kl.init_coef = 0 and leave "
                "algo.advantage.is_correction_level and actor.dual_clip unset"
            )
    elif advantage.estimator == "batch_mean":
        raise ValueError("batch_mean needs actor.loss_mode unclipped_is")
    elif not corrected:
        # A session can cross a weight update, and nothing marks which tokens the old weights sampled.
        if train.async_queue_size > 1 or train.partial_rollout_enable:
            raise ValueError(
                "train.async_queue_size > 1 and train.partial_rollout_enable train on tokens sampled before a "
                "weight update: set algo.advantage.is_correction_level to token, seq or geo"
            )
        _remark("rollouts may be off-policy; algo.advantage.is_correction_level corrects them")
    if (corrected or actor.loss_mode == "unclipped_is") and rollout.top_p < 1.0:
        # vLLM reports log-probs renormalized over the kept nucleus; training recomputes over the whole vocabulary.
        raise ValueError(f"rollout.top_p {rollout.top_p} biases the rollout log-probs the correction uses: set it to 1.0")
    if kl.init_coef > 0 and not kl.use_loss and advantage.estimator not in ("reinforce", "gae"):
        _remark(
            f"algo.kl.init_coef {kl.init_coef} loads a reference model whose KL trains nothing: without "
            f"algo.kl.use_loss only reinforce and gae apply it, and the estimator is {advantage.estimator}"
        )
