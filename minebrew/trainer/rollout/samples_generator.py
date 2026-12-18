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

import statistics
import time
from collections import defaultdict
from itertools import islice
from typing import Dict, List, Optional, Tuple

import ray
import torch
from ray.exceptions import ActorUnavailableError
from tqdm import tqdm

from minebrew.task import SessionStatus, TaskRequest, TaskResult
from minebrew.trainer.algorithm.experience import Experience
from minebrew.trainer.utils.logging_utils import init_logger
from minebrew.trainer.utils.vlm_utils import load_images, media_token_ids

logger = init_logger(__name__)


def call_gateways(gateways: list, method: str, attempts: int = 6, wait: float = 5.0) -> list:
    """Call a method that takes no argument on every gateway, and return what each gave, in order.

    Ray gives up on a call when it cannot reach the actor's node for a moment (``ActorUnavailableError``), and
    cannot say whether the call ran. A gateway that was not reached is asked again, up to ``attempts`` times,
    waiting ``wait`` seconds and then twice as long each time: about two and a half minutes in all. So the method
    must be one that only reads or sets a state, as ``pause``, ``resume`` and ``finished_sessions`` are.
    """
    calls = [getattr(gateway, method).remote() for gateway in gateways]
    try:
        return ray.get(calls)
    except ActorUnavailableError:
        pass
    results = [None] * len(gateways)
    for index, gateway in enumerate(gateways):
        call = calls[index]
        for attempt in range(attempts):
            try:
                results[index] = ray.get(call)
                break
            except ActorUnavailableError as unreached:
                if attempt == attempts - 1:
                    raise
                pause = wait * 2**attempt
                logger.warning("Gateway %d not reached for %s: again in %.0f s. %s", index, method, pause, unreached)
                time.sleep(pause)
                call = getattr(gateway, method).remote()
    return results


def _collect_tasks(task_stream, num_tasks: int):
    """Draw up to `num_tasks` tasks; the flag reports a stream that ran dry before filling the request."""
    tasks = list(islice(task_stream, num_tasks))
    return tasks, len(tasks) < num_tasks


def _sample_group_key(sample) -> str:
    """The task group a sample belongs to."""
    return sample.group_ids[0]


