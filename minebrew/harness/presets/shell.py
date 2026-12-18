# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Shell harness: first-class escape hatch for agents defined as shell commands."""

from __future__ import annotations

from minebrew.harness.base import BaseHarness
from minebrew.harness.models import AgentSpec
from minebrew.runtime.models import ExecInput


class ShellHarness(BaseHarness):
    """Execute a single ExecInput from AgentSpec.custom_shell."""

    NAME = "shell"

    def __init__(self, agent_spec: AgentSpec) -> None:
        super().__init__(agent_spec)
        if agent_spec.custom_shell is None:
            raise ValueError("ShellHarness requires custom_shell in AgentSpec")
        self._shell = agent_spec.custom_shell

    def run_steps(self, instruction: str) -> list[ExecInput]:
        return [self._shell.model_copy(update={"env": {**(self._shell.env or {}), "MINEBREW_INSTRUCTION": instruction}})]
