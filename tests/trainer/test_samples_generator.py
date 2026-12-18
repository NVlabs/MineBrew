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

from collections import defaultdict
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest
import ray
import torch
from PIL import Image

from minebrew.task import TaskSpec
from minebrew.trainer.rollout import samples_generator
from minebrew.trainer.rollout.samples_generator import SamplesGenerator


@pytest.fixture(autouse=True)
def no_cluster(monkeypatch):
    """No test here reaches a Ray cluster. Each test patches the calls whose result it reads."""
    for call in ("put", "get", "wait"):
        monkeypatch.setattr(ray, call, MagicMock())


def _sample(group_id, **fields):
    fields.setdefault("rollout_ids", [group_id])
    fields.setdefault("info", {})
    sample = SimpleNamespace(group_ids=[group_id], **fields)
    sample.offload = lambda: sample
    return sample


def _task_loader(num_tasks):
    """A dataloader yielding one task per batch; a name stands in for the task."""
    return [[f"p{i}"] for i in range(num_tasks)]


def _generator(task_dataloader=(), *, tokenizer=None, gateways=(), **tables):
    """The generator built as the trainer builds it, over fakes. ``tables`` are the config tables a test reads."""
    tables["data"] = {"max_len": 2048, "train_max_len": None} | tables.get("data", {})
    tables["train"] = {"num_episodes": 1} | tables.get("train", {})
    tables["actor"] = {"routing_replay": False} | tables.get("actor", {})
    tables["ckpt"] = {"open_tasks": "rerun"} | tables.get("ckpt", {})
    args = SimpleNamespace(**{name: SimpleNamespace(**keys) for name, keys in tables.items()})
    strategy = SimpleNamespace(args=args)
    return SamplesGenerator(strategy, task_dataloader, tokenizer or SimpleNamespace(), list(gateways))


def _one_gateway(generator, finished):
    """Route every group to one gateway that reports ``finished()`` sessions."""
    generator.gateways = [SimpleNamespace(finished_sessions=SimpleNamespace(remote=finished))]
    generator._sent, generator._finished = [0], [0]


def _wire_fake_vllm(generator, monkeypatch, to_sample):
    """Wire the streaming generator to an in-memory vLLM that finishes rollouts FIFO.

    Each dispatched prompt becomes one in-flight rollout handle tagged with its prompt
    string; ray.wait hands them back in dispatch order and ray.get turns a handle into
    the producer result: a list of ``(light, drop_reason)`` (here one usable light that
    ``to_sample`` maps from the prompt tag).
    """
    n_samples = generator.args.rollout.n_samples_per_task

    def dispatch(prompts, **_kwargs):
        generator._sent[0] += n_samples * len(prompts)
        return [SimpleNamespace(group_id=prompt) for prompt in prompts]

    generator._dispatch_rollouts = dispatch
    generator._process_task_result = lambda result, _max_length: result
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
    generator = _generator(
        _task_loader(10),
        rollout=dict(batch_size=3, n_samples_per_task=1, vllm_generate_batch_size=5),
        algo=dict(dynamic_filtering_enable=False),
    )
    _wire_fake_vllm(generator, monkeypatch, _sample)

    samples, rollout_metrics, tasks_dispatched, exhausted = generator.generate_samples()

    # Returns exactly batch_size (3) finished groups, in completion (= dispatch) order.
    assert [sample.group_ids[0] for sample in samples] == ["p0", "p1", "p2"]
    # Pool stays saturated: 5 dispatched up front, then one refill per completion →
    # 7 dispatched total, the 4 unclaimed rollouts stay in flight for the next call.
    assert tasks_dispatched == 7
    assert [handle.group_id for handle in generator._inflight_rollouts] == ["p3", "p4", "p5", "p6"]
    assert generator._finished_samples == []
    # No drops and no dynamic filtering → no rollout metrics emitted.
    assert rollout_metrics == {}
    assert exhausted is False


