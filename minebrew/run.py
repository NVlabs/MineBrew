# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Adapted from OpenRLHF (https://github.com/OpenRLHF/OpenRLHF),
# Copyright (c) OpenRLHF contributors, licensed under the Apache License, Version 2.0.

"""One run: the board, the rollout engines, the gateways and the trainer, started for a ``Config``."""

import atexit
import os
import signal
import uuid
from collections import Counter
from itertools import chain, cycle, islice
from pathlib import Path
from statistics import fmean

from minebrew.config import ENV, Config, redacted
from minebrew.config.check import training_gpus

# Read by libraries inside Ray workers: caches, credentials, NCCL and vLLM tuning. A cluster started before the
# run, on other nodes, inherits nothing from this shell, so what is set here is handed over by name.
FORWARDED = (
    "CUDA_CACHE_PATH",
    "E2B_API_KEY",  # AgentENV sandboxes are created from the gateways
    "E2B_API_URL",
    "E2B_SANDBOX_URL",
    "FLASHINFER_CUBIN_DIR",
    "FLASHINFER_WORKSPACE_BASE",
    "FLASHINFER_WORKSPACE_DIR",
    "HF_HOME",
    "HF_HUB_CACHE",
    "HF_TOKEN",
    "HUGGINGFACE_HUB_CACHE",
    "NCCL_CUMEM_ENABLE",
    "NCCL_DEBUG",
    "NCCL_IB_DISABLE",
    "NCCL_MNNVL_ENABLE",
    "NCCL_NVLS_ENABLE",
    "NCCL_P2P_DISABLE",
    "NCCL_SHM_DISABLE",
    "NCCL_SOCKET_IFNAME",
    "PYTORCH_CUDA_ALLOC_CONF",
    "RAY_ENABLE_ZERO_COPY_TORCH_TENSORS",
    "TORCHINDUCTOR_CACHE_DIR",
    "TORCH_COMPILE_DISABLE",
    "TRANSFORMERS_CACHE",
    "TRITON_CACHE_DIR",
    "VLLM_ALLREDUCE_USE_SYMM_MEM",
    "VLLM_CACHE_ROOT",
    "VLLM_USE_NCCL_SYMM_MEM",
)


def worker_env(cfg: Config) -> dict[str, str]:
    """The environment every Ray worker gets: the run's defaults, ``[env]``, and the shell's own settings by name."""
    env = {"NCCL_DEBUG": "WARN", "RAY_ENABLE_ZERO_COPY_TORCH_TENSORS": "1", **ENV, **cfg.env}
    names = (*env, *FORWARDED, *cfg.rollout.forward_env)
    return {**env, **{name: os.environ[name] for name in names if os.environ.get(name)}}


def same_package():
    """What every Ray worker runs when it starts, so that it loads the minebrew the driver loaded.

    When a worker's first task arrives, Ray puts the driver's working directory first on its ``sys.path``. A run
    started in a checkout would then load the checkout in its workers and the installed package in the driver.
    The package is imported here, before that, from the folder the driver has it in.
    """
    root = str(Path(__file__).parents[1])

    def load():  # nested, so Ray sends the function itself: a worker cannot import it from minebrew yet
        import importlib
        import sys

        sys.path.insert(0, root)
        importlib.import_module("minebrew")

    return load


def gpus_needed(cfg: Config) -> tuple[int, int]:
    """GPUs the rollout engines take, and GPUs the trained models take."""
    vllm = cfg.vllm
    engines = vllm.num_engines * vllm.tensor_parallel_size * vllm.pipeline_parallel_size * vllm.data_parallel_size
    return engines, training_gpus(cfg)


