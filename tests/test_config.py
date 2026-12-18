# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

import re
import tomllib
from datetime import date, datetime, time

import pytest

from minebrew import config
from minebrew.config import reference
from minebrew.config.load import merge

# A run with its GPU split and its loss written out: nothing here is derived, so each test changes one thing.
MODEL = """
[actor]
model_name_or_path = "unused"
loss_mode = "ppo"
num_nodes = 1
num_gpus_per_node = 8

[vllm]
num_engines = 1
tool_call_parser = "qwen3_coder"

[fsdp]
cp_size = 1
"""


def _build(**tables):
    return config.build(merge(tomllib.loads(MODEL), tables))


def _files(tmp_path, *texts):
    paths = [tmp_path / f"{index}.toml" for index in range(len(texts) + 1)]
    for path, text in zip(paths, (MODEL, *texts)):
        path.write_text(text)
    return paths


def test_partial_rollout_requires_logprob_correction():
    with pytest.raises(SystemExit, match="set algo.advantage.is_correction_level"):
        _build(train={"partial_rollout_enable": True})


def test_corrected_partial_rollout_passes_the_check():
    cfg = _build(train={"partial_rollout_enable": True}, algo={"advantage": {"is_correction_level": "geo"}})

    assert cfg.train.partial_rollout_enable


def test_vlm_passes_the_check():
    cfg = _build(data={"max_images_per_prompt": 1}, fsdp={"packing_samples": True})

    assert cfg.data.max_images_per_prompt == 1
    assert cfg.fsdp.packing_samples is False


@pytest.mark.parametrize("estimator,samples", [("batch_mean", 1), ("dr_grpo", 16)])
def test_unclipped_is_accepts_async_advantage_and_loss_combinations(estimator, samples):
    cfg = _build(
        actor={"loss_mode": "unclipped_is"},
        algo={"advantage": {"estimator": estimator}, "kl": {"init_coef": 0}},
        rollout={"n_samples_per_task": samples},
        train={"steps_per_rollout": 1, "micro_batch_size": 1, "async_queue_size": 2, "partial_rollout_enable": True},
    )
    assert cfg.algo.advantage.estimator == estimator


@pytest.mark.parametrize(
    "extra,message",
    [
        ({"actor": {"rollout_kl_gate": float("nan")}}, "actor.rollout_kl_gate and actor.token_kl_penalty >= 0"),
        ({"actor": {"token_kl_penalty": -1}}, "actor.rollout_kl_gate and actor.token_kl_penalty >= 0"),
        ({"rollout": {"n_samples_per_task": 8}}, "batch_mean needs rollout.n_samples_per_task = 1"),
        ({"algo": {"advantage": {"estimator": "dr_grpo"}}}, "dr_grpo compares the rollouts of a task"),
        ({"algo": {"advantage": {"estimator": "reinforce"}}}, "estimator batch_mean or dr_grpo"),
        ({"algo": {"advantage": {"is_correction_level": "token"}}}, "unclipped_is carries its own correction"),
        ({"rollout": {"top_p": 0.9}}, "rollout.top_p 0.9 biases the rollout log-probs"),
        ({"train": {"steps_per_rollout": 2}}, "unclipped_is takes one full-batch update"),
    ],
)
def test_unclipped_is_rejects_incompatible_configuration(extra, message):
    tables = {
        "actor": {"loss_mode": "unclipped_is"},
        "algo": {"advantage": {"estimator": "batch_mean"}, "kl": {"init_coef": 0}},
        "train": {"steps_per_rollout": 1, "micro_batch_size": 1},
    }
    with pytest.raises(SystemExit, match=re.escape(message)):
        _build(**merge(tables, extra))


def test_steps_per_rollout_derives_the_train_batch_size():
    # The default rollout batch is 1024 prompts with one sample each.
    assert _build(train={"steps_per_rollout": 2}).train.batch_size == 512
    assert _build(train={"steps_per_rollout": 2, "batch_size": 512}).train.batch_size == 512


@pytest.mark.parametrize(
    "train,message",
    [
        ({"steps_per_rollout": 2, "batch_size": 7}, "which derives 512"),
        ({"steps_per_rollout": 1, "max_epochs": 2}, "needs train.max_epochs = 1"),
        ({"steps_per_rollout": 0}, "must be positive"),
    ],
)
def test_steps_per_rollout_rejects_conflicts(train, message):
    with pytest.raises(SystemExit, match=re.escape(message)):
        _build(train=train)


def test_a_step_that_does_not_divide_over_the_data_parallel_groups_is_rejected_at_launch():
    # 64 groups of 16 on 14 nodes of 8 context-parallel GPUs: the trainer refused it 19 minutes into the job.
    layout = {"actor": {"num_nodes": 14}, "fsdp": {"cp_size": 8}, "train": {"steps_per_rollout": 1}}
    with pytest.raises(SystemExit, match="1024 samples a step do not divide over 14 data-parallel groups"):
        _build(**layout, rollout={"n_samples_per_task": 16, "batch_size": 64})

    assert _build(**layout, rollout={"n_samples_per_task": 16, "batch_size": 63}).train.batch_size == 1008


def test_gateway_stage_workers_default_to_the_run_stage_size():
    rollout = _build(rollout={"gateway_concurrency": 32, "gateway_init_workers": 8}).rollout

    assert (rollout.gateway_init_workers, rollout.gateway_concurrency, rollout.gateway_postrun_workers) == (8, 32, 32)
    assert (rollout.gateway_advertise_host, rollout.gateway_port) == (None, 0)


