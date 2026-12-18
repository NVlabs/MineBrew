# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

import signal
import subprocess
import sys
import types

import pytest

from minebrew import config, run
from minebrew.config.load import merge


def _cfg(**tables):
    # The GPU split and the loss are written out, so nothing here is derived from a machine.
    actor = {"model_name_or_path": "unused", "loss_mode": "ppo", "num_nodes": 1, "num_gpus_per_node": 8}
    model = {"actor": actor, "vllm": {"num_engines": 1, "tool_call_parser": "qwen3_coder"}, "fsdp": {"cp_size": 1}}
    return config.build(merge(model, tables))


def _roll_out(monkeypatch, sessions, tasks=5, stop=None):
    """Run ``tasks`` tasks over two gateways whose every task ends in ``sessions``, as (status, outcome reward).

    ``stop`` is raised in place of the third task's result.
    """
    ray = pytest.importorskip("ray")
    from minebrew.task import SessionResult, TaskResult, TaskSpec
    from minebrew.trajectory import Trajectory

    sent, running, peak, fetched = [], set(), [], []

    def gateway(name):
        def run_task(request):
            sent.append((name, request))
            running.add(request.task_id)
            peak.append(len(running))
            return request.task_id

        return types.SimpleNamespace(run_task=types.SimpleNamespace(remote=run_task))

    def wait(refs, num_returns):
        running.discard(refs[0])
        return refs[:num_returns], refs[num_returns:]

    def result(task_id):
        results = [
            SessionResult(
                session_id=f"{task_id}-{index}",
                task_id=task_id,
                status=status,
                trajectory=Trajectory(
                    status=status, metadata={} if reward is None else {"evaluation": {"outcome_reward": reward}}
                ),
            )
            for index, (status, reward) in enumerate(sessions)
        ]
        return TaskResult(task_id=task_id, instruction="", results=results)

    def get(refs):
        fetched.append(refs)
        if stop and len(fetched) == 3:
            raise stop
        return [result(ref) for ref in refs]

    monkeypatch.setattr(ray, "wait", wait)
    monkeypatch.setattr(ray, "get", get)
    spec = {"runtime": {"image": "fake"}, "agent": {"harness": "codex"}, "evaluator": {"strategy": "session_completed"}}
    specs = [TaskSpec.model_validate({"instruction": f"task {index}", **spec}) for index in range(tasks)]
    run.roll_out(specs, [gateway("a"), gateway("b")], num_samples=3, in_flight=2, session_timeout=30.0)
    return sent, running, peak


def test_roll_out_runs_every_task_with_a_bounded_number_in_flight(monkeypatch):
    sent, running, peak = _roll_out(monkeypatch, [("COMPLETED", 1.0)] * 3)

    assert [(name, request.instruction) for name, request in sent] == [
        ("a", "task 0"), ("b", "task 1"), ("a", "task 2"), ("b", "task 3"), ("a", "task 4")
    ]
    assert {(request.num_samples, request.timeout_seconds) for _, request in sent} == {(3, 30.0)}
    assert len({request.task_id for _, request in sent}) == 5
    assert max(peak) == 2 and not running


@pytest.mark.parametrize(
    "sessions,tasks,summary",
    [
        # A timed-out session is graded on what it left; one that failed before grading is left out of the mean.
        (
            [("COMPLETED", 1.0), ("TIMEOUT", 0.25), ("ERROR", None)],
            5,
            "[rollout] 15 sessions: 5 COMPLETED, 5 ERROR, 5 TIMEOUT. Mean reward 0.625 over the 10 graded.\n",
        ),
        ([("ERROR", None)] * 3, 2, "[rollout] 6 sessions: 6 ERROR. None was graded.\n"),
        ([("COMPLETED", 1.0)], 0, ""),  # every task already had its sessions: nothing ran, nothing to sum up
    ],
)
def test_roll_out_ends_with_one_line_on_how_the_sessions_went(monkeypatch, capsys, sessions, tasks, summary):
    _roll_out(monkeypatch, sessions, tasks)

    assert capsys.readouterr().out == summary


@pytest.mark.parametrize("stop", [KeyboardInterrupt(), RuntimeError("a gateway failed")])
def test_a_roll_out_that_is_stopped_says_how_the_sessions_it_has_went(monkeypatch, capsys, stop):
    with pytest.raises(type(stop)):
        _roll_out(monkeypatch, [("COMPLETED", 1.0), ("ERROR", None)], stop=stop)

    summary = "[rollout] 4 sessions: 2 COMPLETED, 2 ERROR. Mean reward 1.000 over the 2 graded.\n"
    assert capsys.readouterr().out == summary


