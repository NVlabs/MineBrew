# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""OpenCode 2 harness: https://github.com/anomalyco/opencode"""

from __future__ import annotations

import json
import shlex

from minebrew.harness.base import write_config
from minebrew.harness.presets.opencode import OpenCodeHarness
from minebrew.runtime.base import RUNTIME_AGENT_LOG_DIR, BaseRuntime
from minebrew.runtime.models import ExecInput

_SHA256 = {
    "2.3.2": {
        "gnu": "563b5d663637226b6e3bb4bb6803281bc39b0d2cd88db06d674b6420aab009b0",
        "musl": "4e952a67874cfdb4f53eeae5840f9813acc9f109c10e61bc26020271f56d7d84",
    },
}
_PROVIDER = "minebrew"
# Tools the model is not offered: the gateway serves no web or image tools, and nobody answers a question.
_HIDDEN = ("webfetch", "websearch", "experimental_image_generate", "question")


class OpenCodeV2Harness(OpenCodeHarness):
    """Run OpenCode 2 in non-interactive mode.

    It installs the way OpenCode 1 does, with its own checksums. The rest is a rewrite with its own config and
    launch syntax. A provider names the ``package`` that speaks its API and carries ``settings``; ours is the
    OpenAI-compatible one, so turns go out as Chat Completions. A reasoning effort is a model variant, picked as
    ``provider/model#variant``. ``--standalone`` gives the session a private server in place of the background
    service, ``--auto`` approves what no permission denies, and a given ``--title`` saves the second generation
    OpenCode would spend on naming the session.
    """

    NAME = "opencode_v2"
    VERSION = "2.3.2"
    SHA256 = _SHA256

    async def setup(self, runtime: BaseRuntime) -> None:
        config, cache = f"{self.home}/config/opencode", f"{self.home}/cache/opencode/bin"
        await runtime.exec(f"mkdir -p {config} {cache} && ln -sf {self.prefix}/ripgrep/rg {cache}/rg")
        await self.copy_skills(runtime, f"{config}/skills")

    def run_steps(self, instruction: str) -> list[ExecInput]:
        model_id = (self.model_name or "openai/gpt-5.4").split("/", 1)[-1]
        model: dict = {
            "capabilities": {
                "tools": True,
                "input": ["text", "image"] if self.vision else ["text"],
                "output": ["text"],
            },
            # Without limit OpenCode never compacts.
            "limit": {"context": self.context_window, "output": int(self.settings.get("max_tokens", 32768))},
        }
        selector = f"{_PROVIDER}/{model_id}"
        effort = self.settings.get("reasoning_effort")
        if effort is not None:
            # OpenCode builds a model's variants from the efforts it is told the model takes.
            model["capabilities"]["reasoning"] = {"supported": True, "effort": [str(effort)]}
            selector += f"#{effort}"
        config: dict = {
            "providers": {
                _PROVIDER: {
                    "name": _PROVIDER,
                    "package": "@opencode/ai/providers/openai-compatible",
                    "settings": {"baseURL": "{env:OPENAI_BASE_URL}", "apiKey": "{env:OPENAI_API_KEY}"},
                    "models": {model_id: model},
                }
            },
            "permission": dict.fromkeys(_HIDDEN, "deny"),
        }
        if self.mcp_servers:
            servers: dict = {}
            for server in self.mcp_servers:
                if server.transport == "stdio":
                    servers[server.name] = {"type": "local", "command": [server.command, *server.args]}
                else:  # sse or streamable-http; no 401-triggered OAuth discovery
                    servers[server.name] = {"type": "remote", "url": server.url, "oauth": False}
            config["mcp"] = {"servers": servers}

        flags = ["run", "--standalone", f"--model={shlex.quote(selector)}", "--format=json", "--auto", "--title=task"]
        return [
            ExecInput(
                command=(
                    write_config(f"{self.home}/config/opencode/opencode.json", json.dumps(config, indent=2)) + " && "
                    f"set -o pipefail && {self.prefix}/bin/opencode {' '.join(flags)} -- {shlex.quote(instruction)} "
                    f"2>&1 </dev/null | tee {RUNTIME_AGENT_LOG_DIR}/opencode_v2.txt"
                ),
                env={
                    **self._xdg,
                    "OPENCODE_DISABLE_MODELS_FETCH": "1",
                    "OPENCODE_DISABLE_AUTOUPDATE": "1",
                    "OPENCODE_DISABLE_FILEWATCHER": "1",  # it holds an inotify instance; root has 128 for all sessions
                },
            )
        ]