@pytest.mark.parametrize(
    "rollout,message",
    [
        ({"gateway_postrun_workers": 0}, "worker counts must be positive"),
        ({"gateway_count": 4, "gateway_port": 65533}, "every gateway's port"),
    ],
)
def test_gateway_settings_are_validated(rollout, message):
    with pytest.raises(SystemExit, match=re.escape(message)):
        _build(rollout=rollout)


def test_open_tasks_run_again_by_default_and_saved_sessions_are_not_reused_with_routing_replay():
    assert _build().ckpt.open_tasks == "rerun"
    assert _build(ckpt={"open_tasks": "reuse"}).ckpt.open_tasks == "reuse"
    with pytest.raises(SystemExit, match="a saved session holds no routed experts"):
        _build(ckpt={"open_tasks": "reuse"}, actor={"routing_replay": True})
    with pytest.raises(SystemExit, match="ckpt.open_tasks: Input should be 'skip', 'rerun' or 'reuse'"):
        _build(ckpt={"open_tasks": "warm"})


def test_the_hf_snapshot_is_exported_with_a_resumable_checkpoint():
    with pytest.raises(SystemExit, match="multiple of ckpt.save_steps"):
        _build(ckpt={"dcp_max_num": 2, "max_num": 5, "save_steps": 4, "save_hf_steps": 10})


def test_dynamic_batching_does_not_require_sequence_packing():
    assert _build(train={"dynamic_batch_enable": True}).train.dynamic_batch_enable


def test_unset_keys_take_their_value_from_other_keys():
    cfg = _build(ckpt={"max_num": 7}, rollout={"batch_size": 48})

    # 32 sessions on the one engine, which is fewer than the 48 groups of a step.
    assert (cfg.ckpt.dcp_max_num, cfg.rollout.vllm_generate_batch_size, cfg.train.batch_size) == (7, 32, 128)


@pytest.mark.parametrize(
    "tables",
    [
        {"eval": {"harbor": "harbor run -d tb"}},
        {"eval": {"dataset": "tb.jsonl"}},
        {"rollout": {"task_spec": "task.yaml"}},
        {"rollout": {"micro_batch_size": 1}},
        {"rollout": {"max_tokens_per_gpu": 1}},
        {"rollout": {"timeout_reward": 0}},
        {"train": {"agent_path": "unused"}},
        {"train": {"routing_replay": True}},
        {"fsdp": {"pp_size": 1}},
        {"algo": {"advantage": {"estimator": "on_policy_distill"}}},
    ],
)
def test_removed_rollout_configuration_is_rejected(tables):
    with pytest.raises(SystemExit, match="no such key|Input should be"):
        _build(**tables)


@pytest.mark.parametrize(
    "tables,message",
    [
        ({"rollout": {"batchsize": 8}}, "rollout.batchsize: no such key. Did you mean rollout.batch_size?"),
        ({"rolout": {"batch_size": 8}}, "rolout: no such key. Did you mean rollout?"),
        ({"algo": {"kl": {"init_coeff": 0}}}, "algo.kl.init_coeff: no such key. Did you mean algo.kl.init_coef?"),
        ({"runtime": {"backnd": "docker"}}, "runtime.backnd: no such key. Did you mean runtime.backend?"),
        ({"agent": {"harnes": "pi"}}, "agent.harnes: no such key. Did you mean agent.harness?"),
    ],
)
def test_a_typo_names_the_key_that_was_meant(tables, message):
    with pytest.raises(SystemExit, match=re.escape(message)):
        _build(**tables)


@pytest.mark.parametrize(
    "agent,problem",
    [
        ({"harness": "pi", "modl_name": "x"}, "agent.modl_name: no such key. Did you mean agent.model_name?"),
        ([{"harness": "pi"}, {"harness": "pi", "enb": {}}], "agent.1.enb: no such key. Did you mean agent.1.env?"),
        ({"model_name": "x"}, "agent.harness: required, and not set in any file"),
    ],
)
def test_a_mistake_in_the_agent_table_is_named_once_under_the_key_as_written(agent, problem):
    with pytest.raises(SystemExit) as error:
        _build(agent=agent)

    assert str(error.value) == f"The config has 1 problem(s):\n  {problem}"


def test_an_optimizer_table_keeps_the_learning_rate_it_does_not_set():
    cfg = _build(actor={"adam": {"weight_decay": 0.1}}, critic={"adam": {"betas": [0.9, 0.99]}})

    assert (cfg.actor.adam.lr, cfg.actor.adam.weight_decay) == (1e-6, 0.1)
    assert (cfg.critic.adam.lr, cfg.critic.adam.betas) == (5e-6, (0.9, 0.99))
    assert (_build().actor.adam.lr, _build().critic.adam.lr) == (1e-6, 5e-6)


def test_every_problem_is_named_by_its_key_at_once():
    with pytest.raises(SystemExit) as error:
        config.build({"actor": {"model_name_or_path": "unused"}, "rollout": {"batchsize": 8}})

    assert str(error.value) == (
        "The config has 2 problem(s):\n"
        "  vllm: required, and not set in any file\n"
        "  rollout.batchsize: no such key. Did you mean rollout.batch_size?"
    )


def test_a_later_file_wins_over_an_earlier_one(tmp_path):
    files = _files(tmp_path, "[rollout]\nbatch_size = 16\ntemperature = 0.7\n", "[rollout]\nbatch_size = 32\n")

    rollout = config.load(files).rollout

    assert (rollout.batch_size, rollout.temperature) == (32, 0.7)


