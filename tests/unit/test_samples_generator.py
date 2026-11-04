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

import json
import sys
import types
from collections import defaultdict
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import torch
from PIL import Image

if "ray" not in sys.modules:
    fake_ray = types.ModuleType("ray")

    def remote(*args, **kwargs):
        if args and len(args) == 1 and callable(args[0]) and not kwargs:
            return args[0]

        def decorator(obj):
            return obj

        return decorator

    fake_ray.remote = remote
    fake_ray.put = MagicMock()
    fake_ray.get = MagicMock()
    fake_ray.wait = MagicMock()
    fake_ray.cancel = MagicMock()
    fake_util = types.ModuleType("ray.util")
    fake_placement_group = types.ModuleType("ray.util.placement_group")
    fake_placement_group.PlacementGroup = type("PlacementGroup", (), {})
    fake_placement_group.placement_group = MagicMock()
    fake_util.placement_group = fake_placement_group
    fake_scheduling = types.ModuleType("ray.util.scheduling_strategies")
    fake_scheduling.PlacementGroupSchedulingStrategy = type("PlacementGroupSchedulingStrategy", (), {})
    fake_util.scheduling_strategies = fake_scheduling
    fake_ray.util = fake_util
    sys.modules["ray"] = fake_ray
    sys.modules["ray.util"] = fake_util
    sys.modules["ray.util.placement_group"] = fake_placement_group
    sys.modules["ray.util.scheduling_strategies"] = fake_scheduling
from molt.trainer.rollout import samples_generator
from molt.trainer.rollout.samples_generator import SamplesGenerator
from polar.rollout.models import TaskSpec


def _sample(group_id, **fields):
    fields.setdefault("rollout_ids", [group_id])
    fields.setdefault("info", {})
    sample = SimpleNamespace(group_ids=[group_id], **fields)
    sample.offload = lambda: sample
    return sample


def _prompt_loader(num_prompts):
    """A dataloader yielding one Polar instruction and optional task per item."""
    return [([f"p{i}"], [None]) for i in range(num_prompts)]


def _one_gateway(generator, finished):
    """Route every group to one gateway that reports ``finished()`` sessions."""
    generator.gateways = [SimpleNamespace(finished_sessions=SimpleNamespace(remote=finished))]
    generator._sent, generator._finished = [0], [0]


def _wire_fake_vllm(generator, monkeypatch, to_sample):
    """Wire the streaming generator to an in-memory vLLM that finishes rollouts FIFO.

    Each dispatched prompt becomes one in-flight rollout handle tagged with its prompt
    string; ray.wait hands them back in dispatch order and ray.get turns a handle into
    the producer result — a list of ``(light, drop_reason)`` (here one usable light that
    ``to_sample`` maps from the prompt tag).
    """
    n_samples = generator.args.rollout.n_samples_per_prompt
    generator.__dict__.setdefault("episode", 0)
    generator.__dict__.setdefault("num_episodes", 1)

    def dispatch(prompts, **_kwargs):
        generator._sent[0] += n_samples * len(prompts)
        return [SimpleNamespace(group_id=prompt) for prompt in prompts]

    generator._dispatch_rollouts = dispatch
    generator._process_polar_task_result = lambda result, _max_length: result
    generator.args.data = SimpleNamespace(max_len=2048)
    # Every session of an open group is still running, as when a group's sessions finish together.
    _one_gateway(generator, lambda: generator._sent[0] - n_samples * len(generator._inflight_rollouts))
    monkeypatch.setattr(
        samples_generator.ray, "wait", lambda handles, num_returns=1, timeout=None: ([handles[0]], list(handles[1:]))
    )
    monkeypatch.setattr(
        samples_generator.ray,
        "get",
        lambda handle: handle if isinstance(handle, list) else [(to_sample(handle.group_id), None)],
    )