def test_a_worker_loads_the_package_the_driver_loaded(tmp_path):
    cloudpickle = pytest.importorskip("ray.cloudpickle")
    (tmp_path / "minebrew").mkdir()
    (tmp_path / "minebrew" / "__init__.py").write_text("")  # the copy in the folder the run was started in
    (tmp_path / "hook").write_bytes(cloudpickle.dumps(run.same_package()))
    # What a Ray worker does: run the hook it was sent, then put the driver's folder first on its path.
    worker = (
        "import pickle, sys\n"
        "pickle.load(open('hook', 'rb'))()\n"
        f"sys.path.insert(0, {str(tmp_path)!r})\n"
        "import minebrew.run\n"
        "print(minebrew.run.__file__)"
    )
    # -I leaves PYTHONPATH and the current folder off the path, as in a worker: it cannot import the hook by name.
    done = subprocess.run([sys.executable, "-I", "-c", worker], cwd=tmp_path, capture_output=True, text=True)

    assert done.stdout.strip() == run.__file__, done.stderr


def test_worker_env_forwards_settings(monkeypatch):
    expected = {
        "NCCL_CUMEM_ENABLE": "0",
        "NCCL_P2P_DISABLE": "1",
        "VLLM_ALLREDUCE_USE_SYMM_MEM": "0",
        "VLLM_USE_NCCL_SYMM_MEM": "0",
        "VLLM_CACHE_ROOT": "/cache/vllm",
        "TRITON_CACHE_DIR": "/cache/triton",
        "TORCHINDUCTOR_CACHE_DIR": "/cache/inductor",
        "CUDA_CACHE_PATH": "/cache/cuda",
        "FLASHINFER_CUBIN_DIR": "/cache/flashinfer",
        "E2B_API_KEY": "test-sandbox-key",
        "E2B_API_URL": "http://agentenv:3000",
        "E2B_SANDBOX_URL": "http://agentenv:3000",
    }
    for name, value in expected.items():
        monkeypatch.setenv(name, value)

    env_vars = run.worker_env(_cfg())

    assert {name: env_vars[name] for name in expected} == expected


def test_worker_env_omits_empty_optional_settings(monkeypatch):
    for name in ("HF_HOME", "HF_TOKEN"):
        monkeypatch.delenv(name, raising=False)

    env_vars = run.worker_env(_cfg())

    assert not {"HF_HOME", "HF_TOKEN"} & env_vars.keys()


def test_worker_env_forwards_other_shell_variables_only_by_name(monkeypatch):
    for name in ("JUDGE_API_KEY", "NVIDIA_API_KEY"):  # a judge's key, under either name
        monkeypatch.setenv(name, "test-judge-key")
    monkeypatch.setenv("MINEBREW_DEFER_GRAD_SYNC", "0")  # a config key now: no MINEBREW_ switch is passed on

    assert not {"JUDGE_API_KEY", "NVIDIA_API_KEY", "MINEBREW_DEFER_GRAD_SYNC"} & run.worker_env(_cfg()).keys()
    for name in ("JUDGE_API_KEY", "NVIDIA_API_KEY"):
        assert run.worker_env(_cfg(rollout={"forward_env": [name]}))[name] == "test-judge-key"


def test_worker_env_takes_the_shell_over_the_env_table_over_the_defaults(monkeypatch):
    own = {"NCCL_DEBUG": "WARN", "RAY_ENABLE_ZERO_COPY_TORCH_TENSORS": "1"}
    for name in (*own, *config.ENV):
        monkeypatch.delenv(name, raising=False)
    defaults = run.worker_env(_cfg())

    assert (own | config.ENV).items() <= defaults.items()

    monkeypatch.setenv("JUDGE_MODEL", "shell")
    table = {"NCCL_DEBUG": "INFO", "PYTHONUNBUFFERED": "0", "JUDGE_MODEL": "table"}
    env_vars = run.worker_env(_cfg(env=table))

    assert {name: env_vars[name] for name in table} == {**table, "JUDGE_MODEL": "shell"}