def test_an_override_wins_over_the_files(tmp_path):
    files = _files(tmp_path, "[rollout]\nbatch_size = 16\ntemperature = 0.7\n")

    cfg = config.load(files, ["--rollout.batch_size", "32", "--ckpt.load_enable", "--rollout.forward_env", "A", "B"])

    assert (cfg.rollout.batch_size, cfg.rollout.temperature) == (32, 0.7)
    assert cfg.ckpt.load_enable and cfg.rollout.forward_env == ["A", "B"]


def test_one_value_typed_for_a_list_key_is_a_list(tmp_path):
    typed = ["--rollout.forward_env", "NVIDIA_API_KEY", "--debug.grad_stats_filter=lm_head"]
    typed += ["--runtime.volumes", "/a:/a", "--agent.model_name", "policy"]

    cfg = config.load(_files(tmp_path, '[agent]\nharness = "pi"\n'), typed)

    assert (cfg.rollout.forward_env, cfg.debug.grad_stats_filter) == (["NVIDIA_API_KEY"], ["lm_head"])
    assert (cfg.runtime.volumes, cfg.agent.model_name) == (["/a:/a"], "policy")


def test_what_out_places_is_no_key_of_a_file_or_of_the_command_line(tmp_path):
    cfg = config.load(_files(tmp_path), rollout={"save_dir": "/out/rollouts"}, board={"dir": "/out"})
    assert (cfg.rollout.save_dir, cfg.board.dir) == ("/out/rollouts", "/out")

    with pytest.raises(SystemExit, match="^rollout.save_dir is placed by --out: remove it"):
        config.load(_files(tmp_path, '[rollout]\nsave_dir = "/data/rollouts"\n'), rollout={"save_dir": "/out"})
    with pytest.raises(SystemExit, match="^ckpt.path is placed by --out: remove it"):
        config.load(_files(tmp_path), ["--ckpt.path", "/data/state"])
    listed = reference.markdown()
    assert "save_dir" not in listed and "output_dir" not in listed and "task_dataset" in listed


def test_a_built_config_round_trips_through_toml():
    cfg = _build(
        actor={"rollout_kl_gate": float("inf")},
        agent=[
            {"harness": "pi", "settings": {"context_window": 1024}},
            {"harness": "hermes", "env": {"A.B": 'say "hi"\n'}},
        ],
        dataset={"format": "harbor", "path": "data/skill2env"},
        runtime={"prepare": [{"type": "exec", "command": "true"}], "options": {"rootless": True}},
        env={"NCCL_NVLS_ENABLE": "0"},
    )

    tables = tomllib.loads(config.dumps(cfg.model_dump()))

    assert config.build(tables).model_dump() == cfg.model_dump()
    assert "reasoning_parser" not in tables["vllm"]
    assert config.build(_build().model_dump()).agents == []  # a config with no agent comes back as one


@pytest.mark.parametrize(
    "text,harnesses",
    [
        ('[agent]\nharness = "pi"\n', ["pi"]),
        ('[[agent]]\nharness = "pi"\n\n[[agent]]\nharness = "hermes"\n', ["pi", "hermes"]),
        ("", []),
    ],
)
def test_one_agent_table_and_a_pool_of_them_both_give_agents(tmp_path, text, harnesses):
    assert [agent.harness for agent in config.load(_files(tmp_path, text)).agents] == harnesses


@pytest.mark.parametrize(
    "tables,message",
    [
        ({"actor": {"model_name_or_path": ""}}, "actor.model_name_or_path is required"),
        ({"vllm": {"num_engines": 0}}, "vllm.num_engines: Input should be greater than 0"),
        ({"vllm": {"tool_call_parser": ""}}, "vllm.tool_call_parser is required"),
        ({"vllm": {"enable_prefix_caching": True, "mtp_num_speculative_tokens": 1}}, "vllm.enable_prefix_caching"),
        ({"fsdp": {"packing_samples": True, "attn_implementation": "sdpa"}}, "needs fsdp.attn_implementation te"),
        ({"rollout": {"session_timeout": 0}}, "rollout.session_timeout must be positive"),
        ({"rollout": {"batch_size": 4}}, "A step's 4 samples cannot feed 8 GPUs"),
        ({"algo": {"dynamic_filtering_enable": True, "dynamic_filtering_range": [1, 0]}}, "with low < high"),
        ({"algo": {"dynamic_filtering_enable": True}}, "needs rollout.n_samples_per_task > 1"),
        ({"algo": {"advantage": {"estimator": "batch_mean"}}}, "batch_mean needs actor.loss_mode unclipped_is"),
    ],
)
def test_a_combination_that_cannot_run_is_named(tables, message):
    with pytest.raises(SystemExit, match=re.escape(message)):
        _build(**tables)