def test_generate_samples_returns_batch_as_rollouts_finish_and_keeps_pool_saturated(monkeypatch):
    generator = object.__new__(SamplesGenerator)
    generator.args = SimpleNamespace(
        rollout=SimpleNamespace(batch_size=3, n_samples_per_prompt=1, vllm_generate_batch_size=5),
        algo=SimpleNamespace(dynamic_filtering_enable=False),
        ckpt=SimpleNamespace(warm_resume_rollouts=False),
    )
    generator.prompts_dataloader = _prompt_loader(10)
    _wire_fake_vllm(generator, monkeypatch, _sample)

    samples, rollout_metrics, prompts_dispatched, exhausted = generator.generate_samples()

    # Returns exactly batch_size (3) finished groups, in completion (= dispatch) order.
    assert [sample.group_ids[0] for sample in samples] == ["p0", "p1", "p2"]
    # Pool stays saturated: 5 dispatched up front, then one refill per completion →
    # 7 dispatched total, the 4 unclaimed rollouts stay in flight for the next call.
    assert prompts_dispatched == 7
    assert [handle.group_id for handle in generator._inflight_rollouts] == ["p3", "p4", "p5", "p6"]
    assert generator._finished_samples == []
    # No drops and no dynamic filtering → no rollout metrics emitted.
    assert rollout_metrics == {}
    assert exhausted is False


def test_generate_samples_refills_finished_sessions_before_their_group_ends(monkeypatch):
    generator = object.__new__(SamplesGenerator)
    generator.args = SimpleNamespace(
        rollout=SimpleNamespace(batch_size=1, n_samples_per_prompt=4, vllm_generate_batch_size=2),
        algo=SimpleNamespace(dynamic_filtering_enable=False),
        ckpt=SimpleNamespace(warm_resume_rollouts=False),
    )
    generator.prompts_dataloader = _prompt_loader(10)
    _wire_fake_vllm(generator, monkeypatch, _sample)
    # p0 and p1 fill the 8-session budget. Half their sessions then finish while both groups stay
    # open, which leaves room for exactly one more group before p0 completes.
    finished = iter([0, 4])
    _one_gateway(generator, lambda: next(finished))
    group_done = iter([False, True])
    monkeypatch.setattr(
        samples_generator.ray,
        "wait",
        lambda handles, num_returns=1, timeout=None: ([handles[0]], handles[1:]) if next(group_done) else ([], handles),
    )
    monkeypatch.setattr(
        samples_generator.ray,
        "get",
        lambda handle: handle
        if isinstance(handle, list)
        else [(_sample(handle.group_id, rollout_ids=[f"{handle.group_id}-{k}"]), None) for k in range(4)],
    )

    samples, _, prompts_dispatched, _ = generator.generate_samples()

    assert prompts_dispatched == 3
    assert {sample.group_ids[0] for sample in samples} == {"p0"}
    assert [handle.group_id for handle in generator._inflight_rollouts] == ["p1", "p2"]


def test_generate_samples_emits_short_batch_when_dataloader_exhausted(monkeypatch):
    generator = object.__new__(SamplesGenerator)
    generator.args = SimpleNamespace(
        rollout=SimpleNamespace(batch_size=4, n_samples_per_prompt=1, vllm_generate_batch_size=5),
        algo=SimpleNamespace(dynamic_filtering_enable=False),
        ckpt=SimpleNamespace(warm_resume_rollouts=False),
    )
    generator.prompts_dataloader = _prompt_loader(2)
    _wire_fake_vllm(generator, monkeypatch, _sample)

    samples, _, prompts_dispatched, exhausted = generator.generate_samples()

    assert [sample.group_ids[0] for sample in samples] == ["p0", "p1"]
    assert prompts_dispatched == 2
    assert exhausted is True
    assert generator._inflight_rollouts == []


def test_generate_samples_refills_across_episodes_without_draining(monkeypatch):
    generator = object.__new__(SamplesGenerator)
    generator.args = SimpleNamespace(
        rollout=SimpleNamespace(batch_size=3, n_samples_per_prompt=1, vllm_generate_batch_size=5),
        algo=SimpleNamespace(dynamic_filtering_enable=False),
        ckpt=SimpleNamespace(warm_resume_rollouts=False),
    )
    generator.prompts_dataloader = _prompt_loader(4)
    generator.episode, generator.num_episodes = 0, 2
    _wire_fake_vllm(generator, monkeypatch, _sample)

    samples, _, prompts_dispatched, exhausted = generator.generate_samples()

    # The pool tops up from episode 2 as soon as episode 1 runs out: p0-p3 then p0-p2 again.
    assert [sample.group_ids[0] for sample in samples] == ["p0", "p1", "p2"]
    assert prompts_dispatched == 7
    assert [handle.group_id for handle in generator._inflight_rollouts] == ["p3", "p0", "p1", "p2"]
    assert generator.episode == 1
    assert exhausted is False