@pytest.mark.parametrize(
    "tables,needed",
    [
        ({}, (1, 16)),  # the default KL term loads a reference model next to the actor
        ({"algo": {"kl": {"init_coef": 0}}}, (1, 8)),
        ({"algo": {"advantage": {"estimator": "gae"}}, "actor": {"num_gpus_per_node": 4}}, (1, 16)),
        ({"algo": {"advantage": {"estimator": "gae"}}, "train": {"colocate_fsdp_models": True}}, (1, 8)),
        ({"ref": {"num_nodes": 2, "num_gpus_per_node": 4}, "actor": {"num_gpus_per_node": 4}}, (1, 12)),
        ({"vllm": {"num_engines": 4, "tensor_parallel_size": 2, "data_parallel_size": 2}}, (16, 16)),
        ({"vllm": {"num_engines": 2, "pipeline_parallel_size": 3}}, (6, 16)),
        ({"rollout": {"only": True}}, (1, 0)),
    ],
)
def test_gpus_needed_counts_the_engines_and_every_trained_model(tables, needed):
    assert run.gpus_needed(_cfg(**tables)) == needed


def test_a_run_that_needs_more_gpus_than_the_cluster_has_ends_before_anything_starts(monkeypatch):
    ray = pytest.importorskip("ray")
    from minebrew import board

    monkeypatch.setattr(ray, "is_initialized", lambda: True)
    monkeypatch.setattr(ray, "cluster_resources", lambda: {"GPU": 8.0})
    monkeypatch.setattr(board, "init", lambda *_args, **_kwargs: pytest.fail("the board started"))

    message = "needs 12 GPUs and the cluster has 8: 4 for 4 rollout engines and 8 for training"
    with pytest.raises(SystemExit, match=message):
        run.run(_cfg(vllm={"num_engines": 4}, algo={"kl": {"init_coef": 0}}))


def test_a_run_hides_the_values_of_its_env_tables_and_does_not_print_its_config(monkeypatch, capsys, tmp_path):
    ray = pytest.importorskip("ray")
    from minebrew import board
    from minebrew.engine import vllm_engine

    stored = {}
    monkeypatch.setattr(ray, "is_initialized", lambda: True)
    monkeypatch.setattr(ray, "cluster_resources", lambda: {})
    monkeypatch.setattr(board, "init", lambda *_args, config, **_kwargs: stored.update(config) or tmp_path)
    monkeypatch.setattr(board, "serve", lambda *_args, **_kwargs: "http://board")
    monkeypatch.setattr(vllm_engine, "create_vllm_engines", lambda *_args, **_kwargs: 1 / 0)  # the run ends here
    tables = {
        "env": {"JUDGE_API_KEY": "sk-live-1"},
        "evaluator": {"env": {"TOKEN": "sk-live-2"}, "config": {"headers": {"Authorization": "sk-live-6"}}},
        "runtime": {
            "env": {"PROXY": "sk-live-3"},
            "prepare": [{"type": "exec", "command": "true", "env": {"A": "sk-live-4"}}],
        },
        "agent": [{"harness": "pi", "env": {"KEY": "sk-live-5"}}, {"harness": "codex"}],
    }

    with pytest.raises(ZeroDivisionError):
        run.run(_cfg(**tables))

    assert stored["env"] == {"JUDGE_API_KEY": "***"} and stored["evaluator"]["env"] == {"TOKEN": "***"}
    assert stored["evaluator"]["config"]["headers"] == {"Authorization": "***"}
    assert stored["runtime"]["env"] == {"PROXY": "***"} and stored["runtime"]["prepare"][0]["env"] == {"A": "***"}
    assert [agent["env"] for agent in stored["agent"]] == [{"KEY": "***"}, {}]
    assert stored["actor"]["model_name_or_path"] == "unused" and "sk-live" not in str(stored)
    assert capsys.readouterr().out == f"[board] http://board <- {tmp_path.parent}\n"  # the config is not printed


def test_sigterm_ends_a_run_as_ctrl_c_does_once_ray_is_up(monkeypatch):
    """Left to Ray's core worker, SIGTERM aborts the driver three seconds later, before the gateways have closed."""
    ray = pytest.importorskip("ray")
    before = signal.getsignal(signal.SIGTERM)
    at_init = []
    monkeypatch.setattr(ray, "is_initialized", lambda: False)
    monkeypatch.setattr(ray, "init", lambda **_kwargs: at_init.append(signal.getsignal(signal.SIGTERM)))
    monkeypatch.setattr(ray, "cluster_resources", lambda: {"GPU": 1.0})
    try:
        with pytest.raises(SystemExit, match="needs 17 GPUs"):
            run.run(_cfg())  # stops at the GPU count, the first thing after Ray is up
        assert at_init == [before]  # taken after ray.init, which is when the core worker puts its own handler
        assert signal.getsignal(signal.SIGTERM) is signal.default_int_handler
    finally:
        signal.signal(signal.SIGTERM, before)


