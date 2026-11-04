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

import asyncio
import copy
import os
import statistics
import time
from typing import Dict, Tuple

import ray
import torch
from ray.util.queue import Queue
from tqdm import tqdm

import board
from molt.datasets import PromptDataset
from molt.datasets.utils import blending_datasets
from molt.trainer.algorithm.experience import balance_experiences
from molt.trainer.algorithm.kl_controller import AdaptiveKLController, FixedKLController
from molt.trainer.fsdp import FsdpStrategy
from molt.trainer.rollout.experience_maker import RemoteExperienceMaker, rollout_and_group_ids
from molt.trainer.rollout.samples_generator import SamplesGenerator
from molt.trainer.vllm.vllm_engine import batch_vllm_engine_call
from molt.trainer.workers.actor_group import RayActorGroup
from molt.utils.logging_utils import init_logger
from molt.utils.utils import get_tokenizer

logger = init_logger(__name__)


def prepare_datasets(strategy):
    args = strategy.args
    train_data = blending_datasets(
        args.data.prompt_dataset,
        args.data.prompt_probs,
        strategy,
        args.train.seed,
        max_count=args.data.max_samples,
        dataset_split=args.data.prompt_split,
    )
    train_data = train_data.select(range(min(args.data.max_samples, len(train_data))))
    prompts_dataset = PromptDataset(train_data, strategy)
    prompts_dataloader = strategy.setup_dataloader(
        prompts_dataset,
        batch_size=1,
        pin_memory=True,
        shuffle=True,
        collate_fn=prompts_dataset.collate_fn,
        num_workers=args.data.dataloader_num_workers,
    )

    if args.train.steps_per_rollout:
        # A fixed step count per rollout batch, however many samples multi-turn flattening
        # produces: the LR schedule counts rollout batches, not samples // train.batch_size.
        max_steps = (
            len(prompts_dataset) // args.rollout.batch_size * args.train.steps_per_rollout * args.train.num_episodes
        )
    else:
        max_steps = (
            len(prompts_dataset)
            * args.rollout.n_samples_per_prompt
            // args.train.batch_size
            * args.train.num_episodes
            * args.train.max_epochs
        )
    if getattr(args.train, "max_steps", None) is not None:
        if args.train.max_steps <= 0:
            raise ValueError("--train.max_steps must be positive")
        max_steps = min(max_steps, args.train.max_steps)
    return prompts_dataloader, max_steps


def _collect_rollout_rewards(rollout_samples):
    """Action-token mean within each rollout, then equal rollout weight within each prompt."""
    totals = {}
    groups = {}
    for sample in rollout_samples:
        if "reward" not in sample.info:
            continue
        rollout_ids, group_ids = rollout_and_group_ids(sample)
        rewards = sample.info["reward"].flatten().tolist()
        counts = sample.response_length.flatten().tolist()
        for rid, gid, reward, count in zip(rollout_ids, group_ids, rewards, counts, strict=True):
            if rid not in totals:
                totals[rid] = [0.0, 0.0]
                groups.setdefault(gid, []).append(rid)
            totals[rid][0] += reward * count
            totals[rid][1] += count
    means = {rid: total / count for rid, (total, count) in totals.items()}
    return (
        list(means.values()),
        [statistics.fmean(means[rid] for rid in group) for group in groups.values()],
    )


def _rollout_groups(rollout_samples):
    """The step's prompt groups for the board; each rollout names its Polar session file."""
    groups = {}
    for sample in rollout_samples:
        rollout_ids, group_ids = rollout_and_group_ids(sample)
        rewards, tokens = sample.info["reward"].tolist(), sample.response_length.tolist()
        for gid, rid, prompt, reward, n in zip(group_ids, rollout_ids, sample.prompts, rewards, tokens, strict=True):
            group = groups.setdefault(gid, {"task": gid, "prompt": prompt[:500], "rollouts": {}})
            group["rollouts"].setdefault(rid, {"session": rid, "reward": reward, "tokens": 0})["tokens"] += n
    return [{**group, "rollouts": list(group["rollouts"].values())} for group in groups.values()]