@pytest.mark.parametrize(
    "tables,message",
    [
        ({"actor": {"dual_clip": 0.5}}, "actor.dual_clip (0.5) must be above 1"),
        ({"actor": {"dual_clip": 1.0}}, "actor.dual_clip (1.0) must be above 1"),
        ({"actor": {"loss_mode": "cispo"}}, "cispo reads the high value of actor.eps_clip_low_high (0.2) as the"),
        ({"actor": {"loss_mode": "gspo", "dual_clip": 3}}, "leave it unset with actor.loss_mode gspo"),
        (
            {"algo": {"advantage": {"is_correction_level": "geo", "is_correction_mode": "clip"}}},
            "is_correction_level geo drops whole sequences: set algo.advantage.is_correction_mode to mask",
        ),
        (
            {"algo": {"advantage": {"is_correction_level": "seq", "is_correction_mode": "trunc"}}},
            "is_correction_level seq drops whole sequences: set algo.advantage.is_correction_mode to mask",
        ),
    ],
)
def test_a_loss_the_actor_would_refuse_once_the_model_has_loaded_is_refused_at_launch(tables, message):
    with pytest.raises(SystemExit, match=re.escape(message)):
        _build(**tables)

    assert _build(**merge(tables, {"rollout": {"only": True}})).rollout.only  # a rollout run builds no loss


def test_the_losses_the_actor_takes_pass_the_check():
    token = {"is_correction_level": "token"}
    assert _build(actor={"dual_clip": 3}).actor.dual_clip == 3
    assert _build(actor={"loss_mode": "cispo", "eps_clip_low_high": [0.2, 1.0]}).actor.loss_mode == "cispo"
    assert _build(actor={"loss_mode": "gspo"}, algo={"advantage": token}).actor.loss_mode == "gspo"
    for mode in ("mask", "clip", "trunc"):  # a per-token correction takes every mode
        advantage = _build(algo={"advantage": token | {"is_correction_mode": mode}}).algo.advantage
        assert advantage.is_correction_mode == mode
    # With the correction off its mode is not read, whatever the level would make of it.
    assert _build(algo={"advantage": {"is_correction_mode": "clip"}}).algo.advantage.is_correction_mode == "clip"


@pytest.mark.parametrize(
    "tables,problem",
    [
        ({"fsdp": {"tp_size": 0}}, "fsdp.tp_size: Input should be greater than 0"),
        ({"fsdp": {"cp_size": 0}}, "fsdp.cp_size: Input should be greater than 0"),
        ({"train": {"micro_batch_size": 0}}, "train.micro_batch_size: Input should be greater than 0"),
        ({"train": {"batch_size": 0}}, "train.batch_size: Input should be greater than 0"),
        # No rule about a training step is there to catch it in a rollout run.
        ({"rollout": {"only": True, "batch_size": 0}}, "rollout.batch_size: Input should be greater than 0"),
        (
            {"agent": {"harness": "pi", "settings": {"context_window": "big"}}},
            "agent.settings.context_window must be a number of tokens",
        ),
        (
            {"agent": {"harness": "pi", "settings": {"context_window": float("inf")}}},
            "agent.settings.context_window must be a number of tokens",
        ),
    ],
)
def test_a_size_that_is_divided_by_and_a_window_that_is_no_number_are_named_problems(tables, problem):
    with pytest.raises(SystemExit) as error:
        _build(**tables)

    assert str(error.value) == f"The config has 1 problem(s):\n  {problem}"


@pytest.mark.parametrize(
    "tables,message",
    [
        # Half the GPUs with the context parallel size left as it was: AutoModel refused it after the engines loaded.
        ({"actor": {"num_gpus_per_node": 2}, "fsdp": {"cp_size": 4}}, "fsdp.cp_size * fsdp.tp_size (4) must divide"),
        ({"actor": {"num_gpus_per_node": 3}, "fsdp": {"tp_size": 2}}, "actor.num_gpus_per_node (3)"),
        (
            {"actor": {"num_gpus_per_node": 4}, "train": {"colocate_fsdp_models": True}},
            "ref.num_gpus_per_node must equal the actor's (1 and 4)",
        ),
        (
            {"actor": {"num_nodes": 2}, "train": {"colocate_fsdp_models": True}, "algo": {"kl": {"init_coef": 1}}},
            "ref.num_gpus_per_node must equal the actor's (2 and 8)",
        ),
    ],
)
def test_a_gpu_layout_the_trained_models_cannot_take_is_rejected_at_launch(tables, message):
    with pytest.raises(SystemExit, match=re.escape(message)):
        _build(**tables)


def test_colocated_models_need_the_actors_layout_only_when_a_reference_model_is_built():
    layout = {"actor": {"num_gpus_per_node": 4}, "train": {"colocate_fsdp_models": True}}

    assert _build(**layout, ref={"num_gpus_per_node": 4}).ref.num_gpus_per_node == 4
    assert _build(**layout, algo={"kl": {"init_coef": 0}}).ref.num_gpus_per_node == 8  # no reference model: not read


@pytest.mark.parametrize("new_tokens,room", [(None, 2048), (1024, 1024)])
def test_a_context_window_that_is_set_must_fit_the_engine_with_or_without_a_response_limit(new_tokens, room):
    agent = {"harness": "pi", "settings": {"context_window": room + 1}}
    with pytest.raises(SystemExit, match=rf"context_window \({room + 1}\) must fit in .* \({room}\)"):
        _build(agent=agent, data={"max_len": 2048}, rollout={"max_new_tokens": new_tokens})

    agent["settings"]["context_window"] = room
    assert _build(agent=agent, rollout={"max_new_tokens": new_tokens}).agents[0].settings == {"context_window": room}
    # An unset window is not held to it, whatever room is left.
    assert _build(agent={"harness": "pi"}, data={"max_len": 64}, rollout={"max_new_tokens": 32}).agents