def test_generate_samples_resumes_from_saved_episode(monkeypatch):
    generator = object.__new__(SamplesGenerator)
    generator.args = SimpleNamespace(
        rollout=SimpleNamespace(batch_size=2, n_samples_per_prompt=1, vllm_generate_batch_size=2),
        algo=SimpleNamespace(dynamic_filtering_enable=False),
        ckpt=SimpleNamespace(warm_resume_rollouts=False),
        train=SimpleNamespace(steps_per_rollout=1),
    )
    generator.prompts_dataloader = _prompt_loader(2)
    generator.episode, generator.num_episodes = 2, 3
    _wire_fake_vllm(generator, monkeypatch, _sample)

    seen = []
    exhausted = False
    while not exhausted:
        samples, _, _, exhausted = generator.generate_samples()
        seen.extend(sample.group_ids[0] for sample in samples)

    # Only the last of three episodes is left to run.
    assert seen == ["p0", "p1"]
    assert generator.episode == 3


@pytest.mark.parametrize("steps_per_rollout", [None, 1])
def test_generate_samples_drains_inflight_groups_after_last_episode(monkeypatch, steps_per_rollout):
    generator = object.__new__(SamplesGenerator)
    generator.args = SimpleNamespace(
        rollout=SimpleNamespace(batch_size=3, n_samples_per_prompt=1, vllm_generate_batch_size=5),
        algo=SimpleNamespace(dynamic_filtering_enable=False),
        ckpt=SimpleNamespace(warm_resume_rollouts=False),
        train=SimpleNamespace(steps_per_rollout=steps_per_rollout),
    )
    generator.prompts_dataloader = _prompt_loader(10)
    _wire_fake_vllm(generator, monkeypatch, _sample)
    seen = []
    for _ in range(4):
        samples, metrics, _, exhausted = generator.generate_samples()
        seen.extend(sample.group_ids[0] for sample in samples)
    assert exhausted
    assert seen == [f"p{i}" for i in range(9 if steps_per_rollout else 10)]
    if steps_per_rollout:
        assert metrics["rollout/dropped/incomplete_batch"] == 1


def test_generate_samples_pool_persists_across_calls(monkeypatch):
    generator = object.__new__(SamplesGenerator)
    generator.args = SimpleNamespace(
        rollout=SimpleNamespace(batch_size=3, n_samples_per_prompt=1, vllm_generate_batch_size=5),
        algo=SimpleNamespace(dynamic_filtering_enable=False),
        ckpt=SimpleNamespace(warm_resume_rollouts=False),
    )
    generator.prompts_dataloader = _prompt_loader(10)
    _wire_fake_vllm(generator, monkeypatch, _sample)

    first, *_ = generator.generate_samples()
    second, _, prompts_dispatched, _ = generator.generate_samples()

    assert [sample.group_ids[0] for sample in first] == ["p0", "p1", "p2"]
    # The second batch is served from rollouts already in flight after the first call
    # (p3-p5) — vLLM never drained between steps — and the pool is topped back up.
    assert [sample.group_ids[0] for sample in second] == ["p3", "p4", "p5"]
    assert prompts_dispatched == 3  # only the 3 refills, not a fresh batch of 5
    assert [handle.group_id for handle in generator._inflight_rollouts] == ["p6", "p7", "p8", "p9"]


