# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Claude Code harness: https://docs.anthropic.com/en/docs/claude-code"""

from __future__ import annotations

import json
import shlex

from minebrew.harness import install
from minebrew.harness.base import BaseHarness, comma_list, write_config
from minebrew.runtime.base import RUNTIME_AGENT_LOG_DIR, BaseRuntime
from minebrew.runtime.models import ExecInput

# From each release's manifest.json.
_SHA256 = {
    "2.1.316": {
        "gnu": "fd13c70000fec3f2116dfbcbb6121210b4a29328bf0e46210a59dd594a67d824",
        "musl": "8bc3d015479b8b87dfde3f69f9bdb96c658758a8eb31892fd8fbece8d8a08bcf",
    },
}
# Every model alias claude-code resolves, so no sub-agent or fallback request names a model the gateway lacks.
_MODEL_ALIASES = (
    "ANTHROPIC_MODEL",
    "ANTHROPIC_DEFAULT_FABLE_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "CLAUDE_CODE_SUBAGENT_MODEL",
)


class ClaudeCodeHarness(BaseHarness):
    """Run Claude Code CLI in non-interactive mode, the prompt on stdin as Harbor's setup of this agent passes it."""

    NAME = "claude_code"
    VERSION = "2.1.316"

    def install_command(self) -> str:
        sha256 = install.pinned(_SHA256, self.NAME, self.version)
        url = f"https://downloads.claude.ai/claude-code-releases/{self.version}/linux-x64{{}}/claude"
        binary = {"gnu": (url.format(""), sha256["gnu"]), "musl": (url.format("-musl"), sha256["musl"])}
        move = 'mkdir "$P/bin" && mv "$P/.download" "$P/bin/claude" && chmod +x "$P/bin/claude"'
        # claude-code refuses to start without bash or zsh.
        return install.ensure(self.prefix, [install.fetch(binary), move], needs=["bash"])

    async def setup(self, runtime: BaseRuntime) -> None:
        await self.copy_skills(runtime, f"{self.home}/skills")

    def run_steps(self, instruction: str) -> list[ExecInput]:
        # Configurable permission mode, defaulting to bypassPermissions,
        # the same mechanism Harbor's setup of this agent uses.
        permission_mode = str(self.settings.get("permission_mode", "bypassPermissions"))
        disallowed = [comma_list(self.settings["disallowed_tools"])] if self.settings.get("disallowed_tools") else []
        # The gateway serves no Anthropic server tools, and WebFetch summarizes pages with a side generation.
        if self.settings.get("disable_web_search", True):
            disallowed += ["WebSearch", "WebFetch"]
        flags: list[str] = [
            "--verbose",
            "--output-format=stream-json",
            f"--permission-mode={shlex.quote(permission_mode)}",
        ]
        for key, cli in [
            ("max_turns", "--max-turns"),
            ("reasoning_effort", "--effort"),
            ("append_system_prompt", "--append-system-prompt"),
            ("allowed_tools", "--allowedTools"),
            ("thinking_display", "--thinking-display"),
        ]:
            value = self.settings.get(key)
            if value is not None:
                flags.append(f"{cli}={shlex.quote(comma_list(value) if key == 'allowed_tools' else str(value))}")
        if disallowed:
            flags.append(f"--disallowedTools={shlex.quote(','.join(disallowed))}")
        overlay = self.settings.get("settings")  # a settings file path, or a dict laid over the user settings
        if overlay is not None:
            flags.append(f"--settings={shlex.quote(overlay if isinstance(overlay, str) else json.dumps(overlay))}")
        if self.model_name:
            flags.append(f"--model={shlex.quote(self.model_name)}")

        env: dict[str, str] = {
            "CLAUDE_CONFIG_DIR": self.home,
            # Allow bypassPermissions inside a container
            "IS_SANDBOX": "1",
            # Suppress Statsig / telemetry calls that the CLI otherwise makes
            # to api.anthropic.com even when ANTHROPIC_BASE_URL points elsewhere.
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "DISABLE_AUTOUPDATER": "1",
            # Harbor's setup of this agent enabled background tasks when this preset was written; kept the same.
            "FORCE_AUTO_BACKGROUND_TASKS": "1",
            "ENABLE_BACKGROUND_TASKS": "1",
            # The stream watchdog counts parsed events, which the gateway's pings never reach; the byte timer
            # is reset by them and is raised to its cap. The session timeout bounds a turn.
            "CLAUDE_ENABLE_STREAM_WATCHDOG": "0",
            "CLAUDE_BYTE_STREAM_IDLE_TIMEOUT_MS": "1800000",
            "API_TIMEOUT_MS": "3600000",
            # For a model it does not know, claude-code compacts at the window this names.
            "CLAUDE_CODE_AUTO_COMPACT_WINDOW": str(self.context_window),
        }
        for key, name in [
            ("max_thinking_tokens", "MAX_THINKING_TOKENS"),
            ("max_output_tokens", "CLAUDE_CODE_MAX_OUTPUT_TOKENS"),
            ("disable_adaptive_thinking", "CLAUDE_CODE_DISABLE_ADAPTIVE_THINKING"),
        ]:
            if self.settings.get(key):
                env[name] = str(int(self.settings[key]))
        if self.model_name:
            env.update(dict.fromkeys(_MODEL_ALIASES, self.model_name))

        if self.mcp_servers:
            config = write_config(f"{self.home}/.claude.json", json.dumps({"mcpServers": self._mcp_servers()}))
        else:
            config = f"mkdir -p {self.home}"
        return [
            ExecInput(
                command=(
                    f"{config} && set -o pipefail && printf '%s' {shlex.quote(instruction)} "
                    f"| {self.prefix}/bin/claude {' '.join(flags)} --print "
                    f"2>&1 | tee {RUNTIME_AGENT_LOG_DIR}/claude-code.txt"
                ),
                env=env,
            )
        ]

    def _mcp_servers(self) -> dict[str, dict]:
        servers: dict[str, dict] = {}
        for server in self.mcp_servers:
            if server.transport == "stdio":
                servers[server.name] = {"type": "stdio", "command": server.command, "args": server.args}
            else:
                # Claude Code's config type for streamable-http is "http".
                kind = "http" if server.transport == "streamable-http" else server.transport
                servers[server.name] = {"type": kind, "url": server.url}
        return servers