@pytest.mark.parametrize(
    "tables",
    [
        {"algo": {"advantage": {"estimator": "dr_grpo"}}},
        {"algo": {"dynamic_filtering_enable": True}},
        {"algo": {"advantage": {"estimator": "batch_mean"}}},
        {"algo": {"advantage": {"is_correction_level": "token"}}, "rollout": {"top_p": 0.9}},
        {"train": {"partial_rollout_enable": True}},
        {"rollout": {"batch_size": 4}},
        {"rollout": {"batch_size": 100}, "train": {"steps_per_rollout": 1}},
        {"actor": {"num_gpus_per_node": 3}, "fsdp": {"cp_size": 2}},
        {"actor": {"num_gpus_per_node": 4}, "train": {"colocate_fsdp_models": True}},
        {"actor": {"loss_mode": "unclipped_is"}, "algo": {"advantage": {"estimator": "reinforce"}}},
    ],
)
def test_a_rollout_only_run_is_not_held_to_the_rules_of_a_training_step(tables):
    with pytest.raises(SystemExit):
        _build(**tables)

    assert _build(**merge(tables, {"rollout": {"only": True}})).rollout.only


@pytest.mark.parametrize(
    "tables,message",
    [
        ({"rollout": {"session_timeout": 0}}, "rollout.session_timeout must be positive"),
        ({"agent": {"harness": "pi", "settings": {"context_window": 4096}}}, "context_window (4096) must fit"),
        ({"vllm": {"num_engines": 0}}, "vllm.num_engines: Input should be greater than 0"),
        ({"ckpt": {"open_tasks": "reuse"}, "actor": {"routing_replay": True}}, "a saved session holds no routed"),
    ],
)
def test_a_rollout_only_run_is_held_to_the_other_rules(tables, message):
    with pytest.raises(SystemExit, match=re.escape(message)):
        _build(**merge(tables, {"rollout": {"only": True}}))


@pytest.mark.parametrize(
    "algo,remarked",
    [
        ({"advantage": {"estimator": "rloo"}}, True),
        ({"advantage": {"estimator": "rloo"}, "kl": {"use_loss": True, "estimator": "k2"}}, False),
        ({"advantage": {"estimator": "rloo"}, "kl": {"init_coef": 0}}, False),
        ({"advantage": {"estimator": "reinforce"}}, False),
        ({"advantage": {"estimator": "gae"}}, False),
    ],
)
def test_a_reference_model_whose_kl_trains_nothing_is_remarked(capsys, algo, remarked):
    _build(algo=algo, rollout={"n_samples_per_task": 4})

    assert ("loads a reference model whose KL trains nothing" in capsys.readouterr().err) == remarked


@pytest.mark.parametrize(
    "tables,problem",
    [
        ({"actor": {"num_nodes": 0}}, "actor.num_nodes: Input should be greater than 0"),
        ({"data": {"max_samples": -1}}, "data.max_samples: Input should be greater than 0"),
        ({"train": {"max_steps": 0}}, "train.max_steps: Input should be greater than 0"),
        ({"train": {"num_episodes": 0}}, "train.num_episodes: Input should be greater than 0"),
        ({"train": {"async_queue_size": 0}}, "train.async_queue_size: Input should be greater than 0"),
        ({"runtime": {"build_workers": 0}}, "runtime.build_workers: Input should be greater than 0"),
        ({"runtime": {"build_workers": -1}}, "runtime.build_workers: Input should be greater than 0"),
        ({"ckpt": {"save_steps": 0}}, "ckpt.save_steps is a number of steps, or -1"),
        ({"rollout": {"max_new_tokens": 2048}}, "rollout.max_new_tokens (2048) leaves no room for a prompt"),
        # One sample a rollout batch cannot be cut into two training steps: the trainer would divide by zero.
        (
            {"train": {"steps_per_rollout": 2}, "rollout": {"batch_size": 1, "n_samples_per_task": 1}},
            "train.steps_per_rollout (2) is more than the 1 samples of a rollout batch",
        ),
    ],
)
def test_a_size_that_cannot_run_is_named_at_launch(tables, problem):
    with pytest.raises(SystemExit, match=re.escape(problem)):
        _build(**tables)


def test_the_arguments_for_vllm_and_for_automodel_are_kept_as_written():
    engine = {"gdn_prefill_backend": "cutedsl", "block_size": 128}
    cfg = _build(vllm={"args": engine}, fsdp={"backend": {"linear": "te"}})

    assert cfg.vllm.args == engine
    assert cfg.fsdp.backend == {"linear": "te"}
    with pytest.raises(SystemExit, match="vllm.gdn_prefill_backend: no such key"):
        _build(vllm={"gdn_prefill_backend": "cutedsl"})


def test_a_builder_config_alone_keeps_the_default_strategy():
    assert _build().task_tables["builder"] == {"strategy": "prefix_merging_exclude_compaction", "config": {}}
    assert _build(builder={"config": {"keep": 1}}).task_tables["builder"] == {
        "strategy": "prefix_merging_exclude_compaction",
        "config": {"keep": 1},
    }


def test_the_evaluator_table_is_declared_once():
    from minebrew.config.schema import Evaluator
    from minebrew.trajectory import EvaluatorSettings, EvaluatorSpec

    assert issubclass(Evaluator, EvaluatorSettings) and issubclass(EvaluatorSpec, EvaluatorSettings)
    keys = ["strategy", "config", "env", "refresh_runtime"]
    assert list(EvaluatorSettings.model_fields) == list(Evaluator.model_fields) == keys  # the printed order
    assert list(EvaluatorSpec.model_fields) == [*keys, "runtime"]
    assert EvaluatorSpec.model_fields["strategy"].is_required() and _build().evaluator.strategy is None