def test_generate_samples_refills_finished_sessions_before_their_group_ends(monkeypatch):
    generator = _generator(
        _task_loader(10),
        rollout=dict(batch_size=1, n_samples_per_task=4, vllm_generate_batch_size=2),
        algo=dict(dynamic_filtering_enable=False),
    )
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

    samples, _, tasks_dispatched, _ = generator.generate_samples()

    assert tasks_dispatched == 3
    assert {sample.group_ids[0] for sample in samples} == {"p0"}
    assert [handle.group_id for handle in generator._inflight_rollouts] == ["p1", "p2"]


def test_generate_samples_emits_short_batch_when_dataloader_exhausted(monkeypatch):
    generator = _generator(
        _task_loader(2),
        rollout=dict(batch_size=4, n_samples_per_task=1, vllm_generate_batch_size=5),
        algo=dict(dynamic_filtering_enable=False),
        train=dict(steps_per_rollout=None),
    )
    _wire_fake_vllm(generator, monkeypatch, _sample)

    samples, _, tasks_dispatched, exhausted = generator.generate_samples()

    assert [sample.group_ids[0] for sample in samples] == ["p0", "p1"]
    assert tasks_dispatched == 2
    assert exhausted is True
    assert generator._inflight_rollouts == []


def test_generate_samples_refills_across_episodes_without_draining(monkeypatch):
    generator = _generator(
        _task_loader(4),
        rollout=dict(batch_size=3, n_samples_per_task=1, vllm_generate_batch_size=5),
        algo=dict(dynamic_filtering_enable=False),
        train=dict(num_episodes=2),
    )
    _wire_fake_vllm(generator, monkeypatch, _sample)

    samples, _, tasks_dispatched, exhausted = generator.generate_samples()

    # The pool tops up from episode 2 as soon as episode 1 runs out: p0-p3 then p0-p2 again.
    assert [sample.group_ids[0] for sample in samples] == ["p0", "p1", "p2"]
    assert tasks_dispatched == 7
    assert [handle.group_id for handle in generator._inflight_rollouts] == ["p3", "p0", "p1", "p2"]
    assert generator.episode == 1
    assert exhausted is False


def test_generate_samples_resumes_from_saved_episode(monkeypatch):
    generator = _generator(
        _task_loader(2),
        rollout=dict(batch_size=2, n_samples_per_task=1, vllm_generate_batch_size=2),
        algo=dict(dynamic_filtering_enable=False),
        train=dict(steps_per_rollout=1, num_episodes=3),
    )
    generator.episode = 2  # as the trainer sets it from a checkpoint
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
    generator = _generator(
        _task_loader(10),
        rollout=dict(batch_size=3, n_samples_per_task=1, vllm_generate_batch_size=5),
        algo=dict(dynamic_filtering_enable=False),
        train=dict(steps_per_rollout=steps_per_rollout),
    )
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
    generator = _generator(
        _task_loader(10),
        rollout=dict(batch_size=3, n_samples_per_task=1, vllm_generate_batch_size=5),
        algo=dict(dynamic_filtering_enable=False),
    )
    _wire_fake_vllm(generator, monkeypatch, _sample)

    first, *_ = generator.generate_samples()
    second, _, tasks_dispatched, _ = generator.generate_samples()

    assert [sample.group_ids[0] for sample in first] == ["p0", "p1", "p2"]
    # The second batch is served from rollouts already in flight after the first call
    # (p3-p5), vLLM never drained between steps, and the pool is topped back up.
    assert [sample.group_ids[0] for sample in second] == ["p3", "p4", "p5"]
    assert tasks_dispatched == 3  # only the 3 refills, not a fresh batch of 5
    assert [handle.group_id for handle in generator._inflight_rollouts] == ["p6", "p7", "p8", "p9"]


