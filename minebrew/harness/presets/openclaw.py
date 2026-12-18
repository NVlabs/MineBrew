# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""OpenClaw harness: https://github.com/openclaw/openclaw"""

from __future__ import annotations

import json
import shlex

from minebrew.harness import install
from minebrew.harness.base import GATEWAY_URL, BaseHarness, write_config
from minebrew.runtime.base import RUNTIME_AGENT_LOG_DIR, BaseRuntime
from minebrew.runtime.models import ExecInput


class OpenClawHarness(BaseHarness):
    """Run OpenClaw's embedded agent in headless mode (``openclaw agent --local``).

    OpenClaw never picks up ``OPENAI_BASE_URL`` from the environment, so the
    gateway endpoint is written into ``models.providers.openai.baseUrl``. The
    provider's API key is read from ``OPENAI_API_KEY`` (injected by the gateway
    as the session id).

    ``model_name`` is ``openai/<model>``; everything after the first ``/`` is the
    model id registered under the ``openai`` provider.
    """

    NAME = "openclaw"
    VERSION = "2026.10.9"
    PACKAGE = "openclaw"

    def install_command(self) -> str:
        steps = [
            *install.node(),
            install.npm_package(self.PACKAGE, self.version),
            install.node_launcher("openclaw", self.PACKAGE, "openclaw.mjs"),
            # The first launch runs the postinstall that --ignore-scripts skipped, writing into the package. Do it
            # now: a non-root task user or a read-only image cannot.
            '"$P/bin/openclaw" --version',
        ]
        return install.ensure(self.prefix, steps, needs=["libstdc++"])

    @property
    def _env(self) -> dict[str, str]:
        return {
            "OPENCLAW_HOME": self.home,
            "OPENCLAW_STATE_DIR": f"{self.home}/state",
            "OPENCLAW_CONFIG_PATH": f"{self.home}/openclaw.json",
        }

    async def setup(self, runtime: BaseRuntime) -> None:
        # `setup` creates the baseline config, workspace, and per-agent session
        # folders ("main" agent dir) that the embedded `--local` run expects.
        # --baseline initializes them without the interactive TTY wizard.
        await runtime.exec(f"{self.prefix}/bin/openclaw setup --baseline --workspace . </dev/null", env=self._env)
        await self.copy_skills(runtime, f"{self.home}/state/skills")

    def run_steps(self, instruction: str) -> list[ExecInput]:
        model_id = (self.model_name or "openai/gpt-5.4").split("/", 1)[-1]

        # `openclaw agent --local` requires a session target; `setup` registers
        # the "main" agent, so default to it.
        agent_id = str(self.settings.get("openclaw_agent_id", "main"))
        flags = [
            "--local",
            "--json",
            f"--agent {shlex.quote(agent_id)}",
            f"--model openai/{shlex.quote(model_id)}",
            # Harbor's setup of this agent defaulted --thinking to high when this preset was written; kept here.
            f"--thinking {shlex.quote(str(self.settings.get('thinking', 'high')))}",
        ]
        timeout = self.settings.get("timeout")
        if timeout is not None:
            flags.append(f"--timeout {int(timeout)}")

        return [
            ExecInput(
                command=(
                    write_config(f"{self.home}/openclaw.json", json.dumps(self._build_config(model_id))) + " && "
                    f"set -o pipefail && {self.prefix}/bin/openclaw agent {' '.join(flags)} "
                    f"--message {shlex.quote(instruction)} 2>&1 </dev/null | tee {RUNTIME_AGENT_LOG_DIR}/openclaw.txt"
                ),
                env=self._env,
            )
        ]

    def _build_config(self, model_id: str) -> dict:
        model = {
            "id": model_id,
            "name": model_id,
            "input": ["text", "image"] if self.vision else ["text"],
            "contextWindow": self.context_window,
            "maxTokens": int(self.settings.get("max_tokens", 32768)),
            "reasoning": True,
        }
        config: dict = {
            # No run deadline of its own (the CLI default is 600 s); the session timeout bounds the run.
            "agents": {"defaults": {"workspace": ".", "timeoutSeconds": 0}},
            "gateway": {"mode": "local"},
            # Headless --local runs have no messaging channel, and the gateway serves no web tools or embeddings.
            "tools": {"deny": ["message", "group:web"]},
            "memory": {"search": {"enabled": False}},
            "models": {
                "providers": {
                    "openai": {
                        "baseUrl": GATEWAY_URL,
                        "api": "openai-completions",
                        # Also bounds OpenClaw's idle watchdogs, which the gateway's keepalives do not reset.
                        "timeoutSeconds": 3600,
                        "models": [model],
                    }
                }
            },
        }

        if self.mcp_servers:
            servers: dict[str, dict] = {}
            for server in self.mcp_servers:
                if server.transport == "stdio":
                    entry: dict = {"command": server.command}
                    if server.args:
                        entry["args"] = server.args
                else:
                    entry = {"url": server.url, "transport": server.transport}
                servers[server.name] = entry
            config["mcp"] = {"servers": servers}

        return config