def test_every_table_is_described():
    assert [name for name, model, *_ in reference.tables() if not model.__doc__] == []


@pytest.mark.parametrize("key", ["actor.adam.lr", "train.max_steps", "rollout.forward_env", "board.dir", "actor"])
def test_a_key_typed_without_its_value_is_refused(tmp_path, key):
    with pytest.raises(SystemExit) as error:
        config.load(_files(tmp_path), [f"--{key}", "--ckpt.load_enable"])

    assert str(error.value) == f"--{key} needs a value"


def test_a_bool_key_and_a_key_with_no_declared_type_need_no_value(tmp_path):
    typed = ["--ckpt.load_enable", "--train.dynamic_batch_enable", "--dataset.shuffle", "--evaluator.config.strict"]

    cfg = config.load(_files(tmp_path, '[dataset]\nformat = "jsonl"\n'), typed)

    assert cfg.ckpt.load_enable is True and cfg.train.dynamic_batch_enable is True
    assert cfg.dataset.shuffle is True and cfg.evaluator.config == {"strict": True}


POOL = '[[agent]]\nharness = "pi"\n\n[[agent]]\nharness = "hermes"\n'


@pytest.mark.parametrize(
    "text,key,held",
    [
        (POOL, "agent.model_name", "2 [[agent]]"),
        (POOL, "agent.settings.context_window", "2 [[agent]]"),
        ('[[runtime.prepare]]\ntype = "exec"\ncommand = "true"\n', "runtime.prepare.cwd", "1 [[runtime.prepare]]"),
        (
            '[agent]\nharness = "pi"\n\n[[agent.mcp_servers]]\nname = "a"\ntransport = "sse"\nurl = "http://a"\n',
            "agent.mcp_servers.url",
            "1 [[agent.mcp_servers]]",
        ),
    ],
)
def test_a_key_typed_for_a_table_the_files_hold_several_of_is_refused(tmp_path, text, key, held):
    with pytest.raises(SystemExit) as error:
        config.load(_files(tmp_path, text), [f"--{key}", "x"])

    assert str(error.value).startswith(f"--{key}: the files hold {held} table(s), and a key typed after them")
    assert str(error.value).endswith("Set it in the file.")


def test_a_later_file_still_replaces_a_pool_with_one_agent(tmp_path):
    assert merge({"agent": [{"harness": "pi"}]}, {"agent": {"harness": "codex"}}) == {"agent": {"harness": "codex"}}
    assert merge({"a": {"x": 1, "y": 1}, "b": 1}, {"a": {"y": 2}}) == {"a": {"x": 1, "y": 2}, "b": 1}
    files = _files(tmp_path, POOL, '[agent]\nharness = "codex"\n')
    assert [agent.harness for agent in config.load(files).agents] == ["codex"]


def test_words_typed_for_a_key_that_holds_text_stay_the_text_typed(tmp_path):
    typed = ["--env.NCCL_NVLS_ENABLE", "1", "--env.QUOTED", '"7"', "--board.root", "1205", "--agent.model_name", "123"]
    typed += ["--agent.env.SEED", "0x10", "--evaluator.env.STRICT", "true", "--runtime.env.DEPTH", "1e3"]
    typed += ["--rollout.forward_env", "1", "2", "--actor.model_name_or_path", "true", "--runtime.volumes", "7"]
    typed += ["--dataset.format", "jsonl", "--dataset.path", "2024"]  # a file named in digits

    cfg = config.load(_files(tmp_path, '[agent]\nharness = "pi"\n'), typed)

    assert cfg.env == {"NCCL_NVLS_ENABLE": "1", "QUOTED": "7"} and cfg.board.root == "1205"
    assert cfg.dataset.path == "2024"
    assert (cfg.agent.model_name, cfg.agent.env) == ("123", {"SEED": "0x10"})
    assert (cfg.evaluator.env, cfg.runtime.env) == ({"STRICT": "true"}, {"DEPTH": "1e3"})
    assert (cfg.rollout.forward_env, cfg.actor.model_name_or_path, cfg.runtime.volumes) == (["1", "2"], "true", ["7"])


def test_words_typed_for_other_keys_are_read_as_toml(tmp_path):
    typed = ["--actor.adam.lr", "2e-6", "--actor.eps_clip_low_high", "0.1", "0.3", "--actor.rollout_kl_gate", "inf"]
    typed += ["--agent.settings.context_window", "1024", "--runtime.options.rootless", "true", "--dataset.limit", "5"]
    typed += ["--rollout.forward_env", '["A", "B"]', "--fsdp.offload", "full", "--evaluator.config.day", "2026-01-02"]

    cfg = config.load(_files(tmp_path, '[agent]\nharness = "pi"\n\n[dataset]\nformat = "jsonl"\n'), typed)

    actor = cfg.actor
    assert (actor.adam.lr, actor.eps_clip_low_high, actor.rollout_kl_gate) == (2e-6, (0.1, 0.3), float("inf"))
    assert (cfg.agent.settings, cfg.runtime.options) == ({"context_window": 1024}, {"rootless": True})
    assert (cfg.rollout.forward_env, cfg.fsdp.offload, cfg.dataset.limit) == (["A", "B"], "full", 5)
    assert cfg.evaluator.config == {"day": "2026-01-02"}