def test_a_checkpoint_that_names_no_open_tasks_resumes_from_the_dataloader(monkeypatch):
    """A checkpoint from before open tasks were recorded, or one with no pool state at all, runs none again."""
    tables = dict(
        rollout=dict(batch_size=3, n_samples_per_task=1, vllm_generate_batch_size=5),
        algo=dict(dynamic_filtering_enable=False),
    )
    # The dataloader's cursor in the checkpoint is past the tasks that were sent out, so the resume starts at p7.
    restored = _generator([[f"p{i}"] for i in range(7, 10)], **tables)
    _wire_fake_vllm(restored, monkeypatch, _sample)
    restored.load_state_dict(None)
    restored.load_state_dict({})

    second, _, newly_dispatched, _ = restored.generate_samples()
    assert [sample.group_ids[0] for sample in second] == ["p7", "p8", "p9"]
    assert newly_dispatched == 3


def test_generate_samples_drops_filtered_groups_and_refills_their_slots(monkeypatch):
    generator = _generator(
        _task_loader(10),
        rollout=dict(batch_size=2, n_samples_per_task=1, vllm_generate_batch_size=2),
        algo=dict(dynamic_filtering_enable=True, dynamic_filtering_range=(0.0, 1.0)),
    )

    # p1's mean score (1.0) sits on the boundary of the open range (0, 1) → filtered out.
    group_score = {"p0": 0.5, "p1": 1.0, "p2": 0.5, "p3": 0.5}

    def scored_sample(group_id):
        return _sample(group_id, scores=[torch.tensor(group_score[group_id])])

    _wire_fake_vllm(generator, monkeypatch, scored_sample)

    samples, rollout_metrics, tasks_dispatched, _ = generator.generate_samples()

    # p1 is dropped; p2 (refilled into p1's freed slot) completes the batch.
    assert [sample.group_ids[0] for sample in samples] == ["p0", "p2"]
    assert tasks_dispatched == 4  # p0,p1 up front; p2,p3 refilled one per completion
    assert rollout_metrics["dynamic_filtering_pass_rate"] == 2 / 3 * 100
    # The filtered group is tallied by reason for observability.
    assert rollout_metrics["rollout/dropped/dynamic_filter"] == 1.0
    assert rollout_metrics["rollout/dropped/total"] == 1.0


def test_dynamic_filtering_counts_compaction_segments_once_per_rollout(monkeypatch):
    generator = _generator(
        rollout=dict(n_samples_per_task=2),
        algo=dict(dynamic_filtering_range=(0.4, 0.6)),
    )
    samples = [
        _sample("group", rollout_ids=[rollout_id], scores=torch.tensor([score]))
        for rollout_id, score in [("a", 1.0), ("a", 1.0), ("a", 1.0), ("b", 0.0)]
    ]
    monkeypatch.setattr(samples_generator.ray, "get", lambda _: [(sample, None) for sample in samples])
    generator._process_task_result = lambda result, _max_length: result
    score_stats = defaultdict(float)

    kept = generator._filter_group(object(), True, defaultdict(int), score_stats=score_stats)

    assert kept == samples
    assert dict(score_stats) == {"score_sum": 1.0, "score_n": 2, "groups": 1.0, "all_pass": 0.0, "all_fail": 0.0}


@pytest.mark.parametrize(
    ("scores", "kept"),
    [
        ([1.0, 1.0], False),  # passed as a whole
        ([0.0, 0.0], False),  # failed as a whole
        ([0.9, 0.9], False),  # inside the range, but the same throughout: no rollout has an advantage
        ([0.0, 1.0], True),
        ([0.9, 1.0], True),
        ([1.0, 1.2], False),  # the rollouts differ, but their mean is outside the range
        ([0.5], True),  # a group of one rollout is judged by the range alone
        ([1.0], False),
    ],
)
def test_dynamic_filter_drops_a_group_outside_the_range_or_one_that_scored_the_same(scores, kept):
    generator = _generator(algo=dict(dynamic_filtering_range=(0.0, 1.0)))
    samples = [_sample("group", rollout_ids=[str(index)], scores=torch.tensor([score])) for index, score in enumerate(scores)]

    assert generator._passes_dynamic_filter(samples) is kept


def _task_result(traces, *, session_id="session-1"):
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