def test_generator_keeps_no_checkpoint_state_and_resumes_from_dataloader(monkeypatch):
    """The in-flight pool is intentionally NOT persisted.

    Persisting in-flight task payloads bloated checkpoints
    ~1000x (22-78 MB vs ~7 KB) and crashed the driver on resume, so the generator
    is stateless across checkpoints: state_dict() is empty and load_state_dict is a
    no-op tolerant of None/{}. The StatefulDataLoader cursor already points past the
    in-flight prefetch, so on resume those few prompts are skipped (a bounded loss,
    negligible for multi-epoch RL) rather than redispatched.
    """
    generator = object.__new__(SamplesGenerator)
    generator.args = SimpleNamespace(
        rollout=SimpleNamespace(batch_size=3, n_samples_per_prompt=1, vllm_generate_batch_size=5),
        algo=SimpleNamespace(dynamic_filtering_enable=False),
        ckpt=SimpleNamespace(warm_resume_rollouts=False),
    )
    generator.prompts_dataloader = _prompt_loader(10)
    _wire_fake_vllm(generator, monkeypatch, _sample)

    first, *_ = generator.generate_samples()
    assert [sample.group_ids[0] for sample in first] == ["p0", "p1", "p2"]
    # p3-p6 are in flight at the checkpoint; the generator carries no state for them.
    assert generator.state_dict() == {}

    restored = object.__new__(SamplesGenerator)
    restored.args = generator.args
    # The StatefulDataLoader cursor in the checkpoint already points past the
    # prefetched prompts (p0-p6 were read), so resume starts at p7.
    restored.prompts_dataloader = [([f"p{i}"], [None]) for i in range(7, 10)]
    _wire_fake_vllm(restored, monkeypatch, _sample)
    restored.load_state_dict(None)  # tolerate a missing payload
    restored.load_state_dict({})  # and an empty one

    second, _, newly_dispatched, _ = restored.generate_samples()
    # Resume continues from the dataloader cursor; the in-flight p3-p6 are not retrained.
    assert [sample.group_ids[0] for sample in second] == ["p7", "p8", "p9"]
    assert newly_dispatched == 3


def test_generate_samples_drops_filtered_groups_and_refills_their_slots(monkeypatch):
    generator = object.__new__(SamplesGenerator)
    generator.args = SimpleNamespace(
        rollout=SimpleNamespace(batch_size=2, n_samples_per_prompt=1, vllm_generate_batch_size=2),
        algo=SimpleNamespace(dynamic_filtering_enable=True, dynamic_filtering_range=(0.0, 1.0)),
    )
    generator.prompts_dataloader = _prompt_loader(10)

    # p1's mean score (1.0) sits on the boundary of the open range (0, 1) → filtered out.
    group_score = {"p0": 0.5, "p1": 1.0, "p2": 0.5, "p3": 0.5}

    def scored_sample(group_id):
        return _sample(group_id, scores=[torch.tensor(group_score[group_id])])

    _wire_fake_vllm(generator, monkeypatch, scored_sample)

    samples, rollout_metrics, prompts_dispatched, _ = generator.generate_samples()

    # p1 is dropped; p2 (refilled into p1's freed slot) completes the batch.
    assert [sample.group_ids[0] for sample in samples] == ["p0", "p2"]
    assert prompts_dispatched == 4  # p0,p1 up front; p2,p3 refilled one per completion
    assert rollout_metrics["dynamic_filtering_pass_rate"] == 2 / 3 * 100
    # The filtered group is tallied by reason for observability.
    assert rollout_metrics["rollout/dropped/dynamic_filter"] == 1.0
    assert rollout_metrics["rollout/dropped/total"] == 1.0


def test_dynamic_filtering_counts_compaction_segments_once_per_rollout(monkeypatch):
    generator = object.__new__(SamplesGenerator)
    generator.args = SimpleNamespace(
        rollout=SimpleNamespace(n_samples_per_prompt=2),
        algo=SimpleNamespace(dynamic_filtering_range=(0.4, 0.6)),
    )
    samples = [
        _sample("group", rollout_ids=[rollout_id], scores=torch.tensor([score]))
        for rollout_id, score in [("a", 1.0), ("a", 1.0), ("a", 1.0), ("b", 0.0)]
    ]
    monkeypatch.setattr(samples_generator.ray, "get", lambda _: [(sample, None) for sample in samples])
    generator._process_polar_task_result = lambda result, _max_length: result
    generator.args.data = SimpleNamespace(max_len=2048)
    score_stats = defaultdict(float)

    kept = generator._filter_group(object(), True, defaultdict(int), score_stats=score_stats)

    assert kept == samples
    assert dict(score_stats) == {"score_sum": 1.0, "score_n": 2, "groups": 1.0, "all_pass": 0.0, "all_fail": 0.0}