def test_an_empty_value_is_the_empty_string_and_a_table_literal_is_a_table(tmp_path):
    typed = ["--evaluator.config.suffix=", "--evaluator.config.weights", "{a = 1}"]
    typed += ["--algo.kl.horizon", "5", "--algo.kl", "{init_coef = 0}"]

    cfg = config.load(_files(tmp_path, '[algo.kl]\nuse_loss = true\nestimator = "k2"\n'), typed)

    assert cfg.evaluator.config == {"suffix": "", "weights": {"a": 1}}
    assert (cfg.algo.kl.init_coef, cfg.algo.kl.use_loss) == (0, True)  # the table typed is laid over the file's
    assert cfg.algo.kl.horizon == 5  # and over a key typed inside it before


@pytest.mark.parametrize(
    "text,problem",
    [
        ("[rollout]\nbatch_size = \n", "Invalid value (at line 2, column 14)"),
        ("[rollout\n", "Expected ']' at the end of a table declaration (at line 1, column 9)"),
        (None, "No such file or directory"),
    ],
)
def test_a_file_that_does_not_parse_or_cannot_be_read_is_named_in_one_line(tmp_path, text, problem):
    files = _files(tmp_path, text or "")
    if text is None:
        files[1].unlink()

    with pytest.raises(SystemExit) as error:
        config.load(files)

    assert str(error.value) == f"{files[1]}: {problem}"


@pytest.mark.parametrize(
    "typed,problem",
    [
        (["--rollout", "3", "--rollout.batch_size", "8"], "--rollout.batch_size is a key inside rollout, which an"),
        (["--rollout.batch_size", "8", "--rollout", "3"], "--rollout sets a value, and an earlier key is a key"),
        (["--evaluator.config.a.b", "1", "--evaluator.config.a"], "--evaluator.config.a sets a value, and an earlier"),
    ],
)
def test_a_key_typed_inside_a_table_that_was_typed_as_a_value_is_refused(tmp_path, typed, problem):
    with pytest.raises(SystemExit) as error:
        config.load(_files(tmp_path), typed)

    assert str(error.value).startswith(problem) and str(error.value).endswith("Remove one.")


@pytest.mark.parametrize(
    "value",
    [{}, "a\rb\x1b[0m\x7f\tc", date(2026, 1, 2), time(3, 4, 5), datetime(2026, 1, 2, 3, 4, 5)],
    ids=["empty table", "control characters", "date", "time", "date and time"],
)
def test_the_printed_config_keeps_every_value_a_toml_file_can_hold(value):
    cfg = _build(evaluator={"config": {"value": value, "after": 1}})

    assert config.build(tomllib.loads(config.dumps(cfg.model_dump()))).evaluator.config == {"value": value, "after": 1}


def test_the_printed_config_fed_back_prints_the_same_text():
    text = config.dumps(_build().model_dump())

    assert config.dumps(config.build(tomllib.loads(text)).model_dump()) == text


# A recipe that leaves the GPU split and the algorithm's fixed values to MineBrew.
SHORT = {"actor": {"model_name_or_path": "unused"}, "vllm": {"tool_call_parser": "qwen3_coder"}}


@pytest.mark.parametrize(
    ("machine", "tables", "layout"),
    [
        (config.Machine(8), {}, (1, 4, 4, 4)),  # half train, half serve
        (config.Machine(2), {}, (1, 1, 1, 1)),
        (config.Machine(3), {}, (1, 1, 2, 1)),  # the odd GPU serves
        (config.Machine(8, nodes=32), {}, (16, 8, 128, 8)),  # half of a job's nodes each
        (config.Machine(8), {"vllm": {"tensor_parallel_size": 2}}, (1, 4, 2, 4)),  # engines of two GPUs
        (config.Machine(8), {"actor": {"num_gpus_per_node": 2}}, (1, 2, 6, 2)),  # what is written stays
        (config.Machine(8), {"fsdp": {"cp_size": 2}}, (1, 4, 4, 2)),
        (config.Machine(8), {"rollout": {"only": True}}, (1, 4, 8, 4)),  # nothing trains: every GPU serves
    ],
)
def test_a_gpu_split_that_is_not_written_follows_from_the_machine(machine, tables, layout):
    cfg = config.build(merge(SHORT, tables), machine)

    assert (cfg.actor.num_nodes, cfg.actor.num_gpus_per_node, cfg.vllm.num_engines, cfg.fsdp.cp_size) == layout


@pytest.mark.parametrize(
    ("machine", "problem"),
    [
        (None, "actor.num_nodes, actor.num_gpus_per_node, vllm.num_engines: not set, and no GPU is found here"),
        (config.Machine(0), "vllm.num_engines: not set, and no GPU is found here"),
        (config.Machine(1), "No GPU is left to serve the model: 1 here, 1 train. Training takes at least two GPUs"),
    ],
)
def test_a_gpu_split_that_cannot_be_derived_is_asked_for(machine, problem):
    with pytest.raises(SystemExit, match=re.escape(problem)):
        config.build(SHORT, machine)