class BaseRLTrainer:
    """Training-side base class for non-critic policy RL."""

    def __init__(
        self,
        strategy: FsdpStrategy,
        actor_model_group: RayActorGroup,
        reference_model_group: RayActorGroup,
        vllm_engines,
        tokenizer,
        critic_model_group: RayActorGroup = None,
    ) -> None:
        self.strategy = strategy
        self.args = strategy.args

        self.actor_model_group = actor_model_group
        self.reference_model_group = reference_model_group
        self.critic_model_group = critic_model_group
        self.vllm_engines = vllm_engines

        # Critic warmup: freeze the actor's policy update for the first N optimizer
        # steps so the value model can fit the initial rollouts before its early,
        # high-variance advantages start moving the policy. The critic still trains
        # (and the actor buffer is still drained) while frozen. Only with a critic;
        # 0 disables.
        self.freezing_actor_steps = self.args.actor.freezing_steps if critic_model_group is not None else 0

        if self.args.algo.kl.target:
            self.kl_ctl = AdaptiveKLController(
                self.args.algo.kl.init_coef, self.args.algo.kl.target, self.args.algo.kl.horizon
            )
        else:
            self.kl_ctl = FixedKLController(self.args.algo.kl.init_coef)

        self.experience_maker = RemoteExperienceMaker(
            self.actor_model_group,
            self.reference_model_group,
            self.kl_ctl,
            self.strategy,
            tokenizer,
            critic_model_group=self.critic_model_group,
        )

        self.reward_history = []

    def train_step(self, rollout_samples, global_step: int) -> Tuple[Dict, int]:
        # `rollout_samples` are lazy Experiences: each sample's model inputs sit in the
        # generator actor's object store behind a handle.
        # The flow below is the ordinary single-controller RL step — balance, make experience, compute
        # advantages, push, optimize — and only the ranks that consume a sample fetch its heavy tensors
        # (Experience.reload()). So the controller works with light handles and a full image batch
        # never concentrates on one node; the transfer is transparent (Ray resolves each handle where
        # it is used).
        t0 = time.time()
        experiences = balance_experiences(rollout_samples, self.args)
        experiences = self.experience_maker.build_experiences(experiences)
        make_experience_time = time.time() - t0
        board.log_samples(self.args.board.dir, global_step + 1, _rollout_groups(rollout_samples))

        # Ground-truth rollout stats over the FULL generated set — from the lightweight fields present
        # on every rollout sample, and computed on `rollout_samples` (before balance_experiences drops
        # the trailing remainder), so num_samples and the means reflect everything we generated.
        per_rollout, per_group = _collect_rollout_rewards(rollout_samples)
        response_lengths = torch.cat([s.response_length for s in rollout_samples if s.response_length is not None])
        truncated = torch.cat([s.truncated for s in rollout_samples if s.truncated is not None])
        num_turn_rows = sum(s.info["reward"].numel() for s in rollout_samples if "reward" in s.info)
        rollout_stats = {
            "rollout/reward_mean": statistics.fmean(per_rollout) if per_rollout else 0.0,
            "rollout/reward_std": statistics.stdev(per_rollout) if len(per_rollout) > 1 else 0.0,
            # Prompt means of the training reward; the evaluator's own numbers come from the samples generator.
            "rollout/pass1": statistics.fmean(per_group) if per_group else 0.0,
            "rollout/num_rollouts": float(len(per_rollout)),
            "rollout/num_prompt_groups": float(len(per_group)),
            # Per turn rather than per rollout — these are per-generation quantities, and
            # num_samples counts the flattened rows that sized the training batch.
            "rollout/response_length_mean": response_lengths.float().mean().item(),
            "rollout/truncated_rate": truncated.float().mean().item(),
            "rollout/num_samples": float(num_turn_rows),
        }

        # Push the experiences to the actor shards (and the critic, which trains on the same batch
        # with values + returns) before optimization. Each rank fetches its samples' heavy tensors
        # from the generator actor via reload(), never through the controller.
        refs = self.actor_model_group.async_run_method_batch(method_name="append", experience=experiences)
        if self.critic_model_group is not None:
            refs += self.critic_model_group.async_run_method_batch(method_name="append", experience=experiences)
        ray.get(refs)

        # Perform policy optimization for the actor and gather metrics. During
        # critic warmup the actor is frozen — no policy update — while the value
        # model trains on the same rollouts.
        actor_frozen = global_step < self.freezing_actor_steps
        t0 = time.time()
        status = self.policy_train(train_actor=not actor_frozen)
        status["actor_frozen"] = float(actor_frozen)
        policy_train_time = time.time() - t0

        # Sync weights to vLLM (skipped while the actor is frozen: its weights are
        # unchanged, so the live vLLM copy is already current).
        t0 = time.time()
        # Reset per-step so a frozen/skipped broadcast reports 0 (not a stale
        # value); the TrainingActor.broadcast_to_vllm override sets these when
        # it runs (lock-wait vs actual transfer).
        self._broadcast_lock_wait_s = 0.0
        self._broadcast_transfer_s = 0.0
        if self.vllm_engines is not None and not actor_frozen:
            self.broadcast_to_vllm()
        broadcast_time = time.time() - t0

        # Log the KL coefficient applied to this step's loss (the value passed into
        # `fit`), captured before the update below mutates it. Without this, adaptive-KL
        # runs (--algo.kl.target set) surface the measured `kl` but not the coefficient
        # the AdaptiveKLController is driving in response — the feedback loop is invisible.
        status["kl_coef"] = self.kl_ctl.value

        # Refresh KL controller with the latest measurement (no-op for FixedKLController).
        if "kl" in status:
            self.kl_ctl.update(status["kl"], self.args.rollout.batch_size * self.args.rollout.n_samples_per_prompt)

        # Per-phase timing breakdown. timing/broadcast is the TOTAL; it splits into
        # broadcast_lock_wait (trainer blocked on the vllm_lock held by the overlapping
        # rollout generation — overlaps wall-clock, NOT a transfer cost) and
        # broadcast_transfer (the actual NCCL weight sync). Keep all three so the
        # total stays comparable while the lock-wait is no longer mistaken for transfer.
        status["timing/make_experience"] = make_experience_time
        status["timing/policy_train"] = policy_train_time
        status["timing/broadcast"] = broadcast_time
        status["timing/broadcast_lock_wait"] = self._broadcast_lock_wait_s
        status["timing/broadcast_transfer"] = self._broadcast_transfer_s

        # Merge rollout stats (ground-truth, pre-dynamic-batch)
        status.update(rollout_stats)
        return status, global_step + 1

    def policy_train(self, train_actor: bool = True) -> Dict:
        """Run one actor optimization step (then the critic) and return merged status.

        Sequential, not concurrent: colocated actor and critic share GPUs, so running
        both trainings at once would double resident memory. Disaggregated setups pay
        a small no-overlap cost here. ``train_actor=False`` (critic warmup) skips the
        policy update but still drains the actor replay buffer.
        """
        refs = self.actor_model_group.async_run_method(method_name="fit", kl_ctl=self.kl_ctl.value, train=train_actor)
        status: dict = {}
        for result in ray.get(refs):
            status.update(result)
        # Fail loudly when the vLLM-IS filter dropped every sequence: the policy
        # gradient is exactly zero and the run silently optimizes nothing. The
        # usual cause is rollout-vs-train forward mismatch.
        if status.get("is_filter_ratio", 0.0) >= 0.999:
            logger.warning(
                f"is_filter_ratio={status['is_filter_ratio']:.3f}: the vLLM importance-sampling filter dropped "
                f"(nearly) every sequence — zero policy gradient this step (vllm_kl={status.get('vllm_kl')}). "
                "Inspect model, tokenizer, sampling, and inference configuration."
            )
        if self.critic_model_group is not None:
            # Colocated actor and critic are separate processes sharing the same GPUs.
            # Release the actor's cached GPU blocks back to the driver before the critic
            # trains so the critic's activation / cuDNN-attn-workspace allocations have
            # headroom (the per-fit empty_cache does this too; this makes the release
            # deterministic at the actor->critic boundary).
            ray.get(self.actor_model_group.async_run_method(method_name="empty_cache"))
            critic_refs = self.critic_model_group.async_run_method(method_name="fit")
            for result in ray.get(critic_refs):
                status.update(result)
            ray.get(self.critic_model_group.async_run_method(method_name="empty_cache"))
        return status

    def broadcast_to_vllm(self) -> None:
        """Broadcast actor weights to vLLM engines."""
        ray.get(self.actor_model_group.async_run_method(method_name="broadcast_to_vllm"))

        # NOTE: We keep vLLM in weights-only state after weight sync.
        # KV cache will be woken up before generation in SamplesGenerator.

    def save_logs_and_checkpoints(self, global_step: int, logs_dict=None, client_states=None) -> None:
        board.log(self.args.board.dir, global_step, logs_dict or {})

        # save ckpt
        if global_step % self.args.ckpt.save_steps == 0:
            tag = f"global_step{global_step}"
            refs = self.actor_model_group.async_run_method(
                method_name="save_checkpoint", tag=tag, client_states=client_states or {}
            )
            if self.critic_model_group is not None:
                refs += self.critic_model_group.async_run_method(method_name="save_checkpoint", tag=tag)
            ray.get(refs)

    def load_checkpoint_states_or_default(self) -> Dict:
        ckpt_path = os.path.join(self.args.ckpt.path, "_actor")
        if self.args.ckpt.load_enable and os.path.exists(ckpt_path):
            checkpoint_states = ray.get(self.actor_model_group.async_run_method(method_name="get_checkpoint_states"))[
                0
            ]
            # Log scalars only; never f-string the whole dict (a legacy checkpoint
            # can carry a multi-MB sub-dict that would OOM the driver on resume).
            logger.info(
                "checkpoint_states: %s",
                {k: v for k, v in checkpoint_states.items() if not isinstance(v, (dict, list))},
            )
            self.reward_history = checkpoint_states.get("reward_history", [])
            return checkpoint_states
        return {
            "episode": 0,
            "global_step": 0,
            "total_consumed_prompts": 0,
            "data_loader_state_dict": {},
        }