def _polar_task_result(traces, *, session_id="session-1"):
    return {
        "task_id": "task-1",
        "instruction": "Fix the program",
        "results": [
            {
                "session_id": session_id,
                "task_id": "task-1",
                "status": "COMPLETED",
                "trajectory": {"status": "COMPLETED", "traces": traces},
                "timing": {"run_ms": 15.0},
            }
        ],
    }


def _converter(tokenizer=None):
    generator = object.__new__(SamplesGenerator)
    generator.tokenizer = tokenizer or SimpleNamespace()
    return generator


def test_polar_single_turn_trace_becomes_exact_experience():
    result = _polar_task_result(
        [
            {
                "prompt_ids": [10, 11],
                "response_ids": [20, 21],
                "loss_mask": [1, 1],
                "response_logprobs": [-0.1, -0.2],
                "reward": 0.75,
                "finish_reason": "length",
            }
        ]
    )

    [(experience, drop_reason)] = _converter()._process_polar_task_result(result, max_length=16)

    assert drop_reason is None
    torch.testing.assert_close(experience.sequences, torch.tensor([[10, 11, 20, 21]]))
    torch.testing.assert_close(experience.action_mask, torch.tensor([[False, True, True]]))
    torch.testing.assert_close(experience.rollout_log_probs, torch.tensor([[0.0, -0.1, -0.2]]))
    assert experience.group_ids == ["task-1"]
    assert experience.rollout_ids == ["session-1"]
    assert experience.prompts == ["Fix the program"]
    assert experience.rewards.item() == pytest.approx(0.75)
    assert experience.scores.item() == pytest.approx(0.75)
    assert experience.response_length.item() == 2
    assert experience.truncated.item() is True
    assert experience.info["polar/run_ms"].item() == pytest.approx(15.0)


def test_polar_trace_preserves_safe_molt_truncation_behavior():
    result = _polar_task_result(
        [
            {
                "prompt_ids": [1, 2],
                "response_ids": [3, 4, 5],
                "loss_mask": [1, 1, 1],
                "response_logprobs": [-0.1, -0.2, -0.3],
                "reward": 1.0,
            }
        ]
    )

    [(experience, drop_reason)] = _converter()._process_polar_task_result(result, max_length=4)

    assert drop_reason is None
    assert experience.sequences.tolist() == [[1, 2, 3, 4]]
    assert experience.response_length.item() == 2
    assert experience.truncated.item() is True
    assert experience.info["response_clip_ratio"].item() is True
    assert experience.info["context_length"].item() == 5  # the rollout's full context, not the trained cut


def test_polar_vlm_trace_rejects_truncation_that_drops_media():
    result = _polar_task_result(
        [
            {
                "prompt_ids": [1, 2, 9],
                "response_ids": [3],
                "loss_mask": [1],
                "response_logprobs": [-0.1],
                "reward": 1.0,
                "media_paths": ["unused.png"],
            }
        ]
    )

    assert _converter(SimpleNamespace(image_token_id=9))._process_polar_task_result(result, max_length=2) == [
        (None, "vlm_truncation")
    ]


def test_polar_media_artifact_becomes_aligned_training_input(tmp_path):
    image_path = tmp_path / "image.png"
    Image.new("RGB", (4, 4), "yellow").save(image_path)

    class ImageProcessor:
        merge_size = 2

        def __call__(self, *, images, return_tensors):
            assert len(images) == 1 and return_tensors == "pt"
            return {
                "pixel_values": torch.ones(1, 3, 4, 4),
                "image_grid_thw": torch.tensor([[1, 2, 2]]),
            }

    tokenizer = SimpleNamespace(image_processor=ImageProcessor(), image_token_id=9)
    result = _polar_task_result(
        [
            {
                "prompt_ids": [1, 9],
                "response_ids": [2, 3],
                "loss_mask": [1, 1],
                "response_logprobs": [-0.1, -0.2],
                "reward": 1.0,
                "media_paths": [str(image_path)],
            }
        ]
    )

    [(experience, drop_reason)] = _converter(tokenizer)._process_polar_task_result(result, max_length=16)

    assert drop_reason is None
    torch.testing.assert_close(experience.mm_train_inputs[0]["pixel_values"], torch.ones(1, 3, 4, 4))
    assert experience.info["image_tokens"].item() == 1


