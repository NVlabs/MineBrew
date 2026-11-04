"""OpenCode harness — https://github.com/anomalyco/opencode"""

from __future__ import annotations

import json
import shlex

from polar.agent import install
from polar.agent.base import BaseHarness, write_config
from polar.runtime.base import RUNTIME_AGENT_LOG_DIR, BaseRuntime
from polar.runtime.models import ExecInput

_SHA256 = {
    "1.19.5": {
        "gnu": "588310a336fa3b9df36b3f0225b26f679d453efaad0cf3d66c3651ef3ec1647a",
        "musl": "e8d5be23bf8f3f69bc3206f3311215c049329cd6afa7c06d733987cc2d33b568",
    },
}
# The ripgrep opencode 1.19 downloads on its first search when none is on PATH, unchecked; baked here instead.
_RIPGREP = (
    "https://github.com/BurntSushi/ripgrep/releases/download/15.1.0/ripgrep-15.1.0-x86_64-unknown-linux-musl.tar.gz",
    "1c9297be4a084eea7ecaedf93eb03d058d6faae29bbc57ecdaf5063921491599",
)
_PROVIDER = "polar"


class OpenCodeHarness(BaseHarness):
    """Run OpenCode CLI in non-interactive mode.

    The model is registered under a ``polar`` provider on the AI SDK's
    OpenAI-compatible client, so turns go out as Chat Completions (opencode's
    ``openai`` provider always speaks the Responses API). MCP servers use
    opencode's ``local``/``remote`` types, and permissions are bypassed with
    ``--dangerously-skip-permissions`` instead of enumerating permission keys.
    """

    NAME = "opencode"
    VERSION = "1.19.5"

    def install_command(self) -> str:
        sha256 = install.pinned(_SHA256, self.NAME, self.version)
        url = f"https://github.com/anomalyco/opencode/releases/download/v{self.version}/opencode-linux-x64{{}}.tar.gz"
        build = {"gnu": (url.format(""), sha256["gnu"]), "musl": (url.format("-musl"), sha256["musl"])}
        steps = [install.fetch(build), install.untar("bin"), install.fetch(_RIPGREP), install.untar("ripgrep", strip=1)]
        return install.ensure(self.prefix, steps, needs=["libstdc++"])

    @property
    def _xdg(self) -> dict[str, str]:
        """Per-session XDG dirs: opencode keeps its config, database, logs and caches under them."""
        return {f"XDG_{kind.upper()}_HOME": f"{self.home}/{kind}" for kind in ("config", "data", "cache", "state")}

    async def setup(self, runtime: BaseRuntime) -> None:
        config, cache = f"{self.home}/config/opencode", f"{self.home}/cache/opencode/bin"
        # node_modules in place stops the background npm install of opencode's plugin package at startup.
        await runtime.exec(
            f"mkdir -p {config}/node_modules {cache} && ln -sf {self.prefix}/ripgrep/rg {cache}/rg"
        )
        await self.copy_skills(runtime, f"{config}/skills")

    def run_steps(self, instruction: str) -> list[ExecInput]:
        model_id = (self.model_name or "openai/gpt-5.4").split("/", 1)[-1]
        config: dict = {
            "provider": {
                _PROVIDER: {
                    "npm": "@ai-sdk/openai-compatible",
                    "name": _PROVIDER,
                    "options": {
                        "baseURL": "{env:OPENAI_BASE_URL}",
                        "apiKey": "{env:OPENAI_API_KEY}",
                        "timeout": False,
                        "chunkTimeout": False,
                    },
                    # Without limit opencode never compacts; reasoning makes --variant set the effort.
                    "models": {
                        model_id: {
                            "reasoning": True,
                            "modalities": {"input": ["text", "image"] if self.vision else ["text"], "output": ["text"]},
                            "limit": {
                                "context": self.context_window,
                                "output": int(self.settings.get("max_tokens", 32768)),
                            },
                        }
                    },
                }
            },
            # The title is a second generation per session; the gateway serves no web tools.
            "agent": {"title": {"disable": True}},
            "permission": {"webfetch": "deny", "websearch": "deny"},
        }
        if self.mcp_servers:
            mcp_config: dict = {}
            for server in self.mcp_servers:
                if server.transport == "stdio":
                    command = [server.command, *server.args] if server.command else []
                    mcp_config[server.name] = {"type": "local", "command": command}
                else:  # sse or streamable-http; no 401-triggered OAuth discovery
                    mcp_config[server.name] = {"type": "remote", "url": server.url, "oauth": False}
            config["mcp"] = mcp_config

        flags = [f"--model={shlex.quote(f'{_PROVIDER}/{model_id}')}", "run", "--format=json"]
        if self.settings.get("reasoning_effort") is not None:
            flags.append(f"--variant={shlex.quote(str(self.settings['reasoning_effort']))}")
        return [
            ExecInput(
                command=(
                    write_config(f"{self.home}/config/opencode/opencode.json", json.dumps(config, indent=2)) + " && "
                    f"set -o pipefail && {self.prefix}/bin/opencode {' '.join(flags)} "
                    f"--dangerously-skip-permissions -- {shlex.quote(instruction)} "
                    f"2>&1 </dev/null | tee {RUNTIME_AGENT_LOG_DIR}/opencode.txt"
                ),
                env={
                    **self.env,
                    **self._xdg,
                    "OPENCODE_FAKE_VCS": "git",
                    "OPENCODE_DISABLE_MODELS_FETCH": "1",
                    "OPENCODE_DISABLE_LSP_DOWNLOAD": "1",
                    "OPENCODE_DISABLE_AUTOUPDATE": "1",
                },
            )
        ]