def test_single_turn_trace_becomes_exact_experience():
    result = _task_result(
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

    [(experience, drop_reason)] = _generator()._process_task_result(result, max_length=16)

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
    assert experience.info["session/run_ms"].item() == pytest.approx(15.0)


def test_trace_preserves_safe_truncation_behavior():
    result = _task_result(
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

    [(experience, drop_reason)] = _generator()._process_task_result(result, max_length=4)

    assert drop_reason is None
    assert experience.sequences.tolist() == [[1, 2, 3, 4]]
    assert experience.response_length.item() == 2
    assert experience.truncated.item() is True
    assert experience.info["response_clip_ratio"].item() is True
    assert experience.info["context_length"].item() == 5  # the rollout's full context, not the trained cut


def test_vlm_trace_rejects_truncation_that_drops_media():
    result = _task_result(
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

    assert _generator(tokenizer=SimpleNamespace(image_token_id=9))._process_task_result(result, max_length=2) == [
        (None, "vlm_truncation")
    ]


def test_media_artifact_becomes_aligned_training_input(tmp_path):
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
    result = _task_result(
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

    [(experience, drop_reason)] = _generator(tokenizer=tokenizer)._process_task_result(result, max_length=16)

    assert drop_reason is None
    torch.testing.assert_close(experience.mm_train_inputs[0]["pixel_values"], torch.ones(1, 3, 4, 4))
    assert experience.info["image_tokens"].item() == 1


def test_multiturn_tool_result_tokens_stay_masked():
    result = _task_result(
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

    [(experience, drop_reason)] = _generator()._process_task_result(result, max_length=16)

    assert drop_reason is None
    torch.testing.assert_close(experience.sequences, torch.tensor([[1, 2, 3, 4, 50, 5]]))
    torch.testing.assert_close(experience.action_mask, torch.tensor([[False, True, True, False, True]]))
    torch.testing.assert_close(
        experience.rollout_log_probs,
        torch.tensor([[0.0, -0.1, -0.2, 0.0, -0.3]]),
    )
    assert experience.response_length.item() == 3


def test_multi_trace_session_shares_rollout_identity_and_turn_count():
    traces = [
        {
            "prompt_ids": [1],
            "response_ids": [token],
            "loss_mask": [1],
            "response_logprobs": [-0.1],
            "reward": reward,
            "prompt_messages": [{"role": "assistant"}],
            "response_messages": [{"role": "assistant"}, {"role": "tool"}, {"role": "assistant"}],
        }
        for token, reward in ((2, 1.0), (3, 0.5))
    ]
    traces.append({"response_messages": [{"role": "assistant"}]})  # Stored in the trajectory, skipped for training.

    converted = _generator()._process_task_result(_task_result(traces), max_length=16)
    experiences = [experience for experience, drop_reason in converted if drop_reason is None]

    assert len(experiences) == 2
    assert {experience.group_ids[0] for experience in experiences} == {"task-1"}
    assert {experience.rollout_ids[0] for experience in experiences} == {"session-1"}
    assert {experience.info["session/turns"].item() for experience in experiences} == {5}


def test_tags_every_trace_with_its_session_evaluation_whatever_the_evaluator():
    traces = [
        {"prompt_ids": [1], "response_ids": [2], "loss_mask": [1], "response_logprobs": [-0.1], "reward": reward}
        for reward in (1.2, 0.8)
    ]
    result = _task_result(traces)
    result["results"][0]["trajectory"]["metadata"] = {
        "evaluation": {"strategy": "any_evaluator", "outcome_reward": 1.0, "metrics": {"judge": 0.2}}
    }

    converted = _generator()._process_task_result(result, max_length=16)

    for (experience, reason), reward in zip(converted, [1.2, 0.8], strict=True):
        assert reason is None
        assert experience.info["evaluation/outcome_reward"].item() == 1.0
        assert experience.info["evaluation/judge"].item() == pytest.approx(0.2)
        assert experience.rewards.item() == pytest.approx(reward)


@pytest.mark.parametrize("second_turn_count", [1, None])
def test_generate_samples_averages_session_metrics_per_rollout(monkeypatch, second_turn_count):
    generator = _generator(
        _task_loader(2),
        rollout=dict(batch_size=2, n_samples_per_task=1, vllm_generate_batch_size=2),
        algo=dict(dynamic_filtering_enable=False),
    )
    # p0 split into two traces of one rollout; only p1's session reported a judge number.
    evaluations = {"p0": {"outcome_reward": 1.0}, "p1": {"outcome_reward": 0.0, "judge": 0.5}}
    turns = {"p0": 4, "p1": second_turn_count}

    def to_samples(group_id):
        info = {f"evaluation/{k}": torch.tensor([v]) for k, v in evaluations[group_id].items()}
        if turns[group_id] is not None:
            info["session/turns"] = torch.tensor([turns[group_id]])
        return [_sample(group_id, info=info.copy()) for _ in range(2 if group_id == "p0" else 1)]

    _wire_fake_vllm(generator, monkeypatch, _sample)
    monkeypatch.setattr(
        samples_generator.ray,
        "get",
        lambda handle: handle if isinstance(handle, list) else [(sample, None) for sample in to_samples(handle.group_id)],
    )

    samples, rollout_metrics, _, _ = generator.generate_samples()

    expected = {"rollout/outcome_reward_mean": 0.5, "rollout/evaluation/judge": 0.5}
    if second_turn_count is not None:
        expected["avg_turns"] = 2.5
    assert rollout_metrics == expected
    assert all(not sample.info for sample in samples)


def test_conversion_rejects_task_identity_mismatch():
    result = _task_result([])
    result["results"][0]["task_id"] = "other-task"

    assert _generator()._process_task_result(result, max_length=16) == [(None, "identity_mismatch")]


def test_conversion_keeps_rewarded_trace_from_failed_session():
    result = _task_result(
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

    [(experience, drop_reason)] = _generator()._process_task_result(result, max_length=16)

    assert drop_reason is None
    assert experience.rewards.item() == 0.0


@pytest.mark.parametrize("status", ["COMPLETED", "ERROR", "TIMEOUT"])
def test_session_without_traces_is_counted_by_status(status):
    result = _task_result([])
    result["results"][0]["status"] = status

    assert _generator()._process_task_result(result, max_length=16) == [
        (None, f"no_traces_{status.lower()}")
    ]


def _task(instruction):
    return TaskSpec.model_validate({"instruction": instruction, **_SPEC})


_SPEC = {
    "runtime": {"image": "calculator:latest"},
    "agent": {"harness": "codex"},
    "evaluator": {"strategy": "session_completed"},
    "metadata": {"recipe": "calculator"},
}


def test_dispatch_sends_the_task_without_sampling():
    requests = []
    gateway = SimpleNamespace(run_task=SimpleNamespace(remote=lambda request: requests.append(request) or "ref"))
    generator = _generator(gateways=[gateway], rollout=dict(n_samples_per_task=4, session_timeout=90.0))

    refs = generator._dispatch_rollouts([_task("Fix it")])

    assert refs == ["ref"]
    [request] = requests
    assert (request.instruction, request.num_samples, request.timeout_seconds) == ("Fix it", 4, 90.0)
    assert request.runtime.image == "calculator:latest"
    assert request.metadata == {"recipe": "calculator"}
    assert "sampling_params" not in request.model_dump()
    assert generator._sent == [4]


def test_each_group_of_a_pooled_task_runs_one_agent_drawn_at_random():
    requests = []
    gateway = SimpleNamespace(run_task=SimpleNamespace(remote=requests.append))
    generator = _generator(gateways=[gateway], rollout=dict(n_samples_per_task=4, session_timeout=90.0))
    pool = [{"harness": "pi", "model_name": "openai/policy"}, {"harness": "codex", "model_name": "gpt-5.5"}]
    task = TaskSpec.model_validate({"instruction": "Fix it", **_SPEC, "agent": pool})

    generator._dispatch_rollouts([task] * 40)

    drawn = [(request.agent.harness, request.agent.model_name) for request in requests]
    assert set(drawn) == {("pi", "openai/policy"), ("codex", "gpt-5.5")}  # one misses 40 draws once in 5e11 runs
    assert {request.num_samples for request in requests} == {4}  # the group's four sessions share the draw
    with pytest.raises(ValueError, match="agent"):
        TaskSpec.model_validate({"instruction": "Fix it", **_SPEC, "agent": []})


def test_groups_go_to_the_least_loaded_gateway_and_lagging_counts_never_overfill(monkeypatch):
    placed, running = [], {"now": 0}

    def gateway(index):
        def run_task(request):
            running["now"] += request.num_samples
            assert running["now"] <= 6, "more sessions running than the pool holds"
            placed.append((request.instruction, index))
            return SimpleNamespace(prompt=request.instruction)

        return SimpleNamespace(run_task=SimpleNamespace(remote=run_task), finished_sessions=SimpleNamespace(remote=lambda: index))

    generator = _generator(
        [[_task(f"p{i}")] for i in range(10)],
        gateways=[gateway(0), gateway(1)],
        rollout=dict(batch_size=2, n_samples_per_task=2, vllm_generate_batch_size=3, session_timeout=60.0),
        algo=dict(dynamic_filtering_enable=False),
    )
    generator._process_task_result = lambda result, _max_length: result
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

    samples, _, tasks_dispatched, _ = generator.generate_samples()

    assert {sample.group_ids[0] for sample in samples} == {"p0", "p1"}
    assert placed == [("p0", 0), ("p1", 1), ("p2", 0), ("p3", 1)]
    assert tasks_dispatched == 4


def test_task_spec_rejects_trainer_owned_sampling():
    with pytest.raises(ValueError, match="sampling_params"):
        TaskSpec.model_validate({"instruction": "Fix it", **_SPEC, "sampling_params": {"temperature": 0.5}})


class _Loader(list):
    """A dataloader that names its dataset, as StatefulDataLoader does; `start` is its restored cursor."""

    def __init__(self, tasks, start=0):
        super().__init__([task] for task in tasks[start:])
        self.dataset = tasks


def test_open_tasks_are_run_again_after_a_resume_unless_skipped(monkeypatch):
    """A checkpoint names the tasks its batch left open, and a resume starts with them."""
    tasks = [f"p{i}" for i in range(10)]
    tables = dict(
        rollout=dict(batch_size=3, n_samples_per_task=1, vllm_generate_batch_size=5),
        algo=dict(dynamic_filtering_enable=False),
    )
    generator = _generator(_Loader(tasks), **tables)
    _wire_fake_vllm(generator, monkeypatch, _sample)

    first, *_ = generator.generate_samples()
    assert [sample.group_ids[0] for sample in first] == ["p0", "p1", "p2"]
    state = generator.state_dict()
    assert state["open_tasks"] == [3, 4, 5, 6]  # in flight; their places in the dataset, not the tasks

    restored = _generator(_Loader(tasks, start=7), **tables)  # the cursor is past everything that was sent out
    _wire_fake_vllm(restored, monkeypatch, _sample)
    restored.load_state_dict(state)

    second, _, newly_dispatched, _ = restored.generate_samples()
    assert [sample.group_ids[0] for sample in second] == ["p3", "p4", "p5"]
    assert newly_dispatched == 7  # the four open tasks, then p7-p9 to keep five running
    assert restored.state_dict()["open_tasks"] == [6, 7, 8, 9]

    skipping = _generator(_Loader(tasks, start=7), **tables, ckpt=dict(open_tasks="skip"))
    _wire_fake_vllm(skipping, monkeypatch, _sample)
    skipping.load_state_dict(state)
    third, *_ = skipping.generate_samples()
    assert [sample.group_ids[0] for sample in third] == ["p7", "p8", "p9"]


def test_a_resumed_task_goes_on_as_the_group_whose_sessions_are_saved(monkeypatch):
    """A checkpoint names each open task's group. A resume that reuses saved sessions sends it out as that group."""
    tasks = [
        TaskSpec(
            instruction=f"Do p{i}.",
            runtime={"image": "fake"},
            agent=[{"harness": "pi"}, {"harness": "codex"}, {"harness": "hermes"}],
            evaluator={"strategy": "session_completed"},
        )
        for i in range(4)
    ]

    def generator_over(loader, open_tasks="reuse"):
        sent = []  # (request, whether the gateway was told to reuse saved sessions)
        run_task = lambda request, reuse_saved=False: sent.append((request, reuse_saved)) or request  # noqa: E731
        finished = lambda: generator._sent[0] - 2 * len(generator._inflight_rollouts)  # noqa: E731
        gateway = SimpleNamespace(
            run_task=SimpleNamespace(remote=run_task), finished_sessions=SimpleNamespace(remote=finished)
        )
        generator = _generator(
            loader,
            gateways=[gateway],
            rollout=dict(batch_size=1, n_samples_per_task=2, vllm_generate_batch_size=4, session_timeout=60.0),
            algo=dict(dynamic_filtering_enable=False),
            ckpt=dict(open_tasks=open_tasks),
        )
        generator.sent = sent
        generator._process_task_result = lambda request, _max_length: [
            (_sample(request.task_id, rollout_ids=[f"{request.task_id}-{session}"]), None) for session in range(2)
        ]
        return generator

    monkeypatch.setattr(
        samples_generator.ray, "wait", lambda handles, num_returns=1, timeout=None: ([handles[0]], list(handles[1:]))
    )
    monkeypatch.setattr(samples_generator.ray, "get", lambda handle: handle)

    generator = generator_over(_Loader(tasks))
    generator.generate_samples()
    first = {request.instruction: request for request, _ in generator.sent}
    state = generator.state_dict()
    assert state["open_tasks"] == [1, 2, 3]
    assert state["open_groups"] == {i: first[f"Do p{i}."].task_id for i in (1, 2, 3)}

    restored = generator_over(_Loader(tasks, start=4))
    restored.load_state_dict(state)
    restored.generate_samples()
    assert [(request.task_id, request.agent, reuse) for request, reuse in restored.sent] == [
        (first[f"Do p{i}."].task_id, first[f"Do p{i}."].agent, True) for i in (1, 2, 3)
    ]  # the same group and the agent its sessions ran
    assert restored.state_dict()["open_groups"] == {i: first[f"Do p{i}."].task_id for i in (2, 3)}

    # A checkpoint that names no groups, or a run that runs its open tasks from the start, starts new groups.
    for state_then, open_tasks in (({"open_tasks": [1, 2, 3]}, "reuse"), (state, "rerun")):
        plain = generator_over(_Loader(tasks, start=4), open_tasks)
        plain.load_state_dict(state_then)
        plain.generate_samples()
        assert all(not reused for _, reused in plain.sent)
        assert not {request.task_id for request, _ in plain.sent} & set(state["open_groups"].values())


def test_a_finished_group_stays_open_until_its_batch_is_handed_over(monkeypatch):
    """A group that finished beyond the batch is not trained yet: a resume runs it again."""
    tasks = [f"p{i}" for i in range(6)]
    generator = _generator(
        _Loader(tasks),
        rollout=dict(batch_size=2, n_samples_per_task=1, vllm_generate_batch_size=4),
        algo=dict(dynamic_filtering_enable=False),
    )
    _wire_fake_vllm(generator, monkeypatch, _sample)
    # Three groups finish at once, one more than the batch takes.
    monkeypatch.setattr(
        samples_generator.ray, "wait", lambda handles, num_returns=1, timeout=None: (handles[:3], list(handles[3:]))
    )

    first, *_ = generator.generate_samples()
    assert [sample.group_ids[0] for sample in first] == ["p0", "p1"]
    assert generator.state_dict()["open_tasks"] == [2, 3]  # p2 finished and waits; p3 is in flight

    second, *_ = generator.generate_samples()
    assert [sample.group_ids[0] for sample in second] == ["p2", "p3"]
    assert generator.state_dict()["open_tasks"] == [4, 5]


@pytest.mark.parametrize("dynamic_filtering", [False, True])
def test_a_group_that_lost_a_rollout_is_dropped_whole(monkeypatch, dynamic_filtering):
    """Each accepted group brings n_samples_per_task rollouts, so a batch divides over the training GPUs."""
    generator = _generator(rollout=dict(n_samples_per_task=2), algo=dict(dynamic_filtering_range=(0.0, 1.0)))
    kept = _sample("group", rollout_ids=["a"], scores=torch.tensor([0.5]))
    monkeypatch.setattr(samples_generator.ray, "get", lambda _: [(kept, None), (None, "no_action_tokens")])
    generator._process_task_result = lambda result, _max_length: result
    drop_counts, score_stats = defaultdict(int), defaultdict(float)

    assert generator._filter_group(object(), dynamic_filtering, drop_counts, score_stats) == []
    assert drop_counts == {"no_action_tokens": 1, "incomplete_group": 1} and not score_stats


def test_with_routing_replay_a_sample_carries_the_experts_of_its_trained_tokens():
    trace = {
        "prompt_ids": [1, 2],
        "response_ids": [3, 4, 5],
        "loss_mask": [1, 1, 1],
        "response_logprobs": [-0.1, -0.2, -0.3],
        "reward": 1.0,
    }
    rows = np.arange(5 * 2 * 3, dtype=np.uint8).reshape(5, 2, 3)  # [tokens, layers, experts]
    generator = _generator(actor={"routing_replay": True})

    [(experience, drop_reason)] = generator._process_task_result(
        _task_result([trace | {"routed_experts": rows}]), max_length=4
    )
    assert drop_reason is None
    assert experience.routed_experts.shape == (1, 2, 3, 4)  # time last, cut with the tokens
    assert experience.routed_experts[0].permute(2, 0, 1).tolist() == rows[:4].tolist()
    assert "routed_experts" in experience.HEAVY_FIELDS

    for lacking in (trace, trace | {"routed_experts": rows[:4]}):
        assert generator._process_task_result(_task_result([lacking]), max_length=4) == [(None, "no_routed_experts")]
    [(experience, _)] = _generator()._process_task_result(_task_result([trace]), max_length=4)
    assert experience.routed_experts is None


def _unreachable_gateway(failures, sleeps, monkeypatch):
    """Two gateways whose calls are their own results; the second is unreachable for its first ``failures`` calls."""
    from ray.exceptions import ActorUnavailableError

    made = []  # the gateway of every call, in order

    def gateway(index):
        return SimpleNamespace(resume=SimpleNamespace(remote=lambda: made.append(index) or (index, made.count(index))))

    def get(calls):
        for index, number in calls if isinstance(calls, list) else [calls]:
            if index == 1 and number <= failures:
                raise ActorUnavailableError("connection attempt timed out", None)
        return calls

    monkeypatch.setattr(samples_generator.ray, "get", get)
    monkeypatch.setattr(samples_generator.time, "sleep", sleeps.append)
    return [gateway(0), gateway(1)], made


def test_a_gateway_that_was_not_reached_is_asked_again_and_the_others_are_not(monkeypatch):
    sleeps = []
    gateways, made = _unreachable_gateway(2, sleeps, monkeypatch)

    assert samples_generator.call_gateways(gateways, "resume") == [(0, 1), (1, 3)]
    assert made == [0, 1, 1, 1]
    assert sleeps == [5.0, 10.0]


def test_a_gateway_that_is_never_reached_ends_the_call(monkeypatch):
    from ray.exceptions import ActorUnavailableError

    sleeps = []
    gateways, made = _unreachable_gateway(99, sleeps, monkeypatch)

    with pytest.raises(ActorUnavailableError):
        samples_generator.call_gateways(gateways, "resume", attempts=3)
    assert made == [0, 1, 1, 1]
    assert sleeps == [5.0, 10.0]