def test_polar_multiturn_tool_result_tokens_stay_masked():
    result = _polar_task_result(
        [
            {
                "prompt_ids": [1, 2],
                "response_ids": [3, 4, 50, 5],
                "loss_mask": [1, 1, 0, 1],
                "response_logprobs": [-0.1, -0.2, 0.0, -0.3],
                "reward": 1.0,
            }
        ]
    )

    [(experience, drop_reason)] = _converter()._process_polar_task_result(result, max_length=16)

    assert drop_reason is None
    torch.testing.assert_close(experience.sequences, torch.tensor([[1, 2, 3, 4, 50, 5]]))
    torch.testing.assert_close(experience.action_mask, torch.tensor([[False, True, True, False, True]]))
    torch.testing.assert_close(
        experience.rollout_log_probs,
        torch.tensor([[0.0, -0.1, -0.2, 0.0, -0.3]]),
    )
    assert experience.response_length.item() == 3


def test_polar_multi_trace_session_shares_rollout_identity():
    traces = [
        {
            "prompt_ids": [1],
            "response_ids": [token],
            "loss_mask": [1],
            "response_logprobs": [-0.1],
            "reward": reward,
        }
        for token, reward in ((2, 1.0), (3, 0.5))
    ]

    converted = _converter()._process_polar_task_result(_polar_task_result(traces), max_length=16)
    experiences = [experience for experience, drop_reason in converted if drop_reason is None]

    assert len(experiences) == 2
    assert {experience.group_ids[0] for experience in experiences} == {"task-1"}
    assert {experience.rollout_ids[0] for experience in experiences} == {"session-1"}


def test_polar_tags_every_trace_with_its_session_evaluation_whatever_the_evaluator():
    traces = [
        {"prompt_ids": [1], "response_ids": [2], "loss_mask": [1], "response_logprobs": [-0.1], "reward": reward}
        for reward in (1.2, 0.8)
    ]
    result = _polar_task_result(traces)
    result["results"][0]["trajectory"]["metadata"] = {
        "evaluation": {"strategy": "any_evaluator", "outcome_reward": 1.0, "metrics": {"judge": 0.2}}
    }

    converted = _converter()._process_polar_task_result(result, max_length=16)

    for (experience, reason), reward in zip(converted, [1.2, 0.8], strict=True):
        assert reason is None
        assert experience.info["evaluation/outcome_reward"].item() == 1.0
        assert experience.info["evaluation/judge"].item() == pytest.approx(0.2)
        assert experience.rewards.item() == pytest.approx(reward)


def test_generate_samples_averages_evaluator_numbers_per_rollout_and_keeps_them_out_of_training(monkeypatch):
    generator = object.__new__(SamplesGenerator)
    generator.args = SimpleNamespace(
        rollout=SimpleNamespace(batch_size=2, n_samples_per_prompt=1, vllm_generate_batch_size=2),
        algo=SimpleNamespace(dynamic_filtering_enable=False),
        ckpt=SimpleNamespace(warm_resume_rollouts=False),
    )
    generator.prompts_dataloader = _prompt_loader(2)
    # p0 split into two traces of one rollout; only p1's session reported a judge number.
    evaluations = {"p0": {"outcome_reward": 1.0}, "p1": {"outcome_reward": 0.0, "judge": 0.5}}

    def to_samples(group_id):
        info = lambda: {f"evaluation/{k}": torch.tensor([v]) for k, v in evaluations[group_id].items()}
        return [_sample(group_id, info=info()) for _ in range(2 if group_id == "p0" else 1)]

    _wire_fake_vllm(generator, monkeypatch, _sample)
    monkeypatch.setattr(
        samples_generator.ray,
        "get",
        lambda handle: handle if isinstance(handle, list) else [(sample, None) for sample in to_samples(handle.group_id)],
    )

    samples, rollout_metrics, _, _ = generator.generate_samples()

    assert rollout_metrics == {"rollout/outcome_reward_mean": 0.5, "rollout/evaluation/judge": 0.5}
    assert all(not sample.info for sample in samples)


