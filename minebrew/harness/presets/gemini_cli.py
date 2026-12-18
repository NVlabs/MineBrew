# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Gemini CLI harness: https://github.com/google-gemini/gemini-cli"""

from __future__ import annotations

import json
import shlex

from minebrew.harness import install
from minebrew.harness.base import BaseHarness, write_config
from minebrew.harness.models import AgentSpec
from minebrew.runtime.base import RUNTIME_AGENT_LOG_DIR, BaseRuntime
from minebrew.runtime.models import ExecInput

# gemini-cli takes every model to have this window and compacts at half of it (model.compressionThreshold 0.5).
_ASSUMED_WINDOW = 1_048_576


class GeminiCliHarness(BaseHarness):
    """Run Google Gemini CLI in non-interactive mode.

    Config matches Harbor's setup of gemini-cli so trained behavior
    transfers: same settings.json shape (auth pinning, mcpServers object,
    experimental.skills, thinking-level model alias) and the same run flags.
    """

    NAME = "gemini_cli"
    VERSION = "0.66.0"
    PACKAGE = "@google/gemini-cli"

    def install_command(self) -> str:
        steps = [
            *install.node(),
            install.npm_package(self.PACKAGE, self.version),
            install.node_launcher("gemini", self.PACKAGE, "bundle/gemini.js"),
        ]
        return install.ensure(self.prefix, steps, needs=["libstdc++"])

    def __init__(self, agent_spec: AgentSpec) -> None:
        super().__init__(agent_spec)
        self._gemini_dir = f"{self.home}/.gemini"  # GEMINI_CLI_HOME stands in for $HOME
        # Headless `gemini --prompt` cannot show the auth-method dialog, and its
        # auto-detection breaks when a custom GOOGLE_GEMINI_BASE_URL is set (the
        # gateway case), so pin API-key auth.
        self._config: dict = {
            "security": {"auth": {"selectedType": "gemini-api-key"}},
            # The same half of our window as gemini-cli leaves of the one it assumes.
            "model": {"compressionThreshold": round(0.5 * self.context_window / _ASSUMED_WINDOW, 4)},
            # The gateway maps only function declarations, so Google's server-side web tools stay out.
            "tools": {"exclude": ["google_web_search", "web_fetch"]},
            "privacy": {"usageStatisticsEnabled": False},
            "general": {"enableAutoUpdate": False, "enableAutoUpdateNotification": False},
            "telemetry": {"enabled": False},
        }
        self._run_model = self.model_name

        if self.mcp_servers:
            servers: dict[str, dict] = {}
            for server in self.mcp_servers:
                if server.transport == "stdio":
                    servers[server.name] = {"command": server.command, "args": server.args}
                elif server.transport == "streamable-http":
                    servers[server.name] = {"httpUrl": server.url}
                else:  # sse
                    servers[server.name] = {"url": server.url}
            self._config["mcpServers"] = servers

        # Thinking level rides on a custom model alias, the CLI's only
        # non-interactive way to set a thinkingConfig.
        reasoning_effort = self.settings.get("reasoning_effort")
        if self.model_name and reasoning_effort:
            effort = str(reasoning_effort)
            self._run_model = f"minebrew-{self.model_name}-{effort}"
            self._config["modelConfigs"] = {
                "customAliases": {
                    self._run_model: {
                        "modelConfig": {
                            "model": self.model_name,
                            "generateContentConfig": {
                                "thinkingConfig": {
                                    "includeThoughts": True,
                                    "thinkingLevel": effort.upper(),
                                },
                            },
                        }
                    }
                }
            }

        self._config["experimental"] = {"skills": True}

    async def setup(self, runtime: BaseRuntime) -> None:
        await self.copy_skills(runtime, f"{self._gemini_dir}/skills")

    def run_steps(self, instruction: str) -> list[ExecInput]:
        env: dict[str, str] = {
            "GEMINI_CLI_TRUST_WORKSPACE": "true",
            **self.env,
            "GEMINI_CLI_HOME": self.home,
        }

        flags: list[str] = ["--yolo"]
        if self._run_model:
            flags.append(f"--model={shlex.quote(self._run_model)}")

        return [
            ExecInput(
                command=(
                    write_config(f"{self._gemini_dir}/settings.json", json.dumps(self._config, indent=2)) + " && "
                    # The gateway injects GOOGLE_API_KEY / GOOGLE_API_URL; the
                    # Gemini CLI reads GEMINI_API_KEY / GOOGLE_GEMINI_BASE_URL,
                    # so map one onto the other to route calls at the proxy.
                    'export GEMINI_API_KEY="$GOOGLE_API_KEY" '
                    'GOOGLE_GEMINI_BASE_URL="$GOOGLE_API_URL" && '
                    f"set -o pipefail && {self.prefix}/bin/gemini {' '.join(flags)} "
                    f"--prompt={shlex.quote(instruction)} "
                    f"2>&1 </dev/null | tee {RUNTIME_AGENT_LOG_DIR}/gemini-cli.txt"
                ),
                env=env,
            )
        ]
