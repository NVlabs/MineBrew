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
import contextlib
import inspect
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

# Without vLLM, a stub stands in while the engine module is imported and is gone from sys.modules after. The
# module reads three names of vLLM; the tests put their own engine classes in.
with pytest.MonkeyPatch.context() as _patch:
    try:
        import vllm  # noqa: F401
    except Exception:
        _stub = ModuleType("vllm")
        _stub.__version__, _stub.AsyncEngineArgs, _stub.AsyncLLMEngine = "0.36.0", None, None
        _patch.setitem(sys.modules, "vllm", _stub)

    import minebrew.engine.vllm_engine as vllm_engine


def test_vllm_ray_executor_uses_worker_gpu_even_when_actor_is_cpu_only(monkeypatch):
    actor_cls = getattr(vllm_engine.RolloutRayActor, "__ray_actor_class__", vllm_engine.RolloutRayActor)
    env = {"CUDA_VISIBLE_DEVICES": "0"}
    monkeypatch.setattr(os, "environ", env)

    actor_cls._configure_device_env(None, backend="ray", bundle_indices=[2, 3])

    assert env == {"VLLM_RAY_PER_WORKER_GPUS": "1", "VLLM_RAY_BUNDLE_INDICES": "2,3"}


def test_the_engine_actor_sets_for_vllm_only_what_vllm_reads(monkeypatch):
    actor_cls = getattr(vllm_engine.RolloutRayActor, "__ray_actor_class__", vllm_engine.RolloutRayActor)
    env = {"RAY_ADDRESS": "10.0.0.1:6379"}
    monkeypatch.setattr(os, "environ", env)

    actor_cls._configure_vllm_env(None)

    assert env == {"RAY_ADDRESS": "10.0.0.1:6379", "VLLM_ALLOW_INSECURE_SERIALIZATION": "1"}


def test_format_ray_gpu_ids_keeps_all_visible_devices():
    assert vllm_engine._format_ray_gpu_ids([0.0, 2.0]) == "0,2"
    assert vllm_engine._format_ray_gpu_ids(["GPU-abc"]) == "GPU-abc"


def test_filter_vllm_engine_kwargs_drops_unsupported_optional_args(monkeypatch):
    @dataclass
    class FakeAsyncEngineArgs:
        model: str
        dtype: str = "auto"
        enforce_eager: bool = False

    monkeypatch.setattr(vllm_engine.vllm, "AsyncEngineArgs", FakeAsyncEngineArgs)

    filtered = vllm_engine._filter_vllm_engine_kwargs(
        {
            "model": "model-path",
            "dtype": "bfloat16",
            "gdn_prefill_backend": "triton",
        }
    )

    assert filtered == {"model": "model-path", "dtype": "bfloat16"}


def test_filter_vllm_engine_kwargs_keeps_speculative_config(monkeypatch):
    # MTP rollout passes speculative_config; it is a real AsyncEngineArgs field,
    # so it must survive the whitelist filter (not be dropped like unknown kwargs).
    @dataclass
    class FakeAsyncEngineArgs:
        model: str
        dtype: str = "auto"
        speculative_config: object = None

    monkeypatch.setattr(vllm_engine.vllm, "AsyncEngineArgs", FakeAsyncEngineArgs)

    filtered = vllm_engine._filter_vllm_engine_kwargs(
        {"model": "m", "speculative_config": {"num_speculative_tokens": 1}}
    )

    assert filtered == {"model": "m", "speculative_config": {"num_speculative_tokens": 1}}


