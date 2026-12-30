# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""pi coding agent harness: https://github.com/earendil-works/pi"""

from __future__ import annotations

import json
import shlex

from minebrew.harness import install
from minebrew.harness.base import GATEWAY_URL, BaseHarness, write_config
from minebrew.harness.models import AgentSpec
from minebrew.runtime.base import RUNTIME_AGENT_LOG_DIR, BaseRuntime
from minebrew.runtime.models import ExecInput


class PiHarness(BaseHarness):
    """Run the pi coding agent CLI against the gateway.

    pi bakes provider base URLs into its model registry (there is no
    ``OPENAI_BASE_URL`` equivalent), so we drop a ``models.json`` into pi's
    agent dir that overrides the chosen provider's ``baseUrl`` to the gateway
    and registers the requested model under it.

    ``model_name`` must be ``provider/model`` form (e.g., ``openai/gpt-5.4``
    or ``openai/Qwen/Qwen3-4B-Instruct-2507``). Everything after the first
    ``/`` becomes the model id; provider names match pi's built-ins.
    """

    NAME = "pi"
    VERSION = "1.6.0"
    PACKAGE = "@earendil-works/pi-coding-agent"

    def __init__(self, agent_spec: AgentSpec) -> None:
        super().__init__(agent_spec)
        # The launch builds the harness of every agent table, so a wrong value stops the run there. In run_steps
        # it would fail every session, one by one.
        if not self.model_name or "/" not in self.model_name:
            form = "provider/model, such as openai/policy"
            raise ValueError(f"pi needs agent.model_name as {form} (got {self.model_name!r})")
        for server in self.mcp_servers:
            if server.transport == "sse":
                way_out = "give it a stdio or streamable-http one"
                raise ValueError(f"pi cannot use the SSE MCP server {server.name!r}: {way_out}")

    def install_command(self) -> str:
        steps = [
            *install.node(),
            install.npm_package(self.PACKAGE, self.version),
            install.node_launcher("pi", self.PACKAGE, "dist/bundle/cli.js"),
        ]
        return install.ensure(self.prefix, steps, needs=["libstdc++"])

    async def setup(self, runtime: BaseRuntime) -> None:
        await self.copy_skills(runtime, f"{self.home}/skills")

    def run_steps(self, instruction: str) -> list[ExecInput]:
        provider, model_id = self.model_name.split("/", 1)

        # pi forwards --thinking as `reasoning_effort` only for a reasoning model; vLLM hands it to the chat
        # template, which otherwise applies its own default effort.
        thinking = self.settings.get("thinking")
        compat = {
            "supportsDeveloperRole": False,
            "supportsReasoningEffort": thinking is not None,
            "supportsStore": False,
            "maxTokensField": "max_tokens",
        }
        compat.update(dict(self.settings.get("compat") or {}))
        model = {
            "id": model_id,
            "api": str(self.settings.get("api_type", "openai-completions")),
            "reasoning": thinking is not None,
            "input": ["text", "image"] if self.vision else ["text"],
            "contextWindow": self.context_window,
            "maxTokens": int(self.settings.get("max_tokens", 8192)),
        }
        if thinking in ("xhigh", "max"):
            model["thinkingLevelMap"] = {thinking: thinking}  # pi offers these levels only when mapped
        models = {"providers": {provider: {"baseUrl": GATEWAY_URL, "compat": compat, "models": [model]}}}
        settings = {
            # The session timeout bounds a turn; the gateway keeps a slow one alive.
            "httpIdleTimeoutMs": 0,
            # pi's own defaults, pinned because the harness file's context_window is tuned against them.
            "compaction": {"reserveTokens": 16384, "keepRecentTokens": 20000},
            "cacheWarming": "off",
            **(self.settings.get("settings") or {}),  # laid over the above, key by key
        }
        configs = [
            write_config(f"{self.home}/models.json", json.dumps(models)),
            write_config(f"{self.home}/settings.json", json.dumps(settings)),
        ]
        if self.mcp_servers:
            configs.append(write_config(f"{self.home}/mcp.json", json.dumps({"mcpServers": self._mcp_servers()})))

        flags = ["--mode json", "--no-session", f"--provider {shlex.quote(provider)}", f"--model {shlex.quote(model_id)}"]
        if thinking is not None:
            flags.append(f"--thinking {shlex.quote(str(thinking))}")
        return [
            ExecInput(
                command=(
                    " && ".join(configs) + " && "
                    # pipefail so a crashed pi is not masked by tee's exit 0; pi reads any non-TTY stdin to EOF.
                    f"set -o pipefail && {self.prefix}/bin/pi {' '.join(flags)} --print {shlex.quote(instruction)} "
                    f"</dev/null 2>&1 | tee {RUNTIME_AGENT_LOG_DIR}/pi.txt"
                ),
                env={
                    "PI_CODING_AGENT_DIR": self.home,
                    "PI_OFFLINE": "1",  # also stops the first-run fd/rg download
                    "PI_SKIP_VERSION_CHECK": "1",
                    "PI_TELEMETRY": "0",
                },
            )
        ]

    def _mcp_servers(self) -> dict[str, dict]:
        """pi's built-in MCP client takes stdio and streamable-http servers; ``__init__`` refuses legacy SSE."""
        servers: dict[str, dict] = {}
        for server in self.mcp_servers:
            if server.transport == "stdio":
                servers[server.name] = {"command": server.command, "args": server.args}
            else:
                servers[server.name] = {"type": "streamable-http", "url": server.url}
        return servers