class SamplesGenerator:
    """Stream tasks through a persistent pool of rollout workers."""

    def __init__(
        self,
        strategy,
        task_dataloader,
        tokenizer,
        gateways,
    ):
        self.args = strategy.args
        self._train_max_len = strategy.args.data.train_max_len

        self.tokenizer = tokenizer
        # Sessions sent to each gateway and finished by it; their difference is what it is running.
        self.gateways = gateways
        self._sent = [0] * len(gateways)
        self._finished = [0] * len(gateways)

        self.task_dataloader = task_dataloader
        self.episode = 0
        self.num_episodes = strategy.args.train.num_episodes
        # The tasks still to send out; None once the last episode is dispatched. It is a generator, so it reads
        # what load_state_dict restores when the first task is drawn, not here.
        self._dataloader_iter = self._task_stream()

        # The groups that are running, and each one paired with its task.
        self._inflight_rollouts: List = []
        self._open_tasks: List = []
        # The samples of the groups that finished and await their batch, and the task of each such group.
        self._finished_samples: List[Experience] = []
        self._untrained_tasks: Dict = {}
        # The group each task was last sent out as.
        self._group_ids: Dict[int, str] = {}

        # Set by load_state_dict: the places in the dataset of the tasks a checkpoint left open, and the groups
        # they ran as where their saved sessions are reused.
        self._reopened: Tuple[int, ...] = ()
        self._reopened_groups: Dict[int, str] = {}
        # The group a reopened task goes on as, from the moment the task stream yields it until it is sent out.
        self._resumed_groups: Dict[int, str] = {}

    def _task_stream(self):
        """All remaining epochs as one stream, so the session pool keeps refilling across epoch ends.

        A resumed run starts with the tasks its checkpoint left open, unless it skips them.
        """
        reopened, self._reopened = self._reopened, ()
        for index in reopened:
            task = self.task_dataloader.dataset[index]
            if index in self._reopened_groups:
                self._resumed_groups[id(task)] = self._reopened_groups[index]
            yield task
        while self.episode < self.num_episodes:
            for batch in self.task_dataloader:
                yield from batch
            self.episode += 1

    def state_dict(self) -> Dict:
        """What a resumed run needs of the pool: the tasks that are open, and the group each was sent out as."""
        # Open: sent out, and neither dropped nor part of a batch handed to the trainer. The dataloader's cursor
        # is past them, so a resume that does not run them again skips them. Their places in the dataset are
        # saved, a few bytes each; saving the tasks themselves once made checkpoints 1000x larger.
        open_tasks = [task for _, task in self._open_tasks] + list(self._untrained_tasks.values())
        places = {id(task): index for index, task in enumerate(self.task_dataloader.dataset)}
        # A group's id names the folder its sessions are saved in. A resume that gives the task the same group
        # has the gateway run only the sessions the folder lacks.
        groups = self._group_ids
        return {
            "open_tasks": sorted(places[id(task)] for task in open_tasks if id(task) in places),
            "open_groups": {
                places[id(task)]: groups[id(task)] for task in open_tasks if id(task) in places and id(task) in groups
            },
        }

    def load_state_dict(self, state_dict: Optional[Dict]) -> None:
        """Take up the tasks a checkpoint left open, as ``ckpt.open_tasks`` says."""
        mode = self.args.ckpt.open_tasks
        if mode == "skip":
            return
        self._reopened = tuple((state_dict or {}).get("open_tasks") or ())
        self._reopened_groups = dict((state_dict or {}).get("open_groups") or {}) if mode == "reuse" else {}
        if self._reopened:
            logger.info(
                f"resume: {len(self._reopened)} open tasks run again, "
                f"{len(self._reopened_groups)} of them reusing their saved sessions"
            )

    @torch.no_grad()
    def generate_samples(self) -> Tuple[List[Experience], Dict[str, float], int, bool]:
        """Stream one training-sized batch out of a continuously-refilled rollout pool.

        Keeps `vllm_generate_batch_size` × `n_samples_per_task` sessions running at all
        times and returns as soon as `rollout.batch_size` task groups have *finished*: it
        does not wait for the slow tail of the dispatched batch. The unfinished
        rollouts (and any surplus finished groups) persist on the instance across
        calls, so vLLM never drains between training steps: generation of the next
        batch fully overlaps training of the current one.

        Multi-turn agents emit several step-samples per rollout, so we chunk by
        GROUP (= task): each returned batch holds `rollout.batch_size` tasks,
        each with its N rollouts × K_i step-samples. Safe with `partial_rollout`:
        a weight refit pauses/resumes the engines (see broadcast_to_vllm), so the
        in-flight rollouts survive it.
        """
        groups_per_batch = self.args.rollout.batch_size
        n_samples = self.args.rollout.n_samples_per_task
        # Capacity counts running sessions, not open groups: a group ends with its slowest session,
        # so counting groups left ~40% of the session budget idle behind stragglers.
        session_capacity = self.args.rollout.vllm_generate_batch_size * n_samples
        dynamic_filtering = self.args.algo.dynamic_filtering_enable

        def finished_group_count() -> int:
            return len({_sample_group_key(sample) for sample in self._finished_samples})

        tasks_dispatched = 0
        groups_accepted = 0
        groups_completed = 0
        drop_counts: Dict[str, int] = defaultdict(int)
        score_stats: Dict[str, float] = defaultdict(float)  # pre-DAPO-filter score stats
        progress = tqdm(
            total=groups_per_batch, initial=min(finished_group_count(), groups_per_batch), desc="Generate samples"
        )

        while finished_group_count() < groups_per_batch:
            # Refill whole task groups into the sessions that have finished. A gateway's count can only
            # trail the sessions it finished, so the pool may briefly run short but never over capacity.
            self._finished = call_gateways(self.gateways, "finished_sessions")
            free_slots = (session_capacity - sum(self._sent) + sum(self._finished)) // n_samples
            if free_slots > 0 and self._dataloader_iter is not None:
                tasks, dataloader_exhausted = _collect_tasks(self._dataloader_iter, free_slots)
                tasks_dispatched += len(tasks)
                rollouts = self._dispatch_rollouts(tasks)
                self._open_tasks.extend(zip(rollouts, tasks))
                self._inflight_rollouts.extend(rollouts)
                if dataloader_exhausted:
                    self._dataloader_iter = None
                    logger.info("Tasks of the last episode are all dispatched.")

            if not self._inflight_rollouts:
                break  # dataloader drained and pool empty: emit whatever finished

            # Take the first rollout to finish; the slow ones keep generating in vLLM. The timeout
            # re-checks running sessions, which free up long before their group finishes.
            ready, self._inflight_rollouts = ray.wait(self._inflight_rollouts, num_returns=1, timeout=10.0)
            for finished_rollout in ready:
                groups_completed += 1
                place = next(i for i, (rollout, _) in enumerate(self._open_tasks) if rollout == finished_rollout)
                task = self._open_tasks.pop(place)[1]
                # Dropped groups (filtered or all-unusable) come back empty; their
                # slot is refilled with a fresh task on the next iteration.
                group_samples = self._filter_group(finished_rollout, dynamic_filtering, drop_counts, score_stats)
                if group_samples:
                    self._finished_samples.extend(group_samples)
                    self._untrained_tasks[_sample_group_key(group_samples[0])] = task
                    groups_accepted += 1
                    progress.update(1)
        progress.close()

        # Observability: per-reason drop counts + (when filtering) the pass rate.
        rollout_metrics = {f"rollout/dropped/{reason}": float(n) for reason, n in drop_counts.items()}
        if drop_counts:
            rollout_metrics["rollout/dropped/total"] = float(sum(drop_counts.values()))
        if dynamic_filtering and groups_completed:
            rollout_metrics["dynamic_filtering_pass_rate"] = groups_accepted / groups_completed * 100
        # Include uniform groups here so filtering cannot hide an all-pass or all-fail run.
        if score_stats.get("score_n", 0) > 0:
            rollout_metrics["rollout/raw_reward"] = score_stats["score_sum"] / score_stats["score_n"]
        if score_stats.get("groups", 0) > 0:
            rollout_metrics["rollout/group_all_pass_rate"] = score_stats["all_pass"] / score_stats["groups"] * 100
            rollout_metrics["rollout/group_all_fail_rate"] = score_stats["all_fail"] / score_stats["groups"] * 100

        # Hand back exactly `groups_per_batch` finished groups; keep any surplus for the next call.
        selected_groups: set = set()
        batch_samples: List[Experience] = []
        leftover_samples: List[Experience] = []
        for sample in self._finished_samples:
            group_key = _sample_group_key(sample)
            if group_key in selected_groups or len(selected_groups) < groups_per_batch:
                selected_groups.add(group_key)
                batch_samples.append(sample)
            else:
                leftover_samples.append(sample)
        self._finished_samples = leftover_samples
        for group_key in selected_groups:
            self._untrained_tasks.pop(group_key, None)

        # Exhausted only once the last episode is dispatched AND nothing is buffered or in flight.
        exhausted = self._dataloader_iter is None and not self._finished_samples and not self._inflight_rollouts
        if exhausted and len(selected_groups) < groups_per_batch and self.args.train.steps_per_rollout:
            logger.info("Skipping final incomplete batch: %s of %s task groups", len(selected_groups), groups_per_batch)
            rollout_metrics["rollout/dropped/incomplete_batch"] = float(len(batch_samples))
            batch_samples = []

        # Session-level metrics count each rollout once and stay out of the training batches.
        turns_by_rollout = {}
        evaluation = defaultdict(dict)
        for sample in batch_samples:
            rollout_id = sample.rollout_ids[0]
            turns = sample.info.pop("session/turns", None)
            turns_by_rollout[rollout_id] = turns.item() if turns is not None else None
            for key in [key for key in sample.info if key.startswith("evaluation/")]:
                evaluation[key][rollout_id] = sample.info.pop(key).item()
        if turns_by_rollout and None not in turns_by_rollout.values():
            rollout_metrics["avg_turns"] = statistics.fmean(turns_by_rollout.values())
        for key, per_rollout in evaluation.items():
            name = "rollout/outcome_reward_mean" if key == "evaluation/outcome_reward" else f"rollout/{key}"
            rollout_metrics[name] = statistics.fmean(per_rollout.values())
        return batch_samples, rollout_metrics, tasks_dispatched, exhausted

    def _passes_dynamic_filter(self, rollout_samples) -> bool:
        """Whether a scored group is kept. One is dropped when its mean rollout reward lies outside the
        dynamic-filtering range, or when its rollouts all scored the same: against the group's own mean
        none of them has an advantage. A group of one rollout has nothing to be the same as.
        """
        scores = [s.scores[0].item() for s in rollout_samples]
        mean_score = sum(scores) / len(scores)
        min_score, max_score = self.args.algo.dynamic_filtering_range
        same = len(scores) > 1 and min(scores) == max(scores)
        if min_score < mean_score < max_score and not same:
            return True
        logger.info(
            f"Filtered out group: mean_score={mean_score:.2f}, range=({min_score:.2f}, {max_score:.2f}), "
            f"scores={[f'{s:.2f}' for s in scores]}"
        )
        return False

    def _filter_group(
        self,
        finished_rollout,
        dynamic_filtering: bool,
        drop_counts: Dict[str, int],
        score_stats: Dict[str, float],
    ) -> List[Experience]:
        """Return usable traces from a complete task group and count drops by reason."""
        group_samples: List[Experience] = []
        result = ray.get(finished_rollout)
        result = self._process_task_result(result, self.args.data.max_len)
        for experience, drop_reason in result:
            if experience is not None:
                group_samples.append(experience.offload())
            elif drop_reason is not None:
                drop_counts[drop_reason] += 1

        # Missing rollouts can leave DP ranks with different microbatch counts and hang collectives.
        if group_samples:
            expected = self.args.rollout.n_samples_per_task
            rollout_count = len({sample.rollout_ids[0] for sample in group_samples})
            if rollout_count < expected:
                drop_counts["incomplete_group"] += len(group_samples)
                return []

        if dynamic_filtering and group_samples:
            # Count each rollout once for filtering. Its last usable trace supplies the score.
            rollout_samples = {s.rollout_ids[0]: s for s in group_samples}.values()
            scored = [s.scores[0].item() for s in rollout_samples]
            min_score, max_score = self.args.algo.dynamic_filtering_range
            gmean = sum(scored) / len(scored)
            score_stats["score_sum"] += sum(scored)
            score_stats["score_n"] += len(scored)
            score_stats["groups"] += 1.0
            score_stats["all_pass"] += float(gmean >= max_score)
            score_stats["all_fail"] += float(gmean <= min_score)
            if not self._passes_dynamic_filter(rollout_samples):
                drop_counts["dynamic_filter"] += len(group_samples)
                return []
        return group_samples

    def _dispatch_rollouts(self, tasks: list) -> list:
        """Send each task group, whole, to the gateway running the fewest sessions."""
        n_samples = self.args.rollout.n_samples_per_task

        refs = []
        for task in tasks:
            # A task its checkpoint left open goes on as the group it was, so the gateway finds its sessions.
            resumed_group = self._resumed_groups.pop(id(task), None)
            request = TaskRequest.of(task, n_samples, self.args.rollout.session_timeout, task_id=resumed_group)
            self._group_ids[id(task)] = request.task_id
            gateway = min(range(len(self.gateways)), key=lambda index: self._sent[index] - self._finished[index])
            self._sent[gateway] += n_samples
            run_task = self.gateways[gateway].run_task
            refs.append(run_task.remote(request, reuse_saved=True) if resumed_group else run_task.remote(request))
        return refs

    def _process_task_result(self, task_result, max_length: int):
        """Materialize each trainable trace as an Experience."""
        task = TaskResult.model_validate(task_result)
        converted = []
        if not task.results:
            return [(None, "empty_task")]

        for session in task.results:
            if session.task_id != task.task_id:
                converted.append((None, "identity_mismatch"))
                continue

            evaluation = session.trajectory.metadata.get("evaluation", {})
            num_turns = sum(
                message.get("role") == "assistant"
                for trace in session.trajectory.traces
                for message in trace.response_messages
            )
            turns = torch.tensor([num_turns])
            for trace in session.trajectory.traces:
                if not trace.prompt_ids:
                    converted.append((None, "empty_prompt_tokens"))
                    continue

                full_sequence_ids = trace.prompt_ids + trace.response_ids
                full_token_mask = [0] * len(trace.prompt_ids) + trace.loss_mask
                full_token_logprobs = [0.0] * len(trace.prompt_ids) + (trace.response_logprobs or [])
                # Training-side truncation: a full-length trajectory is one indivisible microbatch, so
                # its backward can overflow GPU memory at long context on few CP ranks. train_max_len caps
                # the trainable length while the rollout itself still ran at the full --data.max_len budget.
                train_max_length = min(max_length, self._train_max_len or max_length)
                sequence_ids = full_sequence_ids[:train_max_length]
                token_mask = full_token_mask[:train_max_length]
                token_logprobs = full_token_logprobs[:train_max_length]

                known_media_ids = media_token_ids(self.tokenizer) if trace.media_paths else set()
                if trace.media_paths and len(full_sequence_ids) > max_length:
                    if not known_media_ids:
                        converted.append((None, "vlm_media_unresolved"))
                        continue
                    if any(token in known_media_ids for token in full_sequence_ids[max_length:]):
                        converted.append((None, "vlm_truncation"))
                        continue
                if not any(token_mask):
                    converted.append((None, "no_action_tokens"))
                    continue
                if trace.reward is None:
                    converted.append((None, "missing_reward"))
                    continue
                routed_experts = None
                if self.args.actor.routing_replay:
                    # One row a token. A builder that fills none, or a session that lost some, cannot be replayed.
                    if trace.routed_experts is None or len(trace.routed_experts) != len(full_sequence_ids):
                        converted.append((None, "no_routed_experts"))
                        continue
                    rows = torch.from_numpy(trace.routed_experts[:train_max_length])
                    routed_experts = rows.permute(1, 2, 0).contiguous().unsqueeze(0)

                # A trajectory with no image can still hold the placeholder token: the text a tool returned
                # spells it, or the model sampled it. The trainer has no pixels to put there and stops the run.
                if not trace.media_paths and not media_token_ids(self.tokenizer).isdisjoint(sequence_ids):
                    converted.append((None, "vlm_media_misaligned"))
                    continue

                mm_train_inputs = None
                image_tokens = 0
                if trace.media_paths:
                    pil_images = load_images(trace.media_paths)
                    image_processor = getattr(self.tokenizer, "image_processor", None)
                    if len(pil_images) != len(trace.media_paths):
                        converted.append((None, "vlm_media_unreadable"))
                        continue
                    if image_processor is None:
                        converted.append((None, "vlm_processor_missing"))
                        continue
                    try:
                        mm_train_inputs = dict(image_processor(images=pil_images, return_tensors="pt"))
                    except Exception:
                        logger.exception("Failed to build VLM training inputs from rollout media")
                        converted.append((None, "vlm_processing_failed"))
                        continue
                    image_tokens = sum(token in known_media_ids for token in sequence_ids)
                    if known_media_ids:
                        media_runs = sum(
                            token in known_media_ids and (index == 0 or sequence_ids[index - 1] not in known_media_ids)
                            for index, token in enumerate(sequence_ids)
                        )
                        if media_runs != len(trace.media_paths):
                            converted.append((None, "vlm_media_misaligned"))
                            continue
                        image_grid = mm_train_inputs.get("image_grid_thw")
                        if image_grid is not None:
                            image_grid = torch.as_tensor(image_grid).reshape(-1, 3).long()
                            merge_size = int(getattr(image_processor, "merge_size", 1) or 1)
                            expected_image_tokens = int((image_grid.prod(dim=-1) // merge_size**2).sum())
                            if image_tokens != expected_image_tokens:
                                converted.append((None, "vlm_media_misaligned"))
                                continue

                reward = float(trace.reward)
                info = {
                    "reward": torch.tensor([reward]),
                    "score": torch.tensor([reward]),
                    "response_clip_ratio": torch.tensor([len(sequence_ids) >= train_max_length]),
                    # Prompt plus every turn as rolled out, before the train-side --data.train_max_len cut.
                    "context_length": torch.tensor([len(full_sequence_ids)]),
                }
                if evaluation.get("outcome_reward") is not None:
                    info["evaluation/outcome_reward"] = torch.tensor([float(evaluation["outcome_reward"])])
                for name, value in evaluation.get("metrics", {}).items():
                    info[f"evaluation/{name}"] = torch.tensor([float(value)])
                # Every sample has the same fields. The trainer reduces each one across the DP ranks in a
                # collective of its own: a rank whose sample has a field the others lack waits for them forever.
                info["image_tokens"] = torch.tensor([image_tokens])
                for name, value in session.timing.model_dump().items():
                    info[f"session/{name}"] = torch.tensor([value])
                info["session/turns"] = turns
                # Fraction of trained rows that came from sessions which hit the session budget
                # (still graded on their final state unless --rollout.drop_timeouts), for the step metrics.
                info["session/timeout"] = torch.tensor([float(session.status == SessionStatus.TIMEOUT)])

                converted.append(
                    (
                        Experience(
                            sequences=torch.tensor([sequence_ids], dtype=torch.long),
                            attention_mask=torch.ones((1, len(sequence_ids)), dtype=torch.long),
                            action_mask=torch.tensor([token_mask[1:]], dtype=torch.bool),
                            rollout_log_probs=torch.tensor([token_logprobs[1:]]),
                            routed_experts=routed_experts,
                            prompts=[task.instruction],
                            mm_train_inputs=[mm_train_inputs],
                            group_ids=[task.task_id],
                            rollout_ids=[session.session_id],
                            rewards=torch.tensor([reward]),
                            scores=torch.tensor([reward]),
                            response_length=torch.tensor([sum(token_mask)]),
                            truncated=torch.tensor(
                                [trace.finish_reason == "length" or len(full_sequence_ids) > max_length]
                            ),
                            total_length=torch.tensor([len(sequence_ids)]),
                            info=info,
                        ),
                        None,
                    )
                )
            # A sandbox refused at INIT or an agent cut off from its gateway leaves no traces; count it, or it
            # shows up only as an incomplete group.
            if not session.trajectory.traces:
                converted.append((None, f"no_traces_{session.status.lower()}"))
        return converted