def roll_out(tasks, gateways, *, num_samples: int, in_flight: int, session_timeout: float) -> None:
    """Run every task, `in_flight` at a time, then print how the sessions ended.

    The gateways save the sessions; nothing is trained. The reward printed is the mean ``outcome_reward`` of the
    graded sessions, the number each session file holds. A rollout that is stopped or fails prints the line for
    the sessions that came back.
    """
    import ray
    from tqdm import tqdm

    from minebrew.task import TaskRequest
    from minebrew.trainer.rollout.samples_generator import call_metrics

    requests = zip(cycle(gateways), (TaskRequest.of(task, num_samples, session_timeout) for task in tasks))
    running, ends, calls, rewards = [], Counter(), Counter(), []
    try:
        with tqdm(total=len(tasks), desc="Tasks") as progress:
            while True:
                free = in_flight - len(running)
                running += [gateway.run_task.remote(request) for gateway, request in islice(requests, free)]
                if not running:
                    break
                finished, running = ray.wait(running, num_returns=1)
                # A gateway that failed ends the run here, as it would end training.
                for session in chain.from_iterable(ray.get(finished)):
                    ends[str(session.status)] += 1
                    calls.update(session.calls)
                    if session.reward is not None:
                        rewards.append(session.reward)
                progress.update(len(finished))
    finally:
        if ends:
            counts = ", ".join(f"{count} {status}" for status, count in sorted(ends.items()))
            graded = (
                f"Mean reward {fmean(rewards):.3f} over the {len(rewards)} graded" if rewards else "None was graded"
            )
            print(f"[rollout] {sum(ends.values())} sessions: {counts}. {graded}.", flush=True)
        if metrics := call_metrics(calls):
            dropped, drifted = metrics["rollout/calls_dropped_rate"], metrics["rollout/calls_drifted_rate"]
            print(f"[rollout] {calls['completions_total']} model calls: {dropped:.2%} left out of the traces, "
                  f"{drifted:.2%} of the rest answered over other tokens than their trace holds.", flush=True)


