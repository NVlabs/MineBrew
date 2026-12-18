# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""OpenHands SDK harness: https://github.com/OpenHands/software-agent-sdk

Unlike the CLI presets, OpenHands ships as a Python SDK, so the install adds a
small runner script that builds the SDK agent and points its LLM at the
gateway (LLM_BASE_URL=$OPENAI_BASE_URL). Same idea, different launch shape.
"""

from __future__ import annotations

import json
import shlex

from minebrew.harness import install
from minebrew.harness.base import BaseHarness
from minebrew.runtime.base import RUNTIME_AGENT_LOG_DIR, BaseRuntime
from minebrew.runtime.models import ExecInput


class OpenHandsSdkHarness(BaseHarness):
    """Run OpenHands SDK agent via the runner script installed beside it."""

    NAME = "openhands_sdk"
    VERSION = "1.59.0"

    def install_command(self) -> str:
        packages = (f"openhands-sdk=={self.version}", f"openhands-tools=={self.version}")
        # In the prefix, so the marker's hash covers it. The braces keep the heredoc's end line clear of the "&&"
        # that chains the next step.
        runner = f"{{ cat > \"$P/run_agent.py\" <<'MINEBREW_RUNNER'\n{_RUNNER_SCRIPT}\nMINEBREW_RUNNER\n}}"
        return install.ensure(self.prefix, [*install.uv_python(*packages), runner], needs=["bash"])

    async def setup(self, runtime: BaseRuntime) -> None:
        await self.copy_skills(runtime, f"{self.home}/skills")

    def run_steps(self, instruction: str) -> list[ExecInput]:
        # Native LLM fields pass through as they are, like Harbor's LLM_CONFIG.
        llm = {"capability_overrides": {"supports_vision": self.vision}, **(self.settings.get("llm") or {})}
        llm.update({key: self.settings[key] for key in ("max_output_tokens", "reasoning_effort")
                    if self.settings.get(key) is not None})
        instruction_file = f"{self.home}/instruction.md"
        env: dict[str, str] = {
            "LLM_MODEL": self.model_name or "openai/gpt-5.4",
            "LLM_CONFIG": json.dumps(llm),
            "INSTRUCTION_FILE": instruction_file,
            "SKILL_PATHS": f"{self.home}/skills",
        }

        if self.mcp_servers:
            servers = [
                {
                    "name": s.name,
                    "transport": s.transport,
                    **({"command": s.command} if s.command else {}),
                    **({"args": s.args} if s.args else {}),
                    **({"url": s.url} if s.url else {}),
                }
                for s in self.mcp_servers
            ]
            env["MCP_SERVERS_JSON"] = json.dumps(servers)
        # Only set when configured, so the SDK's own iteration default applies, as in Harbor's setup of this agent.
        if self.settings.get("max_iterations") is not None:
            env["MAX_ITERATIONS"] = str(self.settings["max_iterations"])

        return [
            ExecInput(
                command=(
                    f"mkdir -p {self.home} && printf '%s' {shlex.quote(instruction)} > {instruction_file} && "
                    'export LLM_API_KEY="$OPENAI_API_KEY" LLM_BASE_URL="$OPENAI_BASE_URL" && '
                    f"set -o pipefail && {self.prefix}/venv/bin/python {self.prefix}/run_agent.py "
                    f"2>&1 | tee {RUNTIME_AGENT_LOG_DIR}/openhands-sdk.txt"
                ),
                env=env,
            )
        ]


_RUNNER_SCRIPT = r'''"""OpenHands SDK runner for MineBrew."""
from __future__ import annotations

import json
import os
from pathlib import Path


def _load_skills(skill_paths_raw: str) -> list[object]:
    if not skill_paths_raw:
        return []

    from openhands.sdk.context import Skill

    skills: list[object] = []
    seen: set[str] = set()
    for base_path_str in skill_paths_raw.split(":"):
        if not base_path_str:
            continue
        base_path = Path(base_path_str)
        if not base_path.exists():
            continue
        for skill_dir in base_path.iterdir():
            if not skill_dir.is_dir():
                continue
            skill_file = skill_dir / "SKILL.md"
            if not skill_file.exists():
                continue
            name = skill_dir.name
            if name in seen:
                continue
            seen.add(name)
            skills.append(
                Skill(
                    name=name,
                    content=skill_file.read_text(),
                    source=str(skill_file),
                    trigger=None,
                )
            )
    return skills


def _load_mcp_config() -> dict[str, object] | None:
    raw = os.environ.get("MCP_SERVERS_JSON")
    if not raw:
        return None

    mcp_servers = json.loads(raw)
    config: dict[str, object] = {"mcpServers": {}}
    for server in mcp_servers:
        if not isinstance(server, dict):
            continue
        name = str(server.get("name") or "mcp-server")
        transport = str(server.get("transport") or "stdio")
        server_cfg: dict[str, object] = {}
        if transport == "stdio":
            command = server.get("command")
            if command:
                server_cfg["command"] = command
            args = server.get("args")
            if args:
                server_cfg["args"] = args
        else:
            url = server.get("url")
            if url:
                server_cfg["url"] = url
        config["mcpServers"][name] = server_cfg
    return config if config["mcpServers"] else None


def main():
    os.environ["OPENHANDS_SUPPRESS_BANNER"] = "1"
    from openhands.sdk import LLM, Agent, AgentContext, Conversation, Tool
    from openhands.tools.file_editor import FileEditorTool
    from openhands.tools.task_tracker import TaskTrackerTool
    from openhands.tools.terminal import TerminalTool

    # Chat Completions even for gpt-5* names, which the SDK would send to the Responses API; no client-side
    # timeout, since the session timeout bounds a turn and the gateway keeps a slow one alive.
    llm = LLM(
        model=os.environ["LLM_MODEL"],
        api_key=os.environ["LLM_API_KEY"],
        base_url=os.environ["LLM_BASE_URL"],
        api_mode="chat",
        timeout=None,
        **json.loads(os.environ.get("LLM_CONFIG") or "{}"),
    )
    tools = [
        Tool(name=TerminalTool.name),
        Tool(name=FileEditorTool.name),
        Tool(name=TaskTrackerTool.name),
    ]

    agent_kwargs = {
        "llm": llm,
        "tools": tools,
        "agent_context": AgentContext(
            skills=_load_skills(os.environ.get("SKILL_PATHS", ""))
        ),
    }
    mcp_config = _load_mcp_config()
    if mcp_config is not None:
        agent_kwargs["mcp_config"] = mcp_config

    agent = Agent(**agent_kwargs)
    workspace = os.environ.get("WORKSPACE_BASE") or os.getcwd()

    conv_kwargs = dict(agent=agent, workspace=workspace)
    max_iterations = os.environ.get("MAX_ITERATIONS")
    if max_iterations:
        conv_kwargs["max_iteration_per_run"] = int(max_iterations)
    conversation = Conversation(**conv_kwargs)
    conversation.send_message(Path(os.environ["INSTRUCTION_FILE"]).read_text())
    conversation.run()
    conversation.close()

if __name__ == "__main__":
    main()
'''
