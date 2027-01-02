# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

from types import SimpleNamespace

import numpy as np
import pytest
import torch
from PIL import Image

from minebrew.task import SessionResult
from minebrew.trainer.algorithm.experience import Experience
from minebrew.trainer.rollout.samples import SampleMaker


@pytest.fixture(autouse=True)
def tensors_stay_in_the_sample(monkeypatch):
    monkeypatch.setattr(Experience, "offload", lambda self: self)


def _make(traces, *, max_len=16, routing_replay=False, tokenizer=None, metadata=None, **session):
    """The outcome of a session with ``traces``."""
    maker = SampleMaker(
        "model",
        max_len=max_len,
        train_max_len=None,
        routing_replay=routing_replay,
        language_model_only=False,
        use_fast_tokenizer=True,
    )
    maker.tokenizer = tokenizer or SimpleNamespace()
    trajectory = {"status": "COMPLETED", "traces": traces, "metadata": metadata or {}}
    fields = {"session_id": "session-1", "task_id": "task-1", "status": "COMPLETED", "timing": {"run_ms": 15.0}}
    return maker(SessionResult.model_validate({**fields, "trajectory": trajectory, **session}), "Fix the program")


def test_single_turn_trace_becomes_exact_experience():
    traces = [
        {
            "prompt_ids": [10, 11],
            "response_ids": [20, 21],
            "loss_mask": [1, 1],
            "response_logprobs": [-0.1, -0.2],
            "reward": 0.75,
            "finish_reason": "length",
        }
    ]

    [experience] = _make(traces).samples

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
    traces = [
        {
            "prompt_ids": [1, 2],
            "response_ids": [3, 4, 5],
            "loss_mask": [1, 1, 1],
            "response_logprobs": [-0.1, -0.2, -0.3],
            "reward": 1.0,
        }
    ]

    [experience] = _make(traces, max_len=4).samples

    assert experience.sequences.tolist() == [[1, 2, 3, 4]]
    assert experience.response_length.item() == 2
    assert experience.truncated.item() is True
    assert experience.info["response_clip_ratio"].item() is True
    assert experience.info["context_length"].item() == 5  # the rollout's full context, not the trained cut


def test_vlm_trace_rejects_truncation_that_drops_media():
    traces = [
        {
            "prompt_ids": [1, 2, 9],
            "response_ids": [3],
            "loss_mask": [1],
            "response_logprobs": [-0.1],
            "reward": 1.0,
            "media_paths": ["unused.png"],
        }
    ]

    outcome = _make(traces, max_len=2, tokenizer=SimpleNamespace(image_token_id=9))

    assert (outcome.samples, outcome.dropped) == ([], ["vlm_truncation"])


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
    traces = [
        {
            "prompt_ids": [1, 9],
            "response_ids": [2, 3],
            "loss_mask": [1, 1],
            "response_logprobs": [-0.1, -0.2],
            "reward": 1.0,
            "media_paths": [str(image_path)],
        }
    ]

    [experience] = _make(traces, tokenizer=tokenizer).samples

    torch.testing.assert_close(experience.mm_train_inputs[0]["pixel_values"], torch.ones(1, 3, 4, 4))
    assert experience.info["image_tokens"].item() == 1


def test_multiturn_tool_result_tokens_stay_masked():
    traces = [
        {
            "prompt_ids": [1, 2],
            "response_ids": [3, 4, 50, 5],
            "loss_mask": [1, 1, 0, 1],
            "response_logprobs": [-0.1, -0.2, 0.0, -0.3],
            "reward": 1.0,
        }
    ]

    [experience] = _make(traces).samples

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

    outcome = _make(traces)
    experiences = outcome.samples

    assert len(experiences) == 2 and outcome.dropped == ["empty_prompt_tokens"]
    assert {experience.group_ids[0] for experience in experiences} == {"task-1"}
    assert {experience.rollout_ids[0] for experience in experiences} == {"session-1"}
    assert {experience.info["session/turns"].item() for experience in experiences} == {5}


def test_tags_every_trace_with_its_session_evaluation_whatever_the_evaluator():
    traces = [
        {"prompt_ids": [1], "response_ids": [2], "loss_mask": [1], "response_logprobs": [-0.1], "reward": reward}
        for reward in (1.2, 0.8)
    ]
    evaluation = {"strategy": "any_evaluator", "outcome_reward": 1.0, "metrics": {"judge": 0.2}}
    calls = {"completions_total": 2, "completions_merged": 2}

    outcome = _make(traces, metadata={"evaluation": evaluation, "reconstruction_stats": calls})

    assert (outcome.reward, outcome.calls) == (1.0, calls)
    for experience, reward in zip(outcome.samples, [1.2, 0.8], strict=True):
        assert experience.info["evaluation/outcome_reward"].item() == 1.0
        assert experience.info["evaluation/judge"].item() == pytest.approx(0.2)
        assert experience.rewards.item() == pytest.approx(reward)


def test_conversion_keeps_rewarded_trace_from_failed_session():
    traces = [
        {
            "prompt_ids": [1],
            "response_ids": [2],
            "loss_mask": [1],
            "response_logprobs": [-0.1],
            "reward": 0.0,
        }
    ]

    [experience] = _make(traces, status="ERROR", error="agent exited 1").samples

    assert experience.rewards.item() == 0.0


@pytest.mark.parametrize("status", ["COMPLETED", "ERROR", "TIMEOUT"])
def test_session_without_traces_is_counted_by_status(status):
    assert _make([], status=status).dropped == [f"no_traces_{status.lower()}"]


def test_with_routing_replay_a_sample_carries_the_experts_of_its_trained_tokens():
    trace = {
        "prompt_ids": [1, 2],
        "response_ids": [3, 4, 5],
        "loss_mask": [1, 1, 1],
        "response_logprobs": [-0.1, -0.2, -0.3],
        "reward": 1.0,
    }
    rows = np.arange(5 * 2 * 3, dtype=np.uint8).reshape(5, 2, 3)  # [tokens, layers, experts]

    [experience] = _make([trace | {"routed_experts": rows}], max_len=4, routing_replay=True).samples
    assert experience.routed_experts.shape == (1, 2, 3, 4)  # time last, cut with the tokens
    assert experience.routed_experts[0].permute(2, 0, 1).tolist() == rows[:4].tolist()
    assert "routed_experts" in experience.HEAVY_FIELDS

    for lacking in (trace, trace | {"routed_experts": rows[:4]}):
        assert _make([lacking], max_len=4, routing_replay=True).dropped == ["no_routed_experts"]
    [experience] = _make([trace], max_len=4).samples
    assert experience.routed_experts is None