def test_polar_conversion_rejects_task_identity_mismatch():
    result = _polar_task_result([])
    result["results"][0]["task_id"] = "other-task"

    assert _converter()._process_polar_task_result(result, max_length=16) == [(None, "identity_mismatch")]


def test_polar_conversion_keeps_rewarded_trace_from_failed_session():
    result = _polar_task_result(
        [
            {
                "prompt_ids": [1],
                "response_ids": [2],
                "loss_mask": [1],
                "response_logprobs": [-0.1],
                "reward": 0.0,
            }
        ]
    )
    result["results"][0].update({"status": "ERROR", "error": "agent exited 1"})

    [(experience, drop_reason)] = _converter()._process_polar_task_result(result, max_length=16)

    assert drop_reason is None
    assert experience.rewards.item() == 0.0


@pytest.mark.parametrize("status", ["COMPLETED", "ERROR", "TIMEOUT"])
def test_polar_session_without_traces_is_counted_by_status(status):
    result = _polar_task_result([])
    result["results"][0]["status"] = status

    assert _converter()._process_polar_task_result(result, max_length=16) == [
        (None, f"no_traces_{status.lower()}")
    ]


_SPEC = {
    "runtime": {"image": "calculator:latest"},
    "agent": {"harness": "codex"},
    "evaluator": {"strategy": "session_completed"},
    "metadata": {"recipe": "calculator"},
}


def test_polar_dispatch_sends_the_row_task_spec_without_sampling():
    requests = []
    generator = object.__new__(SamplesGenerator)
    generator.gateways = [SimpleNamespace(run_task=SimpleNamespace(remote=lambda request: requests.append(request) or "ref"))]
    generator._sent, generator._finished = [0], [0]
    generator.args = SimpleNamespace(rollout=SimpleNamespace(n_samples_per_prompt=4, session_timeout=90.0))

    refs = generator._dispatch_rollouts(["Fix it"], task_specs=[json.dumps(_SPEC)])

    assert refs == ["ref"]
    [request] = requests
    assert (request.instruction, request.num_samples, request.timeout_seconds) == ("Fix it", 4, 90.0)
    assert request.runtime.image == "calculator:latest"
    assert request.metadata == {"recipe": "calculator"}
    assert "sampling_params" not in request.model_dump()
    assert generator._sent == [4]

    with pytest.raises(ValueError, match="needs a Polar task specification"):
        generator._dispatch_rollouts(["Fix it"], task_specs=[None])


def test_groups_go_to_the_least_loaded_gateway_and_lagging_counts_never_overfill(monkeypatch):
    generator = object.__new__(SamplesGenerator)
    generator.args = SimpleNamespace(
        rollout=SimpleNamespace(batch_size=2, n_samples_per_prompt=2, vllm_generate_batch_size=3, session_timeout=60.0),
        algo=SimpleNamespace(dynamic_filtering_enable=False),
        ckpt=SimpleNamespace(warm_resume_rollouts=False),
        data=SimpleNamespace(max_len=2048),
    )
    generator.prompts_dataloader = [([f"p{i}"], [json.dumps(_SPEC)]) for i in range(10)]
    generator.episode, generator.num_episodes = 0, 1
    generator._process_polar_task_result = lambda result, _max_length: result
    placed, running = [], {"now": 0}

    def gateway(index):
        def run_task(request):
            running["now"] += request.num_samples
            assert running["now"] <= 6, "more sessions running than the pool holds"
            placed.append((request.instruction, index))
            return SimpleNamespace(prompt=request.instruction)

        return SimpleNamespace(run_task=SimpleNamespace(remote=run_task), finished_sessions=SimpleNamespace(remote=lambda: index))

    generator.gateways = [gateway(0), gateway(1)]
    generator._sent, generator._finished = [0, 0], [0, 0]
    # p1 finishes on gateway 1 before that gateway's count shows it; the next refill must wait for the count.
    finished_counts = iter([[0, 0], [0, 0], [0, 2]])
    finishing = iter([None, "p1", "p0"])

    def wait(handles, num_returns=1, timeout=None):
        name = next(finishing)
        done = [handle for handle in handles if handle.prompt == name]
        running["now"] -= 2 * len(done)
        return done, [handle for handle in handles if handle.prompt != name]

    monkeypatch.setattr(samples_generator.ray, "wait", wait)
    monkeypatch.setattr(
        samples_generator.ray,
        "get",
        lambda refs: next(finished_counts)
        if isinstance(refs, list)
        else [(_sample(refs.prompt, rollout_ids=[f"{refs.prompt}-{k}"]), None) for k in range(2)],
    )

    samples, _, prompts_dispatched, _ = generator.generate_samples()

    assert {sample.group_ids[0] for sample in samples} == {"p0", "p1"}
    assert placed == [("p0", 0), ("p1", 1), ("p2", 0), ("p3", 1)]
    assert prompts_dispatched == 4