@ray.remote(num_cpus=0)
class VLLMLock:
    """Cross-actor mutex for vLLM critical sections."""

    def __init__(self):
        self._lock = asyncio.Lock()

    async def acquire(self):
        await self._lock.acquire()

    async def release(self):
        self._lock.release()


@ray.remote
class GenerateSamplesActor:
    def __init__(
        self,
        pretrain,
        strategy,
        *,
        vllm_lock,
        rollout_queue,
        rollout_slots,
        polar_gateways,
        **generate_kwargs,
    ):
        # Only the TrainingActor touches vLLM engines directly for pause/refit/resume.
        self.args = strategy.args

        tokenizer = get_tokenizer(pretrain, None, "left", use_fast=not strategy.args.data.disable_fast_tokenizer)
        self.prompts_dataloader, self.max_steps = prepare_datasets(strategy)
        self.generate_kwargs = generate_kwargs

        self.samples_generator = SamplesGenerator(
            strategy=strategy,
            prompts_dataloader=self.prompts_dataloader,
            tokenizer=tokenizer,
            gateways=polar_gateways,
        )

        self.vllm_lock = vllm_lock
        self._partial_rollout = getattr(strategy.args.train, "partial_rollout_enable", False)
        self.rollout_queue = rollout_queue
        self.rollout_slots = rollout_slots

    def get_max_steps(self):
        return self.max_steps

    def load_dataloader_state_dict(self, state_dict, rollout_generator_state_dict=None):
        self.prompts_dataloader.load_state_dict(state_dict)
        self.samples_generator.load_state_dict(rollout_generator_state_dict)

    def fit(self, episode: int, total_consumed_prompts: int) -> None:
        for ep in range(episode, self.args.train.num_episodes):
            dataset_length = len(self.prompts_dataloader)
            pbar = tqdm(
                range(dataset_length),
                desc=f"Episode [{ep + 1}/{self.args.train.num_episodes}]",
                initial=total_consumed_prompts % max(dataset_length, 1),
            )
            while True:
                # Backpressure: the slot token carries the trainer's latest global_step. Time the block — in this async split, the generator stuck here
                # means the vLLM side is sitting IDLE waiting for the trainer to free a
                # slot (training slower than generation). This is the true vLLM-idle signal,
                # which the wall-clock generation_time alone cannot show.
                _slot_wait_t0 = time.time()
                global_step = self.rollout_slots.get(block=True)
                vllm_idle_wait = time.time() - _slot_wait_t0

                if self.args.train.rollout_replay_dir:
                    # Debug: replay dumped rollout batches (train-only) to iterate on the
                    # training/refit path without regenerating. When the dumps run out, report
                    # exhaustion so the normal end-of-data path (below) stops the run cleanly.
                    replay_path = os.path.join(self.args.train.rollout_replay_dir, f"rollout_step{global_step}.pt")
                    rollout_metrics, prompts_consumed, generation_time = {}, 0, 0.0
                    is_exhausted = not os.path.exists(replay_path)
                    rollout_samples = None if is_exhausted else torch.load(replay_path, weights_only=False)
                    logger.info(
                        f"[rollout_replay] exhausted at {replay_path}"
                        if is_exhausted
                        else f"[rollout_replay] loaded {len(rollout_samples)} samples from {replay_path}"
                    )
                else:
                    if not self._partial_rollout:
                        ray.get(self.vllm_lock.acquire.remote())
                    try:
                        t0 = time.time()
                        rollout_samples, rollout_metrics, prompts_consumed, is_exhausted = (
                            self.samples_generator.generate_samples(**self.generate_kwargs)
                        )
                        generation_time = time.time() - t0
                        total_consumed_prompts += prompts_consumed
                    finally:
                        if not self._partial_rollout:
                            ray.get(self.vllm_lock.release.remote())
                    if self.args.train.rollout_dump_dir and rollout_samples:
                        os.makedirs(self.args.train.rollout_dump_dir, exist_ok=True)
                        dump_path = os.path.join(self.args.train.rollout_dump_dir, f"rollout_step{global_step}.pt")
                        local_samples = [copy.copy(sample).reload() for sample in rollout_samples]
                        torch.save(local_samples, dump_path)
                        logger.info(f"[rollout_dump] wrote {len(rollout_samples)} samples to {dump_path}")

                if rollout_samples:
                    client_states = {
                        "episode": ep,
                        "total_consumed_prompts": total_consumed_prompts,
                        "data_loader_state_dict": self.prompts_dataloader.state_dict(),
                        "rollout_generator_state_dict": self.samples_generator.state_dict(),
                    }
                    self.rollout_queue.put(
                        (rollout_samples, client_states, rollout_metrics, generation_time, vllm_idle_wait),
                        block=True,
                    )
                    if prompts_consumed:
                        pbar.update(prompts_consumed)
                else:
                    # Nothing enqueued => trainer will never consume this slot.
                    self.rollout_slots.put(global_step, block=True)

                if is_exhausted:
                    break

            pbar.close()

        self.rollout_queue.put("done", block=True)