def test_filter_vllm_engine_kwargs_keeps_disable_custom_all_reduce(monkeypatch):
    # --vllm.disable_custom_all_reduce threads through as this kwarg; it is a real
    # AsyncEngineArgs field, so it must survive the whitelist filter (a rename/typo
    # would otherwise let it be silently dropped -> flag becomes a no-op).
    @dataclass
    class FakeAsyncEngineArgs:
        model: str
        disable_custom_all_reduce: bool = False

    monkeypatch.setattr(vllm_engine.vllm, "AsyncEngineArgs", FakeAsyncEngineArgs)

    filtered = vllm_engine._filter_vllm_engine_kwargs({"model": "m", "disable_custom_all_reduce": True})

    assert filtered == {"model": "m", "disable_custom_all_reduce": True}


def test_vllm_args_are_laid_over_an_engine_and_a_wrong_name_stops_the_launch(monkeypatch):
    monkeypatch.setattr(vllm_engine, "_async_engine_arg_names", lambda: {"max_num_batched_tokens", "block_size"})
    monkeypatch.setattr(vllm_engine.vllm, "__version__", "0.27.1")
    kwargs = {"model": "org/model"}

    vllm_engine._add_engine_args(kwargs, {"block_size": 128})
    assert kwargs == {"model": "org/model", "block_size": 128}

    with pytest.raises(SystemExit) as typo:
        vllm_engine._add_engine_args({}, {"max_num_batch_tokens": 16384})
    assert str(typo.value) == (
        "vllm.args.max_num_batch_tokens: vLLM 0.27.1 has no such engine argument. Did you mean max_num_batched_tokens?"
    )
    with pytest.raises(SystemExit, match="^vllm.args.model: MineBrew sets this from actor.model_name_or_path"):
        vllm_engine._add_engine_args({}, {"model": "other"})


def test_the_engine_package_imports_nothing_from_the_trainer():
    """The trainer drives the engines, so the imports point one way and a vLLM worker loads no training code."""
    sources = Path(vllm_engine.__file__).parent.glob("*.py")

    assert [path.name for path in sources if "minebrew.trainer" in path.read_text()] == []


def test_ray_visible_device_flag_is_cuda_only():
    assert vllm_engine.ray_noset_visible_devices({"RAY_EXPERIMENTAL_NOSET_CUDA_VISIBLE_DEVICES": "1"})
    assert not vllm_engine.ray_noset_visible_devices({"RAY_EXPERIMENTAL_NOSET_OTHER_VISIBLE_DEVICES": "1"})


def test_rollout_ray_actor_init_is_synchronous():
    """Ray actor constructors are synchronous; an async __init__ would not be awaited."""
    actor_cls = getattr(vllm_engine.RolloutRayActor, "__ray_actor_class__", vllm_engine.RolloutRayActor)
    assert not inspect.iscoroutinefunction(actor_cls.__init__)


@pytest.mark.parametrize("backend,port", [("ray", "29564"), ("mp", None)])
def test_ray_executor_engines_search_separate_port_windows(monkeypatch, backend, port):
    actor_cls = getattr(vllm_engine.RolloutRayActor, "__ray_actor_class__", vllm_engine.RolloutRayActor)
    monkeypatch.delenv("VLLM_DP_MASTER_PORT", raising=False)
    monkeypatch.delenv("VLLM_PORT", raising=False)
    monkeypatch.setattr(actor_cls, "_configure_device_env", lambda self, **kwargs: None)
    monkeypatch.setattr(actor_cls, "_configure_vllm_env", lambda self: None)

    @dataclass
    class FakeAsyncEngineArgs:
        model: str
        distributed_executor_backend: str

    monkeypatch.setattr(vllm_engine.vllm, "AsyncEngineArgs", FakeAsyncEngineArgs)
    monkeypatch.setattr(vllm_engine.vllm, "AsyncLLMEngine", SimpleNamespace(from_engine_args=lambda args: args))

    actor_cls(model="unused", distributed_executor_backend=backend, engine_index=2)

    assert os.environ.get("VLLM_DP_MASTER_PORT") == port
    # Whatever the backend, the engine's own ports come from its window, not from the ones the system hands out.
    assert os.environ.get("VLLM_PORT") == "20064"


