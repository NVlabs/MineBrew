# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

import re
import sys
import types

import pytest

from molt.cli.train_rl_ray import _ray_runtime_env_vars, parse_args


def _parse(*extra_args: str):
    return parse_args(
        [
            "--actor.model_name_or_path",
            "unused",
            "--vllm.num_engines",
            "1",
            "--vllm.tool_call_parser",
            "qwen3_coder",
            *extra_args,
        ]
    )


def test_partial_rollout_requires_logprob_correction():
    with pytest.raises(ValueError, match="Set --algo.advantage.is_correction_level"):
        _parse("--train.partial_rollout_enable")


def test_corrected_partial_rollout_passes_cli_gate(capsys):
    args = _parse("--train.partial_rollout_enable", "--algo.advantage.is_correction_level", "geo")

    assert args.train.partial_rollout_enable
    assert "Per-token IS is correcting those off-policy tokens" in capsys.readouterr().out


def test_vlm_passes_the_polar_cli_gate():
    args = _parse("--data.max_images_per_prompt", "1", "--vllm.moe_backend", "triton")

    assert args.data.max_images_per_prompt == 1
    assert args.fsdp.packing_samples is False


@pytest.mark.parametrize("estimator,samples", [("flashreinforce", 1), ("dr_grpo", 16)])
def test_flashreinforce_accepts_async_advantage_and_loss_combinations(estimator, samples):
    args = _parse(
        "--actor.loss_mode",
        "flashreinforce",
        "--algo.advantage.estimator",
        estimator,
        "--rollout.n_samples_per_prompt",
        str(samples),
        "--algo.kl.init_coef",
        "0",
        "--train.steps_per_rollout",
        "1",
        "--train.micro_batch_size",
        "1",
        "--train.async_queue_size",
        "2",
        "--train.partial_rollout_enable",
    )
    assert args.algo.advantage.estimator == estimator


@pytest.mark.parametrize(
    "extra,message",
    [
        (("--actor.flash_kl_threshold", "nan"), "nonnegative KL threshold"),
        (("--rollout.n_samples_per_prompt", "8"), "one rollout per prompt"),
        (("--algo.advantage.estimator", "dr_grpo"), "requires n_samples_per_prompt > 1"),
        (("--algo.advantage.estimator", "reinforce"), "group-centered dr_grpo"),
        (("--algo.advantage.is_correction_level", "token"), "its own IS correction"),
        (("--rollout.top_p", "0.9"), "use --rollout.top_p 1.0"),
    ],
)
def test_flashreinforce_rejects_incompatible_configuration(extra, message):
    with pytest.raises((ValueError, AssertionError), match=re.escape(message)):
        _parse(
            "--actor.loss_mode",
            "flashreinforce",
            "--algo.advantage.estimator",
            "flashreinforce",
            "--algo.kl.init_coef",
            "0",
            "--train.steps_per_rollout",
            "1",
            "--train.micro_batch_size",
            "1",
            *extra,
        )


def test_steps_per_rollout_derives_the_train_batch_size():
    # The default rollout batch is 1024 prompts with one sample each.
    assert _parse("--train.steps_per_rollout", "2").train.batch_size == 512
    assert _parse("--train.steps_per_rollout", "2", "--train.batch_size", "512").train.batch_size == 512