def test_gateways_wrap_vllm_weight_update(monkeypatch):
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

    from minebrew.trainer import rl_trainer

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
    actor.gateways = [gateway]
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
    from minebrew.trainer import rl_trainer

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


def test_the_hf_snapshot_is_exported_on_its_own_interval(monkeypatch):
    """--ckpt.save_hf_steps: every resumable checkpoint is saved, the HF snapshot only every N steps."""
    from minebrew.trainer.workers import policy_actor

    metadata = getattr(policy_actor.PolicyModelActor, "__ray_metadata__", None)
    actor = object.__new__(metadata.modified_class if metadata else policy_actor.PolicyModelActor)
    saved, exported = [], []
    ckpt = types.SimpleNamespace(path="/ckpt", dcp_max_num=2, max_num=5, max_mem=float("inf"), save_hf_steps=20)
    actor.strategy = types.SimpleNamespace(
        args=types.SimpleNamespace(ckpt=ckpt),
        save_ckpt=lambda model, path, tag, *rest, **kwargs: saved.append(tag),
        save_model=lambda model, tokenizer, path: exported.append(path),
        prune_checkpoints=lambda *args: None,
    )
    actor.actor = types.SimpleNamespace(model=None)
    actor.tokenizer = actor.actor_optim = actor.actor_scheduler = None
    actor.save_hf_ckpt = True
    monkeypatch.setattr(policy_actor, "torch_dist_barrier_and_cuda_sync", lambda: None)

    for step in (4, 8, 20, 23):  # 23: the save a run makes when it ends between two checkpoints
        actor.save_checkpoint(f"global_step{step}", {"global_step": step})

    assert saved == ["global_step4", "global_step8", "global_step20", "global_step23"]
    assert exported == ["/ckpt/_hf/global_step20"]

    ckpt.save_hf_steps = None  # as before: with every checkpoint
    actor.save_checkpoint("global_step24", {"global_step": 24})
    assert exported[-1] == "/ckpt/_hf/global_step24"


def test_a_run_told_when_its_job_ends_saves_its_last_step_and_ends_with_an_error(monkeypatch):
    """--train.stop_at: when another step like the last and a checkpoint no longer fit, save and stop."""
    from minebrew.trainer import rl_trainer

    metadata = getattr(rl_trainer.TrainingActor, "__ray_metadata__", None)
    actor = object.__new__(metadata.modified_class if metadata else rl_trainer.TrainingActor)
    payloads = iter([("samples", {"data_loader_state_dict": {"position": i}}, {}, 0.0, 0.0) for i in range(9)])
    actor.rollout_queue = types.SimpleNamespace(get=lambda **_kwargs: next(payloads))
    actor.rollout_slots = types.SimpleNamespace(put=lambda *_args, **_kwargs: None)
    actor.max_steps = 100
    now = [1000.0]
    monkeypatch.setattr(rl_trainer.time, "time", lambda: now[0])
    # A step trains for 1000 s: with the 20% margin and 600 s for a checkpoint, 1800 s must be left for another.
    actor.args = types.SimpleNamespace(
        ckpt=types.SimpleNamespace(save_steps=4), train=types.SimpleNamespace(stop_at=1000.0 + 4500.0)
    )
    actor.critic_model_group = None
    actor.reward_history = []

    def train_step(samples, step):
        now[0] += 1000.0
        return {"rollout/reward_mean": 0.25, "timing/policy_train": 1000.0}, step + 1

    actor.train_step = train_step
    actor.save_logs_and_checkpoints = lambda step, status, state: None
    saves = []
    actor.actor_model_group = types.SimpleNamespace(async_run_method=lambda **kwargs: saves.append(kwargs) or [])
    monkeypatch.setattr(rl_trainer.ray, "get", lambda refs: None)

    with pytest.raises(TimeoutError, match="step 3 is saved"):
        actor.fit(global_step=0)

    # After step 2, 2500 s are left: one more step fits. After step 3, 1500 s: it does not.
    assert [save["tag"] for save in saves] == ["global_step3"]
    assert saves[0]["client_states"]["data_loader_state_dict"] == {"position": 2}


@pytest.mark.parametrize("max_steps,start,expected", [(2, 0, 2), (312, 0, 3), (12, 11, 12)])
def test_training_limit_and_dataset_end_save_resumable_final_state(monkeypatch, max_steps, start, expected):
    from minebrew.trainer import rl_trainer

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
    actor.args = types.SimpleNamespace(
        ckpt=types.SimpleNamespace(save_steps=25), train=types.SimpleNamespace(stop_at=None)
    )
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