def test_the_engine_process_finds_this_package_before_the_drivers_folder(monkeypatch):
    actor_cls = getattr(vllm_engine.RolloutRayActor, "__ray_actor_class__", vllm_engine.RolloutRayActor)
    monkeypatch.setattr(actor_cls, "_configure_device_env", lambda self, **kwargs: None)
    monkeypatch.setattr(actor_cls, "_configure_vllm_env", lambda self: None)

    @dataclass
    class FakeAsyncEngineArgs:
        model: str

    monkeypatch.setattr(vllm_engine.vllm, "AsyncEngineArgs", FakeAsyncEngineArgs)
    monkeypatch.setattr(vllm_engine.vllm, "AsyncLLMEngine", SimpleNamespace(from_engine_args=lambda args: args))
    monkeypatch.setattr(sys, "path", ["/the/drivers/folder", *sys.path])  # as Ray leaves it in a worker

    actor_cls(model="unused")

    # vLLM's engine is a new process that gets this list, and imports minebrew.engine.vllm_worker_wrap along it.
    assert sys.path[0] == str(Path(vllm_engine.__file__).parents[2])


def test_openai_server_enables_configured_output_parsers(monkeypatch):
    args = SimpleNamespace(
        enable_auto_tool_choice=False,
        tool_call_parser=None,
        reasoning_parser=None,
        structured_outputs_config=SimpleNamespace(reasoning_parser=None),
    )
    app = SimpleNamespace(state=SimpleNamespace())
    parser = SimpleNamespace(parse_args=lambda _: args)

    uvicorn = ModuleType("uvicorn")
    uvicorn.Config = lambda *_, **__: None
    uvicorn.Server = lambda _: SimpleNamespace(
        started=True,
        servers=[SimpleNamespace(sockets=[SimpleNamespace(getsockname=lambda: ("127.0.0.1", 8000))])],
        serve=lambda: asyncio.sleep(0),
    )
    cli_args = ModuleType("vllm.entrypoints.common.cli_args")
    cli_args.make_arg_parser = lambda _: parser
    argparse_utils = ModuleType("vllm.utils.argparse_utils")
    argparse_utils.FlexibleArgumentParser = object
    launcher = ModuleType("vllm.entrypoints.launchers.app")
    launcher.build_app = lambda *_: app
    app_state = ModuleType("vllm.entrypoints.launchers.api_server.app_state")
    app_state.init_app_state = lambda *_: asyncio.sleep(0)
    monkeypatch.setitem(sys.modules, "uvicorn", uvicorn)
    for module in (cli_args, argparse_utils, launcher, app_state):
        monkeypatch.setitem(sys.modules, module.__name__, module)

    actor_cls = getattr(vllm_engine.RolloutRayActor, "__ray_actor_class__", vllm_engine.RolloutRayActor)
    actor = actor_cls.__new__(actor_cls)
    actor.kwargs = {"model": "model-path"}
    actor.llm = SimpleNamespace(
        get_supported_tasks=lambda: asyncio.sleep(0, result=("generate",)),
        model_config=object(),
    )

    asyncio.run(actor.serve_openai(tool_call_parser="qwen3_coder", reasoning_parser="qwen3"))

    assert args.enable_auto_tool_choice is True
    assert args.tool_call_parser == "qwen3_coder"
    assert args.reasoning_parser == "qwen3"


@pytest.mark.parametrize(
    ("installed", "runs"), [("0.35.0", False), ("0.36.0rc1.dev433+g6ca168977", True), ("0.36.0", True), ("1.0", True)]
)
def test_the_engine_starts_from_vllm_0_36_builds_before_the_release_included(monkeypatch, installed, runs):
    monkeypatch.setattr(vllm_engine.vllm, "__version__", installed)
    with contextlib.nullcontext() if runs else pytest.raises(RuntimeError, match="0.36 is required, got 0.35.0"):
        vllm_engine._assert_supported_vllm()
