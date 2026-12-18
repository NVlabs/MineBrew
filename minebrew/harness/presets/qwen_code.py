# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Qwen Code harness: https://github.com/QwenLM/qwen-code"""

from __future__ import annotations

import json
import shlex

from minebrew.harness import install
from minebrew.harness.base import BaseHarness, write_config
from minebrew.runtime.base import RUNTIME_AGENT_LOG_DIR, BaseRuntime
from minebrew.runtime.models import ExecInput


class QwenCodeHarness(BaseHarness):
    """Run Qwen Code CLI in non-interactive mode.

    Matches Harbor's setup of qwen-code: MCP servers as a name-keyed
    ``mcpServers`` object and explicit headless auth
    (``--auth-type openai --openai-api-key/--openai-base-url``), pointed at the
    gateway env the run step injects.
    """

    NAME = "qwen_code"
    VERSION = "0.26.5"
    PACKAGE = "@qwen-code/qwen-code"

    def install_command(self) -> str:
        steps = [
            *install.node(),
            install.npm_package(self.PACKAGE, self.version),
            install.node_launcher("qwen", self.PACKAGE, "cli-entry.js"),
        ]
        return install.ensure(self.prefix, steps, needs=["libstdc++"])

    async def setup(self, runtime: BaseRuntime) -> None:
        await self.copy_skills(runtime, f"{self.home}/skills")

    def run_steps(self, instruction: str) -> list[ExecInput]:
        settings: dict = {
            "model": {
                # Milliseconds; the session timeout bounds a turn and the gateway keeps a slow one alive.
                "generationConfig": {
                    "timeout": 3_600_000,
                    "contextWindowSize": self.context_window,
                    "modalities": {"image": self.vision},
                },
            },
            "privacy": {"usageStatisticsEnabled": False},
            "telemetry": {"enabled": False},
            # Runs stay stateless: no memory-extraction sub-agent turn at the end of each session.
            "memory": {"enableManagedAutoMemory": False, "enableManagedAutoDream": False},
        }
        if self.mcp_servers:
            servers: dict[str, dict] = {}
            for server in self.mcp_servers:
                if server.transport == "stdio":
                    servers[server.name] = {"command": server.command, "args": server.args}
                elif server.transport == "streamable-http":
                    servers[server.name] = {"httpUrl": server.url}
                else:  # sse
                    servers[server.name] = {"url": server.url}
            settings["mcpServers"] = servers

        env: dict[str, str] = {
            "QWEN_HOME": self.home,
            # 0 turns off both stream watchdogs, which count parsed events and so miss the gateway's keepalives.
            "QWEN_STREAM_IDLE_TIMEOUT_MS": "0",
            "QWEN_STREAM_MAX_LIFETIME_MS": "0",
        }
        # qwen-code reads the model from OPENAI_MODEL; passing both an env var
        # and a --model CLI flag created conflicts on proxied backends, so only
        # the env var form is used. The provider prefix is stripped.
        if self.model_name:
            env["OPENAI_MODEL"] = self.model_name.split("/", 1)[-1]

        return [
            ExecInput(
                command=(
                    write_config(f"{self.home}/settings.json", json.dumps(settings, indent=2)) + " && "
                    # Pin headless auth to the OpenAI-compatible gateway; the
                    # auth dialog cannot render under --prompt.
                    f"set -o pipefail && {self.prefix}/bin/qwen --yolo --auth-type openai "
                    '--openai-api-key "$OPENAI_API_KEY" '
                    '--openai-base-url "$OPENAI_BASE_URL" '
                    f"--prompt={shlex.quote(instruction)} "
                    f"2>&1 </dev/null | tee {RUNTIME_AGENT_LOG_DIR}/qwen-code.txt"
                ),
                env=env,
            )
        ]
