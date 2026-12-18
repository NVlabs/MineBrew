# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

from types import SimpleNamespace

import torch

from minebrew.config.schema import Debug, Fsdp
from minebrew.trainer.fsdp.strategy import FsdpStrategy


def _report(capsys, **debug) -> str:
    """What ``debug.grad_stats`` prints for a model of four parameter tensors, each with a gradient."""
    model = torch.nn.Sequential(torch.nn.Linear(4, 4), torch.nn.LayerNorm(4))
    model(torch.ones(1, 4)).sum().backward()
    strategy = FsdpStrategy(args=SimpleNamespace(fsdp=Fsdp(), debug=Debug(grad_stats=True, **debug)))
    strategy._maybe_debug_grad_stats(model, "actor")
    return capsys.readouterr().out


def test_grad_stats_reports_every_parameter_when_no_filter_is_set(capsys):
    report = _report(capsys)

    assert " tensors=4 " in report
    assert all(f"name={name}\n" in report for name in ("0.weight", "0.bias", "1.weight", "1.bias"))


def test_grad_stats_filter_keeps_the_parameters_whose_name_holds_one_of_its_entries(capsys):
    report = _report(capsys, grad_stats_filter=["0.", "nothing"])

    assert " tensors=2 " in report and "name=1." not in report