@pytest.mark.parametrize(
    "extra,message",
    [
        (("--train.steps_per_rollout", "2", "--train.batch_size", "7"), "which derives 512"),
        (("--train.steps_per_rollout", "1", "--train.max_epochs", "2"), "requires --train.max_epochs 1"),
        (("--train.steps_per_rollout", "0"), "must be positive"),
    ],
)
def test_steps_per_rollout_rejects_conflicts(extra, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        _parse(*extra)


def test_gateway_stage_workers_default_to_the_run_stage_size():
    rollout = _parse("--rollout.gateway_concurrency", "32", "--rollout.gateway_init_workers", "8").rollout

    assert (rollout.gateway_init_workers, rollout.gateway_concurrency, rollout.gateway_postrun_workers) == (8, 32, 32)
    assert (rollout.gateway_advertise_host, rollout.gateway_port) == (None, 0)


@pytest.mark.parametrize(
    "extra,message",
    [
        (("--rollout.gateway_postrun_workers", "0"), "worker counts must be positive"),
        (("--rollout.gateway_count", "4", "--rollout.gateway_port", "65533"), "every gateway's port"),
    ],
)
def test_gateway_settings_are_validated(extra, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        _parse(*extra)


def test_dynamic_batching_does_not_require_sequence_packing():
    assert _parse("--train.dynamic_batch_enable").train.dynamic_batch_enable


@pytest.mark.parametrize(
    "extra_args",
    [
        ("--eval.harbor", "harbor run -d tb"),
        ("--eval.dataset", "tb.jsonl"),
        ("--rollout.task_spec", "task.yaml"),
        ("--rollout.micro_batch_size", "1"),
        ("--rollout.max_tokens_per_gpu", "1"),
        ("--rollout.timeout_reward", "0"),
        ("--train.agent_path", "unused"),
        ("--train.routing_replay",),
        ("--algo.advantage.estimator", "on_policy_distill"),
    ],
)
def test_removed_rollout_configuration_is_rejected(extra_args, capsys):
    with pytest.raises(SystemExit):
        _parse(*extra_args)

    stderr = capsys.readouterr().err
    assert "unrecognized arguments" in stderr or "invalid choice" in stderr


def test_ray_runtime_env_forwards_settings(monkeypatch):
    expected = {
        "NCCL_CUMEM_ENABLE": "0",
        "NCCL_P2P_DISABLE": "1",
        "VLLM_ALLREDUCE_USE_SYMM_MEM": "0",
        "VLLM_USE_NCCL_SYMM_MEM": "0",
        "NVIDIA_API_KEY": "test-judge-key",
        "VLLM_CACHE_ROOT": "/raid/cache/vllm",
        "TRITON_CACHE_DIR": "/raid/cache/triton",
        "TORCHINDUCTOR_CACHE_DIR": "/raid/cache/inductor",
        "CUDA_CACHE_PATH": "/raid/cache/cuda",
        "FLASHINFER_CUBIN_DIR": "/raid/cache/flashinfer",
        "E2B_API_KEY": "test-sandbox-key",
        "E2B_API_URL": "http://agentenv:3000",
        "E2B_SANDBOX_URL": "http://agentenv:3000",
    }
    for name, value in expected.items():
        monkeypatch.setenv(name, value)

    env_vars = _ray_runtime_env_vars()

    assert {name: env_vars[name] for name in expected} == expected


def test_ray_runtime_env_omits_empty_optional_settings(monkeypatch):
    for name in ("HF_HOME", "NVIDIA_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    env_vars = _ray_runtime_env_vars()

    assert not {"HF_HOME", "NVIDIA_API_KEY"} & env_vars.keys()


def test_polar_gateways_wrap_vllm_weight_update(monkeypatch):
    try:
        import vllm
    except ModuleNotFoundError:
        vllm = types.ModuleType("vllm")
        vllm.__version__ = "0.27.1"
        vllm.AsyncEngineArgs = type("AsyncEngineArgs", (), {})
        vllm.AsyncLLMEngine = type("AsyncLLMEngine", (), {})
        monkeypatch.setitem(sys.modules, "vllm", vllm)
    if "ray.util.queue" not in sys.modules:
        ray_queue = types.ModuleType("ray.util.queue")
        ray_queue.Queue = type("Queue", (), {})
        monkeypatch.setitem(sys.modules, "ray.util.queue", ray_queue)

    from molt.trainer import rl_trainer

    events = []

    class RemoteCall:
        def __init__(self, name):
            self.name = name

        def remote(self, *_args):
            events.append((self.name, *_args) if _args else self.name)
            return self.name

    gateway = types.SimpleNamespace(
        pause=RemoteCall("gateway_pause"),
        resume=RemoteCall("gateway_resume"),
    )
    metadata = getattr(rl_trainer.TrainingActor, "__ray_metadata__", None)
    actor_class = metadata.modified_class if metadata else rl_trainer.TrainingActor
    actor = object.__new__(actor_class)
    actor.vllm_lock = types.SimpleNamespace(
        acquire=RemoteCall("lock_acquire"),
        release=RemoteCall("lock_release"),
    )
    actor.polar_gateways = [gateway]
    actor.vllm_engines = []
    actor._prefix_caching_enabled = True

    monkeypatch.setattr(rl_trainer.ray, "get", lambda value: value)
    monkeypatch.setattr(
        rl_trainer,
        "batch_vllm_engine_call",
        lambda _engines, method: events.append(method),
    )
    monkeypatch.setattr(
        rl_trainer.BaseRLTrainer,
        "broadcast_to_vllm",
        lambda _actor: events.append("broadcast"),
    )

    actor.broadcast_to_vllm()

    assert events == [
        "lock_acquire",
        "pause_generation",
        "gateway_pause",
        "broadcast",
        "reset_prefix_cache",
        "resume_generation",
        "gateway_resume",
        "lock_release",
    ]


def test_training_stops_at_computed_max_steps():
    from molt.trainer import rl_trainer

    metadata = getattr(rl_trainer.TrainingActor, "__ray_metadata__", None)
    actor_class = metadata.modified_class if metadata else rl_trainer.TrainingActor
    actor = object.__new__(actor_class)
    payloads = iter([("samples", {}, {}, 0.0, 0.0), "done"])
    actor.rollout_queue = types.SimpleNamespace(get=lambda **_kwargs: next(payloads))
    released = []
    actor.rollout_slots = types.SimpleNamespace(put=lambda value, **_kwargs: released.append(value))
    actor.max_steps = 10
    actor.args = types.SimpleNamespace()
    actor.train_step = lambda *_args: pytest.fail("surplus rollout was trained")

    actor.fit(global_step=10)

    assert released == [10]


@pytest.mark.parametrize("max_steps,start,expected", [(2, 0, 2), (312, 0, 3), (12, 11, 12)])
def test_training_limit_and_dataset_end_save_resumable_final_state(monkeypatch, max_steps, start, expected):
    from molt.trainer import rl_trainer

    metadata = getattr(rl_trainer.TrainingActor, "__ray_metadata__", None)
    actor_class = metadata.modified_class if metadata else rl_trainer.TrainingActor
    actor = object.__new__(actor_class)
    payloads = iter([
        ("samples", {"data_loader_state_dict": {"position": i}}, {}, 0.0, 0.0)
        for i in range(3)
    ] + ["done"])
    actor.rollout_queue = types.SimpleNamespace(get=lambda **_kwargs: next(payloads))
    actor.rollout_slots = types.SimpleNamespace(put=lambda *_args, **_kwargs: None)
    actor.max_steps = max_steps
    actor.args = types.SimpleNamespace(ckpt=types.SimpleNamespace(save_steps=25))
    actor.critic_model_group = None
    history = [0.125] * min(start, 8)
    actor.reward_history = list(history)
    actor.train_step = lambda samples, step: ({"rollout/reward_mean": 0.25}, step + 1)
    logged = []
    actor.save_logs_and_checkpoints = lambda step, status, state: logged.append((step, dict(status)))
    saves = []
    actor.actor_model_group = types.SimpleNamespace(async_run_method=lambda **kwargs: saves.append(kwargs) or [])
    monkeypatch.setattr(rl_trainer.ray, "get", lambda refs: None)

    actor.fit(global_step=start)

    assert len(saves) == 1
    assert saves[0]["tag"] == f"global_step{expected}"
    assert saves[0]["client_states"]["global_step"] == expected
    assert saves[0]["client_states"]["data_loader_state_dict"] == {"position": expected - start - 1}
    assert saves[0]["client_states"]["reward_history"] == (history + [0.25] * (expected - start))[-8:]
    if expected == 12:
        assert logged[-1][1]["rollout/reward_ma8"] == (7 * 0.125 + 0.25) / 8
    else:
        assert all("rollout/reward_ma8" not in status for _, status in logged)
