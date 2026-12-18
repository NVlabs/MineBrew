# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Agent harnesses: how an agent is installed into a task image, set up for a session and started.

``[agent] harness`` names one: a preset listed here, or your own ``BaseHarness`` as ``package.module:Class`` or
``path/file.py:Class``. MineBrew runs any agent unmodified. A harness only starts the agent's process; its model
calls go through the gateway, which serves the policy and records the trajectory.
"""

from minebrew.harness import install
from minebrew.harness.base import GATEWAY_URL, BaseHarness, write_config
from minebrew.harness.models import AgentRunResult, AgentSpec, MCPServerSpec
from minebrew.plugins import Registry
from minebrew.runtime.models import ExecInput

HARNESSES: Registry[BaseHarness] = Registry(
    "harness",
    BaseHarness,
    {
        "claude_code": "minebrew.harness.presets.claude_code:ClaudeCodeHarness",
        "codex": "minebrew.harness.presets.codex:CodexHarness",
        "gemini_cli": "minebrew.harness.presets.gemini_cli:GeminiCliHarness",
        "hermes": "minebrew.harness.presets.hermes:HermesHarness",
        "mini_swe_agent": "minebrew.harness.presets.mini_swe_agent:MiniSweAgentHarness",
        "openclaw": "minebrew.harness.presets.openclaw:OpenClawHarness",
        "opencode": "minebrew.harness.presets.opencode:OpenCodeHarness",
        "opencode_v2": "minebrew.harness.presets.opencode_v2:OpenCodeV2Harness",
        "openhands_sdk": "minebrew.harness.presets.openhands_sdk:OpenHandsSdkHarness",
        "pi": "minebrew.harness.presets.pi:PiHarness",
        "qwen_code": "minebrew.harness.presets.qwen_code:QwenCodeHarness",
        "shell": "minebrew.harness.presets.shell:ShellHarness",
    },
)


def create_harness(spec: AgentSpec) -> BaseHarness:
    """The harness ``spec.harness`` names, set up with ``spec``."""
    return HARNESSES.resolve(spec.harness)(spec)


__all__ = [
    "GATEWAY_URL",
    "HARNESSES",
    "AgentRunResult",
    "AgentSpec",
    "BaseHarness",
    "ExecInput",
    "MCPServerSpec",
    "create_harness",
    "install",
    "write_config",
]