@ray.remote
class TrainingActor(BaseRLTrainer):
    def __init__(
        self,
        pretrain,
        strategy,
        actor_model_group,
        reference_model_group,
        vllm_engines,
        *,
        vllm_lock,
        rollout_queue,
        rollout_slots,
        max_steps,
        polar_gateways,
        critic_model_group=None,
    ):
        tokenizer = get_tokenizer(pretrain, None, "left", use_fast=not strategy.args.data.disable_fast_tokenizer)

        super().__init__(
            strategy,
            actor_model_group,
            reference_model_group,
            vllm_engines,
            tokenizer,
            critic_model_group=critic_model_group,
        )

        self.vllm_lock = vllm_lock
        self._prefix_caching_enabled = getattr(strategy.args.vllm, "enable_prefix_caching", False)
        self.polar_gateways = polar_gateways
        self.rollout_queue = rollout_queue
        self.rollout_slots = rollout_slots
        self.max_steps = max_steps

    def fit(self, global_step: int = 0) -> None:
        step_start_time = time.time()
        self._latest_client_states = {}
        while True:
            # Time the block — in this async split, the trainer stuck here means the
            # actor side is sitting IDLE waiting for a rollout to be produced
            # (generation is the bottleneck). True actor-idle signal.
            _queue_wait_t0 = time.time()
            payload = self.rollout_queue.get(block=True)
            actor_idle_wait = time.time() - _queue_wait_t0
            if payload == "done":
                break

            # Async prefetch may enqueue beyond the scheduler's step count; drain it without optimizing.
            if global_step >= self.max_steps:
                self.rollout_slots.put(global_step, block=True)
                continue

            rollout_samples, client_states, rollout_metrics, generation_time, vllm_idle_wait = payload

            # Batch consumed => free one token to allow generator to produce next batch.
            self.rollout_slots.put(global_step, block=True)

            status, global_step = self.train_step(rollout_samples, global_step)
            status["timing/generation"] = generation_time
            # Async idle accounting (the real "which side is wasted" signal): in the split
            # actor/vLLM topology these directly attribute the idle the reaper sees.
            #   vllm_idle_wait  = generator blocked for a train slot  -> vLLM GPUs idle
            #   actor_idle_wait = trainer blocked for a rollout       -> actor GPUs idle
            # gen<<train => vllm_idle_wait large (vLLM wasted).
            status["timing/vllm_idle_wait"] = vllm_idle_wait
            status["timing/actor_idle_wait"] = actor_idle_wait
            status["timing/step_total"] = time.time() - step_start_time
            step_start_time = time.time()

            # rollout/dropped/<reason> counts + dynamic_filtering_pass_rate (when enabled).
            status.update(rollout_metrics)
            self.reward_history = (self.reward_history + [status["rollout/reward_mean"]])[-8:]
            if global_step >= 12 and len(self.reward_history) == 8:
                status["rollout/reward_ma8"] = statistics.fmean(self.reward_history)

            logger.info(f"Global step {global_step}: {status}")

            client_states.update({"global_step": global_step})
            client_states["reward_history"] = self.reward_history
            self._latest_client_states = client_states
            self.save_logs_and_checkpoints(global_step, status, client_states)
            if global_step >= self.max_steps:
                break

        if self._latest_client_states and global_step % self.args.ckpt.save_steps != 0:
            refs = []
            for group in (self.actor_model_group, self.critic_model_group):
                if group is None:
                    continue
                refs += group.async_run_method(
                    method_name="save_checkpoint", tag=f"global_step{global_step}",
                    client_states=self._latest_client_states,
                )
            ray.get(refs)

    def broadcast_to_vllm(self):
        # Keep new generation calls out while existing requests are paused and
        # refitted. Report lock wait separately from the weight transfer. The lock
        # release sits in finally so a failed refit (NCCL errors do happen mid-run)
        # crashes cleanly instead of leaving vllm_lock held, which would silently
        # hang the trainer and the generator (both acquire it).
        _t0 = time.time()
        ray.get(self.vllm_lock.acquire.remote())
        self._broadcast_lock_wait_s = time.time() - _t0
        _t0 = time.time()
        engines_paused = False
        try:
            # Freeze the engines first (vLLM mode="keep": in-flight requests keep their blocks and
            # sit in the scheduler), then stop the gateways from forwarding new turns. The gateways
            # do not wait for their in-flight completions: those requests are frozen in the engine,
            # and reset_prefix_cache(reset_running_requests) below re-prefills them under the new
            # weights on resume. Draining instead let every in-flight turn (up to max_new_tokens)
            # run to its end while no new turn could start, idling the engines for minutes per push.
            batch_vllm_engine_call(self.vllm_engines, "pause_generation")
            engines_paused = True
            ray.get([gateway.pause.remote() for gateway in self.polar_gateways])
            super().broadcast_to_vllm()
            if self._prefix_caching_enabled:
                batch_vllm_engine_call(self.vllm_engines, "reset_prefix_cache")
        finally:
            try:
                if engines_paused:
                    batch_vllm_engine_call(self.vllm_engines, "resume_generation")
            finally:
                try:
                    ray.get([gateway.resume.remote() for gateway in self.polar_gateways])
                finally:
                    ray.get(self.vllm_lock.release.remote())
                    self._broadcast_transfer_s = time.time() - _t0


