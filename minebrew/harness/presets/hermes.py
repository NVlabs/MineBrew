# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Hermes harness: https://github.com/NousResearch/hermes-agent"""

from __future__ import annotations

import json
import shlex

from minebrew.harness import install
from minebrew.harness.base import GATEWAY_URL, BaseHarness, comma_list, write_config
from minebrew.runtime.base import RUNTIME_AGENT_LOG_DIR, BaseRuntime
from minebrew.runtime.models import ExecInput

# A user-defined provider pins the OpenAI-compatible transport + gateway base
# URL explicitly. Hermes' built-in providers and `provider: auto` route by
# models.dev heuristics (and can mis-detect the model vendor), so we bypass them.
_PROVIDER = "minebrew"
_SHA256 = {"0.23.3": "061442bf28ee1abd47ef7d6884c5fd906ee0f478b4c3813a5b899ba16544f150"}
_PYTHON = "3.14.10"  # the lockfile of this release is for Python 3.14 only
# The CLI's own `hermes-cli` toolset without `browser`, whose first use installs a browser mid-run. Home Assistant,
# kanban and computer use are left out too; outside their own setups they stay hidden anyway.
_TOOLSETS = [
    "web", "terminal", "file", "vision", "image_gen", "skills", "tts", "todo", "memory", "session_search", "clarify",
    "code_execution", "delegation", "cronjob",
]


class HermesHarness(BaseHarness):
    """Run NousResearch's Hermes agent non-interactively (``hermes chat -q``).

    Routes through a user-defined ``providers.minebrew`` entry whose ``base_url`` is
    the gateway proxy and whose ``key_env`` is ``OPENAI_API_KEY`` (injected by the
    gateway as the session id), forcing the Chat Completions wire format.
    """

    NAME = "hermes"
    VERSION = "0.23.3"

    def install_command(self) -> str:
        # Hermes left PyPI after 0.19.0. A release is a git tag whose source refuses to be built into a wheel, so
        # the tree stays in the image and is installed in place from its own lockfile.
        source = f"https://github.com/NousResearch/hermes-agent/archive/refs/tags/v{self.version}.tar.gz"
        steps = [
            install.fetch((source, install.pinned(_SHA256, self.NAME, self.version))),
            install.untar("src", strip=1),
            'rm -rf "$P/src/tests" "$P/src/apps" "$P/src/website"',  # 190 MB the CLI never reads
            *install.uv_python(project="src", python=_PYTHON),
            # $P/bin holds only the hermes link: its terminal tool puts the directory it was started from on PATH.
            install.venv_launcher("hermes"),
        ]
        return install.ensure(self.prefix, steps, needs=["bash"])

    async def setup(self, runtime: BaseRuntime) -> None:
        await self.copy_skills(runtime, f"{self.home}/skills")

    def run_steps(self, instruction: str) -> list[ExecInput]:
        # Bare model id (no provider prefix); the gateway rewrites it anyway.
        model_id = (self.model_name or "gpt-5.4").rsplit("/", 1)[-1]

        # -q: single non-interactive query; -Q: quiet (final response only);
        # --yolo: bypass tool-approval prompts.
        flags = [
            "--yolo",
            "chat",
            f"-q {shlex.quote(instruction)}",
            "-Q",
            f"--model {shlex.quote(model_id)}",
            f"--provider {_PROVIDER}",
        ]
        toolsets = self.settings.get("toolsets")
        if toolsets is not None:
            flags.append(f"--toolsets {shlex.quote(comma_list(toolsets))}")

        return [
            ExecInput(
                command=(
                    write_config(f"{self.home}/config.yaml", json.dumps(self._build_config(model_id))) + " && "
                    f"set -o pipefail && {self.prefix}/bin/hermes {' '.join(flags)} "
                    f"2>&1 | tee {RUNTIME_AGENT_LOG_DIR}/hermes.txt"
                ),
                env={
                    "HERMES_HOME": self.home,
                    "TERMINAL_ENV": "local",
                    # Seconds without a parsed stream event before Hermes drops a turn; keepalives do not count.
                    "HERMES_LOCAL_STREAM_STALE_TIMEOUT": "3600",
                },
            )
        ]

    def _build_config(self, model_id: str) -> dict:
        config: dict = {
            "providers": {
                _PROVIDER: {
                    "base_url": GATEWAY_URL,
                    "key_env": "OPENAI_API_KEY",
                    "transport": "chat_completions",
                }
            },
            "platform_toolsets": {"cli": _TOOLSETS},  # the top-level `toolsets` key is no longer read
            # The flags pick the model too, but tool set-up reads provider and default from here: without them
            # vision_analyze is never offered and Hermes looks for vision on outside services. supports_vision hands
            # the pixels to this model instead of a side model. A set ollama_num_ctx skips the startup probes of
            # Ollama and llama.cpp endpoints; 0 adds no num_ctx.
            "model": {
                "provider": _PROVIDER,
                "default": model_id,
                "context_length": self.context_window,
                "ollama_num_ctx": 0,
                "supports_vision": self.vision,
            },
            # No turn cap and no effort unless set: Hermes then runs until it is done, at the effort the chat
            # template defaults to. The effort reaches the gateway as `reasoning_effort`.
            "agent": {key: self.settings[key] for key in ("max_turns", "reasoning_effort") if key in self.settings},
            # Disable the self-improvement loop so runs stay stateless and don't
            # write memory/profile files into the agent home. Past 10 tool iterations the skill review would also
            # fork the conversation into a side generation after the final answer.
            "memory": {"memory_enabled": False, "user_profile_enabled": False},
            "skills": {"creation_nudge_interval": 0},
            # Context compression and the delegation cap change what the model
            # sees. These are the values Harbor's setup of this agent had when this preset was written.
            "compression": {"enabled": True, "threshold": 0.85},
            "terminal": {"backend": "local", "timeout": 180},
            "delegation": {"max_iterations": 50},
            "checkpoints": {"enabled": False},
        }

        if self.mcp_servers:
            servers: dict[str, dict] = {}
            for server in self.mcp_servers:
                if server.transport == "stdio":
                    entry: dict = {"command": server.command}
                    if server.args:
                        entry["args"] = server.args
                else:
                    entry = {"url": server.url}
                servers[server.name] = entry
            config["mcp_servers"] = servers

        return config
