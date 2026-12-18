"""A weight sync leaves frozen weights out, and vLLM lays the new weights out for its kernels again.

After loading, vLLM reorders some weights in place (the experts of a MoE model on Blackwell). A sync that writes
checkpoint-order weights over them bare would leave the kernels reading the wrong order, with no error. So each
sync runs between vLLM's ``start_reload`` and ``finish_reload``.
"""

import sys
from contextlib import nullcontext
from types import ModuleType, SimpleNamespace

import pytest
import torch
from torch import nn

from minebrew.engine.vllm_worker_wrap import WorkerWrap
from minebrew.trainer.workers.policy_actor import _frozen_weights


def test_frozen_weights_carry_the_names_of_the_state_dict():
    model = nn.Sequential(nn.Linear(2, 2), nn.Embedding(4, 2))
    model[1].weight.requires_grad_(False)

    assert _frozen_weights(model) == {"1.weight"}
    assert _frozen_weights(model) <= set(model.state_dict())


class _Model(nn.Module):
    def __init__(self):
        super().__init__()
        self.embed, self.head, self.table = nn.Linear(2, 2, bias=False), nn.Linear(2, 2, bias=False), nn.Embedding(4, 2)
        self.head.weight = self.embed.weight  # tied
        self._required_params = {"embed.weight", "head.weight", "table.weight"}  # what the engine loaded at its start


@pytest.fixture
def vllm_reload(monkeypatch):
    """vLLM's reload calls, recorded. ``direct`` says whether the engine recorded a checkpoint layout."""
    calls, state = [], SimpleNamespace(direct=True)
    reload = ModuleType("vllm.model_executor.model_loader.reload")
    reload.start_reload = lambda model: calls.append("start")
    reload.finish_reload = lambda model, model_config, device: calls.append(
        ("finish", list(model_config.sleep_preserve_parameter_names))
    )
    direct = ModuleType("vllm.model_executor.model_loader.reload.direct")
    direct.reloads_directly = lambda model: state.direct
    config = ModuleType("vllm.config")
    config.set_current_vllm_config = lambda vllm_config: nullcontext()
    monkeypatch.setitem(sys.modules, "vllm.config", config)
    monkeypatch.setitem(sys.modules, "vllm.model_executor.model_loader.reload", reload)
    monkeypatch.setitem(sys.modules, "vllm.model_executor.model_loader.reload.direct", direct)
    state.calls = calls
    return state


def _worker(model):
    worker = WorkerWrap.__new__(WorkerWrap)
    worker.model_runner = SimpleNamespace(model=model, on_target_weights_replaced=lambda: None)
    worker.vllm_config, worker.device = None, torch.device("cpu")
    worker.model_config = SimpleNamespace(sleep_preserve_parameter_names=[])
    return worker


def test_what_the_first_sync_leaves_out_is_declared_as_kept(vllm_reload):
    model = _Model()
    worker = _worker(model)

    worker.start_weight_sync()
    model._loaded_params = {"embed.weight"}  # the table is frozen and not sent; the tied head arrives as embed
    worker.finish_weight_sync()
    worker.start_weight_sync()
    worker.finish_weight_sync()

    assert vllm_reload.calls == ["start", ("finish", ["table.weight"]), "start", ("finish", ["table.weight"])]


def test_an_engine_without_a_recorded_layout_is_written_in_place(vllm_reload):
    vllm_reload.direct = False
    worker = _worker(_Model())

    worker.start_weight_sync()
    worker.finish_weight_sync()

    assert vllm_reload.calls == []