def test_the_loss_of_the_shipped_recipes_brings_the_values_it_takes():
    group = config.build(merge(SHORT, {"rollout": {"n_samples_per_task": 16}}), config.Machine(8))
    single = config.build(SHORT, config.Machine(8))
    ppo = _build()

    assert (group.actor.loss_mode, group.algo.advantage.estimator, single.algo.advantage.estimator) == (
        "unclipped_is",
        "dr_grpo",
        "batch_mean",
    )
    assert (group.algo.kl.init_coef, group.train.steps_per_rollout, group.train.partial_rollout_enable) == (0, 1, True)
    # Another loss keeps what it had: a reference model, steps counted in samples, no partial rollouts.
    assert (ppo.algo.advantage.estimator, ppo.algo.kl.init_coef) == ("reinforce", 0.01)
    assert (ppo.train.steps_per_rollout, ppo.train.partial_rollout_enable) == (None, False)


def test_the_sessions_in_flight_and_the_engine_window_follow_from_the_keys_a_recipe_sets():
    agent = {"harness": "pi", "settings": {"context_window": 131072}}
    rollout = {"n_samples_per_task": 16, "batch_size": 32, "max_new_tokens": 32768}
    cfg = config.build(merge(SHORT, {"agent": agent, "rollout": rollout}), config.Machine(8))

    # 32 sessions an engine: eight groups of 16 on four engines, on eight gateways with half their places free.
    rollout = cfg.rollout
    assert (rollout.vllm_generate_batch_size, rollout.gateway_count, rollout.gateway_concurrency) == (8, 8, 32)
    assert cfg.data.max_len == 131072 + 32768
    single = config.build(merge(SHORT, {"rollout": {"batch_size": 512}}), config.Machine(8)).rollout
    assert (single.vllm_generate_batch_size, single.gateway_count, single.gateway_concurrency) == (128, 8, 32)
    assert config.build(SHORT, config.Machine(8)).data.max_len == 2048  # no window to add up


@pytest.mark.parametrize("cpus,written,workers", [(1, None, 1), (64, None, 16), (256, None, 32), (64, 3, 3)])
def test_task_images_are_built_one_for_every_four_cores_at_once(cpus, written, workers):
    runtime = {"build_workers": written} if written else {}
    cfg = config.build(merge(SHORT, {"runtime": runtime}), config.Machine(8, cpus=cpus))
    assert cfg.runtime.build_workers == cfg.task_tables["runtime"]["build_workers"] == workers


@pytest.mark.parametrize(
    ("backend", "docker", "builder"),
    [("apptainer", False, "buildah"), ("apptainer", True, "docker"), ("docker", False, "docker")],
)
def test_task_images_are_built_with_buildah_under_apptainer_where_no_docker_answers(backend, docker, builder):
    cfg = config.build(merge(SHORT, {"runtime": {"backend": backend}}), config.Machine(8, docker=docker))

    assert cfg.runtime.image_builder == cfg.task_tables["runtime"]["image_builder"] == builder
    written = merge(SHORT, {"runtime": {"backend": backend, "image_builder": "docker"}})
    assert config.build(written, config.Machine(8, docker=False)).runtime.image_builder == "docker"



def test_a_language_model_only_run_tells_its_agents_and_takes_no_images():
    only = {"actor": {"language_model_only": True}}
    agents = {"agent": [{"harness": "pi"}, {"harness": "hermes", "settings": {"vision": True}}]}

    cfg = config.build(merge(merge(SHORT, only), agents), config.Machine(8))

    assert [agent.settings["vision"] for agent in cfg.agents] == [False, True]  # what a harness file sets stays
    assert [agent["settings"]["vision"] for agent in cfg.task_tables["agent"]] == [False, True]
    assert "vision" not in config.build(merge(SHORT, agents), config.Machine(8)).agents[0].settings
    with pytest.raises(SystemExit, match="data.max_images_per_prompt must be 0 with actor.language_model_only"):
        config.build(merge(merge(SHORT, only), {"data": {"max_images_per_prompt": 1}}), config.Machine(8))


def test_expert_parallel_must_divide_the_training_gpus():
    assert config.build(merge(SHORT, {"fsdp": {"ep_size": 4}}), config.Machine(8)).fsdp.ep_size == 4
    with pytest.raises(SystemExit, match=re.escape("fsdp.ep_size (3) must divide the training GPUs (4)")):
        config.build(merge(SHORT, {"fsdp": {"ep_size": 3}}), config.Machine(8))


def test_the_freeze_table_is_handed_on_as_written():
    freeze = {"freeze_parameters": ["model.table.weight"], "freeze_modules": [{"glob": "*.visual"}]}

    assert config.build(merge(SHORT, {"actor": {"freeze": freeze}}), config.Machine(8)).actor.freeze == freeze


def test_routing_replay_needs_the_prefix_cache_and_takes_no_images_or_packing():
    replay = merge(SHORT, {"actor": {"routing_replay": True}})

    assert config.build(replay, config.Machine(8)).actor.routing_replay is True
    assert config.build(SHORT, config.Machine(8)).actor.routing_replay is False
    for table, refusal in (
        ({"vllm": {"enable_prefix_caching": False}}, "actor.routing_replay needs vllm.enable_prefix_caching"),
        ({"data": {"max_images_per_prompt": 1}}, "data.max_images_per_prompt must be 0 with actor.routing_replay"),
        (
            {"fsdp": {"packing_samples": True, "attn_implementation": "te"}},
            "fsdp.packing_samples cannot be combined with actor.routing_replay",
        ),
    ):
        with pytest.raises(SystemExit, match=refusal):
            config.build(merge(replay, table), config.Machine(8))
    with pytest.raises(SystemExit, match="debug.routing_agreement needs actor.routing_replay"):
        config.build(merge(SHORT, {"debug": {"routing_agreement": True}}), config.Machine(8))