@ray.remote
class RLTrainer:
    """Async-only RL controller."""

    def __init__(
        self,
        pretrain: str,
        strategy: FsdpStrategy,
        actor_model_group: RayActorGroup,
        reference_model_group: RayActorGroup,
        vllm_engines,
        critic_model_group: RayActorGroup = None,
        polar_gateways=None,
        **generate_kwargs,
    ) -> None:
        if strategy.args.ckpt.save_steps == -1:
            strategy.args.ckpt.save_steps = float("inf")

        queue_size = getattr(strategy.args.train, "async_queue_size", 1)
        if queue_size <= 0:
            raise ValueError(f"async_queue_size must be positive, got {queue_size}")
        logger.info(f"async_queue_size={queue_size}")

        self.rollout_queue = Queue(maxsize=queue_size)
        self.rollout_slots = Queue(maxsize=queue_size)
        for _ in range(queue_size):
            self.rollout_slots.put(0, block=True)

        vllm_lock = VLLMLock.remote()

        self.generator_actor = GenerateSamplesActor.remote(
            pretrain=pretrain,
            strategy=strategy,
            vllm_lock=vllm_lock,
            rollout_queue=self.rollout_queue,
            rollout_slots=self.rollout_slots,
            polar_gateways=polar_gateways,
            **generate_kwargs,
        )
        max_steps = ray.get(self.generator_actor.get_max_steps.remote())
        self.max_steps = max_steps

        self.trainer_actor = TrainingActor.remote(
            pretrain=pretrain,
            strategy=strategy,
            actor_model_group=actor_model_group,
            reference_model_group=reference_model_group,
            vllm_engines=vllm_engines,
            vllm_lock=vllm_lock,
            rollout_queue=self.rollout_queue,
            rollout_slots=self.rollout_slots,
            max_steps=max_steps,
            polar_gateways=polar_gateways,
            critic_model_group=critic_model_group,
        )

    def fit(self) -> None:
        checkpoint_states = ray.get(self.trainer_actor.load_checkpoint_states_or_default.remote())

        # .get with defaults: an interrupted save can leave model/ without extra_state.pt, so
        # load_ckpt returns states={} (weights load, scalars empty) — resume at 0, not KeyError.
        start_episode = checkpoint_states.get("episode", 0)
        global_step = checkpoint_states.get("global_step", 0)
        total_consumed_prompts = checkpoint_states.get("total_consumed_prompts", 0)
        if global_step >= self.max_steps:
            ray.get(self.trainer_actor.broadcast_to_vllm.remote())
            return
        if global_step > 0:
            ray.get(
                [
                    self.generator_actor.load_dataloader_state_dict.remote(
                        checkpoint_states["data_loader_state_dict"],
                        checkpoint_states.get("rollout_generator_state_dict"),
                    ),
                    self.trainer_actor.broadcast_to_vllm.remote(),
                ]
            )

        generator = self.generator_actor.fit.remote(episode=start_episode, total_consumed_prompts=total_consumed_prompts)
        trainer = self.trainer_actor.fit.remote(global_step=global_step)
        finished, _ = ray.wait([generator, trainer], num_returns=1)
        ray.get(finished)
        if generator in finished:
            ray.get(trainer)
        else:
            # The update limit can finish before the prefetched sessions. Their tensors
            # are no longer needed once training and checkpointing have completed.
            ray.kill(self.generator_actor)

    def get_max_steps(self):
        return ray.get(self.generator_actor.get_max_steps.remote())