def test_polar_task_spec_rejects_molt_owned_sampling():
    with pytest.raises(ValueError, match="sampling_params"):
        TaskSpec.model_validate(
            {
                "runtime": {"image": "calculator:latest"},
                "agent": {"harness": "codex"},
                "evaluator": {"strategy": "session_completed"},
                "sampling_params": {"temperature": 0.5},
            }
        )


def test_warm_resume_state_dict_materializes_lazy_samples(tmp_path, monkeypatch):
    """Under distributed rollout every finished sample is offloaded (heavy_ref set). state_dict()
    must MATERIALIZE a local copy (copy + reload) so the warm buffer survives an actor restart,
    while leaving the originals lazy so the current step still ships them cheaply."""
    import os

    from molt.trainer.algorithm import experience as exp_mod
    from molt.trainer.algorithm.experience import Experience

    # Fake Ray object store so offload()/reload() work without a live Ray.
    store, counter = {}, {"n": 0}

    def fake_put(obj):
        counter["n"] += 1
        key = f"ref{counter['n']}"
        store[key] = obj
        return key

    monkeypatch.setattr(exp_mod.ray, "put", fake_put)
    monkeypatch.setattr(exp_mod.ray, "get", lambda ref: store[ref])

    # A finished-but-untrained sample, offloaded (lazy) exactly as the generator leaves it.
    e = Experience(
        sequences=torch.tensor([[1, 2, 3]]),
        attention_mask=torch.tensor([[1, 1, 1]]),
        rewards=torch.tensor([1.0]),
        group_ids=["g0"],
        rollout_ids=["r0"],
    )
    e.offload()
    assert e.heavy_ref is not None and e.sequences is None  # lazy: heavy tensors in the store

    gen = object.__new__(SamplesGenerator)
    gen.args = SimpleNamespace(ckpt=SimpleNamespace(warm_resume_rollouts=True, path=str(tmp_path / "ckpt")))
    gen._finished_samples = [e]

    sd = gen.state_dict()
    assert sd.get("buffer_file") and os.path.exists(sd["buffer_file"])
    # Original stays lazy — materialization happened on a copy, not in place.
    assert e.heavy_ref is not None and e.sequences is None

    # A fresh generator (post-restart) restores the untrained tail as fully-local Experiences.
    gen2 = object.__new__(SamplesGenerator)
    gen2.load_state_dict(sd)
    restored = gen2._resumed_samples
    assert len(restored) == 1
    assert restored[0].heavy_ref is None  # local, not a dead handle
    assert torch.equal(restored[0].sequences, torch.tensor([[1, 2, 3]]))
    assert restored[0].group_ids == ["g0"]


def test_warm_resume_state_dict_noop_when_disabled(tmp_path):
    """The flag gates the whole feature: with warm_resume_rollouts off, no file is written."""
    gen = object.__new__(SamplesGenerator)
    gen.args = SimpleNamespace(ckpt=SimpleNamespace(warm_resume_rollouts=False, path=str(tmp_path / "ckpt")))
    gen._finished_samples = [SimpleNamespace(group_ids=["g0"], heavy_ref=None)]
    assert gen.state_dict() == {}