def run(cfg: Config) -> None:
    import ray
    from ray.util.placement_group import placement_group

    from minebrew import board
    from minebrew.engine.vllm_engine import create_vllm_engines
    from minebrew.gateway.actor import GatewayActor
    from minebrew.trainer.algorithm.experience import get_model_parallel_size
    from minebrew.trainer.gpu_monitor import monitor_gpus
    from minebrew.trainer.rollout.samples import SampleMaker
    from minebrew.trainer.utils import get_strategy
    from minebrew.trainer.workers.actor_group import RayActorGroup, ReferenceModelActor
    from minebrew.trainer.workers.policy_actor import PolicyModelActor

    if not ray.is_initialized():
        ray.init(runtime_env={"env_vars": worker_env(cfg), "worker_process_setup_hook": same_package()})
        # Ray's core worker answers SIGTERM (a plain kill) by printing a stack trace and aborting the driver three
        # seconds later, before close_gateways has removed the sandboxes. Taken back here, SIGTERM ends the run
        # as Ctrl-C does. A sender that kills soon after (docker stop, Slurm) may still cut the clean-up short.
        signal.signal(signal.SIGTERM, signal.default_int_handler)

    # A run that asks for more GPUs than the cluster has would wait for them forever, after the engines loaded.
    engine_gpus, model_gpus = gpus_needed(cfg)
    cluster_gpus = int(ray.cluster_resources().get("GPU", 0))
    if cluster_gpus and engine_gpus + model_gpus > cluster_gpus:
        raise SystemExit(
            f"This run needs {engine_gpus + model_gpus} GPUs and the cluster has {cluster_gpus}: {engine_gpus} for "
            f"{cfg.vllm.num_engines} rollout engines and {model_gpus} for training. Lower vllm.num_engines or "
            f"actor.num_gpus_per_node, or add nodes."
        )

    # The board is up before the models load. Actors on any node write to the absolute run directory.
    rollouts = Path(cfg.rollout.save_dir).resolve()
    shown = redacted(cfg.model_dump(), hide_env=True)
    cfg.board.dir = str(board.init(cfg.board.dir, kind="rl", config=shown, rollouts=rollouts))
    root = cfg.board.root or str(Path(cfg.board.dir).parent)
    print(f"[board] {board.serve([root, cfg.board.dir], port=cfg.board.port)} <- {root}", flush=True)

    strategy = get_strategy(cfg)

    # The engines come before the trained models. vLLM's mp backend asks Ray for whole-node bundles; one-GPU
    # bundles spread first would fragment every node and leave the engines' placement group pending forever.
    # data.max_len is the whole context, prompt plus generation, so it is the engines' max_model_len.
    max_len = cfg.data.max_len
    vllm_engines = create_vllm_engines(
        cfg.vllm.num_engines,
        cfg.vllm.tensor_parallel_size,
        cfg.actor.model_name_or_path,
        cfg.train.seed,
        max_len,
        cfg.vllm.gpu_memory_utilization,
        "processed_logprobs"
        if cfg.algo.advantage.is_correction_level != "off" or cfg.actor.loss_mode == "unclipped_is"
        else None,
        max_images_per_prompt=cfg.data.max_images_per_prompt,
        distributed_executor_backend=cfg.vllm.distributed_executor_backend,
        enable_prefix_caching=cfg.vllm.enable_prefix_caching,
        dtype=cfg.vllm.dtype,
        mtp_num_speculative_tokens=cfg.vllm.mtp_num_speculative_tokens,
        pipeline_parallel_size=cfg.vllm.pipeline_parallel_size,
        data_parallel_size=cfg.vllm.data_parallel_size,
        engine_args={
            **({"language_model_only": True} if cfg.actor.language_model_only else {}),
            **({"enable_return_routed_experts": True} if cfg.actor.routing_replay else {}),
            **cfg.vllm.args,
        },
    )

    # Each engine serves its own OpenAI API; the gateways place every session on one of them.
    # Weight sync still goes straight to the engine workers.
    engine_urls = ray.get(
        [
            engine.serve_openai.remote(
                tool_call_parser=cfg.vllm.tool_call_parser,
                reasoning_parser=cfg.vllm.reasoning_parser,
            )
            for engine in vllm_engines
        ]
    )

    # Containers carry this id (Docker label minebrew.run, Apptainer instance name), so a killed run's
    # leftovers can be listed and removed by hand; two runs may share a host.
    run_id = uuid.uuid4().hex[:8]
    make_samples = None if cfg.rollout.only else SampleMaker(
        cfg.actor.model_name_or_path,
        max_len=max_len,
        train_max_len=cfg.data.train_max_len,
        routing_replay=cfg.actor.routing_replay,
        language_model_only=cfg.actor.language_model_only,
        use_fast_tokenizer=not cfg.data.disable_fast_tokenizer,
    )
    gateways = []

    def close_gateways():
        closing = [gateway.close.remote() for gateway in gateways]
        gateways.clear()
        if closing:
            print(f"[rollout] run {run_id}: closing {len(closing)} gateway(s) and their sandboxes", flush=True)
            # Waits for every gateway; a dead one must not keep the others from tearing down, nor a hung one the exit.
            _, stuck = ray.wait(closing, num_returns=len(closing), timeout=300)
            if stuck:
                print(f"[rollout] run {run_id}: {len(stuck)} gateway(s) did not close in 300s", flush=True)

    atexit.register(close_gateways)
    gateway_actor = ray.remote(num_cpus=1, max_concurrency=1000)(GatewayActor)
    try:
        for index in range(cfg.rollout.gateway_count):
            gateways.append(
                gateway_actor.options(scheduling_strategy="SPREAD").remote(
                    engine_urls=engine_urls,
                    model_served="policy",
                    max_tokens=cfg.rollout.max_new_tokens,
                    max_total_tokens=max_len,
                    temperature=cfg.rollout.temperature,
                    top_p=cfg.rollout.top_p,
                    routing_replay=cfg.actor.routing_replay,
                    reads_images=not cfg.actor.language_model_only,
                    init_workers=cfg.rollout.gateway_init_workers,
                    run_workers=cfg.rollout.gateway_concurrency,
                    postrun_workers=cfg.rollout.gateway_postrun_workers,
                    postrun_grace=cfg.rollout.postrun_grace,
                    drop_timeouts=cfg.rollout.drop_timeouts,
                    save_dir=str(rollouts),
                    session_dir=cfg.rollout.session_dir or str(rollouts / "sessions"),
                    keep_sessions=cfg.debug.keep_sessions,
                    make_samples=make_samples,
                    keep_routes=cfg.actor.routing_replay and cfg.ckpt.open_tasks == "reuse",
                    run_id=run_id,
                    advertise_host=cfg.rollout.gateway_advertise_host,
                    port=cfg.rollout.gateway_port + index if cfg.rollout.gateway_port else 0,
                )
            )
        gateway_urls = ray.get([gateway.start.remote() for gateway in gateways])
    except Exception:
        close_gateways()
        raise
    print(f"[rollout] run {run_id}: gateways at {', '.join(gateway_urls)}", flush=True)

    if cfg.rollout.only:
        from minebrew.datasets import read_jsonl
        from minebrew.gateway.saved import SavedRollouts

        # A rerun, or a run pointed at another run's sessions, leaves the tasks that already have one alone.
        saved = SavedRollouts(rollouts)
        dataset = read_jsonl(cfg.data.task_dataset, cfg.data.max_samples)
        tasks = [task for task in dataset if task not in saved]
        print(f"[rollout] {len(tasks)} tasks to run; {len(dataset) - len(tasks)} already have sessions", flush=True)
        monitor_gpus(cfg.board.dir, (), vllm_engines)
        try:
            roll_out(
                tasks,
                gateways,
                num_samples=cfg.rollout.n_samples_per_task,
                in_flight=cfg.rollout.vllm_generate_batch_size,
                session_timeout=cfg.rollout.session_timeout,
            )
        finally:
            close_gateways()
        return

    from minebrew.trainer.rl_trainer import RLTrainer

    # init actor / reference / critic models
    # Colocating only affects FSDP models (actor + reference + critic); they
    # time-slice one shared placement group sized to the actor. vLLM rollout
    # engines keep their own placement group.
    pg = None
    has_ref = cfg.algo.kl.init_coef > 0
    has_critic = cfg.algo.advantage.estimator == "gae"
    colocate_fsdp_models = cfg.train.colocate_fsdp_models and (has_ref or has_critic)

    if colocate_fsdp_models:
        bundles = [{"GPU": 1, "CPU": 1} for _ in range(cfg.actor.num_nodes * cfg.actor.num_gpus_per_node)]
        pg = placement_group(bundles, strategy="PACK")
        ray.get(pg.ready())

    fsdp_mp_size = get_model_parallel_size(cfg)

    actor_model = RayActorGroup(
        cfg.actor.num_nodes,
        cfg.actor.num_gpus_per_node,
        PolicyModelActor,
        pg=pg,
        num_gpus_per_actor=0.2 if pg else 1,
        duplicate_actors=fsdp_mp_size,
    )

    if has_ref:
        ref_model = RayActorGroup(
            cfg.ref.num_nodes,
            cfg.ref.num_gpus_per_node,
            ReferenceModelActor,
            pg=pg,
            num_gpus_per_actor=0.2 if pg else 1,
            duplicate_actors=fsdp_mp_size,
        )
    else:
        ref_model = None

    # PPO critic: its own group, colocated on the actor's GPUs via the shared
    # placement group (same world size / mesh as the actor). Only for gae.
    if has_critic:
        from minebrew.trainer.workers.critic_actor import CriticModelActor

        critic_model = RayActorGroup(
            cfg.actor.num_nodes,
            cfg.actor.num_gpus_per_node,
            CriticModelActor,
            pg=pg,
            num_gpus_per_actor=0.2 if pg else 1,
            duplicate_actors=fsdp_mp_size,
        )
    else:
        critic_model = None

    # init RL trainer (single controller)
    policy_trainer = RLTrainer.remote(
        strategy,
        actor_model,
        ref_model,
        vllm_engines,
        critic_model_group=critic_model,
        gateways=gateways,
    )

    # training update steps
    max_steps = ray.get(policy_trainer.get_max_steps.remote())
    # The actor's LR scheduler must be sized to the optimizer steps it ACTUALLY takes.
    # With a PPO critic, the actor is frozen for the first `freezing_steps` (critic
    # warmup) and never advances its scheduler then, so sizing it to the full
    # `max_steps` would shift its warmup/decay and never reach min_lr. The critic
    # trains every step, so it keeps the full `max_steps`.
    actor_max_steps = max(1, max_steps - (cfg.actor.freezing_steps if has_critic else 0))

    # init actor/reference models
    refs = []
    refs.extend(
        actor_model.async_init_model_from_pretrained(
            strategy, cfg.actor.model_name_or_path, actor_max_steps, vllm_engines
        )
    )
    if ref_model is not None:
        ref_path = cfg.ref.model_name_or_path or cfg.actor.model_name_or_path
        refs.extend(ref_model.async_init_model_from_pretrained(strategy, ref_path))
    if critic_model is not None:
        refs.extend(critic_model.async_init_model_from_pretrained(strategy, cfg.actor.model_name_or_path, max_steps))
    ray.get(refs)
    monitor_gpus(cfg.board.dir, (actor_model, ref_model, critic_model), vllm_engines)

    try:
        ray.get(policy_trainer.fit.remote())
        if not cfg.ckpt.disable_final_save:
            ray.get(actor_model.async_export_hf_model())
    finally:
        close_gateways()
