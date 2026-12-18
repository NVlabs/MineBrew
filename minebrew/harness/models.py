# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""What configures a harness, and what a finished agent run reports."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from minebrew.runtime.models import ExecInput


class MCPServerSpec(BaseModel):
    """An MCP server handed to agents that take tool servers."""

    model_config = ConfigDict(extra="forbid", use_attribute_docstrings=True)

    name: str
    """The name the agent lists the server under."""
    transport: Literal["stdio", "sse", "streamable-http"]
    """How the agent reaches the server. With ``stdio`` the agent starts it as a program; with ``sse`` and
    ``streamable-http`` it connects to a URL."""
    command: str | None = None
    """``stdio``: the program to start."""
    args: list[str] = Field(default_factory=list)
    """``stdio``: its arguments."""
    url: str | None = None
    """``sse`` and ``streamable-http``: where the server listens."""

    @model_validator(mode="after")
    def _validate_transport(self) -> MCPServerSpec:
        if self.transport == "stdio":
            if not self.command:
                raise ValueError("stdio transport requires command")
        elif self.transport in ("sse", "streamable-http"):
            if not self.url:
                raise ValueError(f"{self.transport} transport requires url")
        return self


class AgentSpec(BaseModel):
    """The ``[agent]`` table: which harness runs a task, and how it is set up."""

    model_config = ConfigDict(extra="forbid", protected_namespaces=(), use_attribute_docstrings=True)

    harness: str
    """A preset name, or your own harness as ``package.module:Class`` or ``path/file.py:Class``."""
    model_name: str | None = None
    """The model name the agent asks for. Presets that pick their tools by name need a real one. Unset, the agent
    asks for its preset's default or its own. ``pi`` has neither and needs one, as ``provider/model``."""
    settings: dict[str, Any] = Field(default_factory=dict)
    """Read by the harness. ``shell`` reads none. Every other preset takes ``version``, the agent release to install.
    ``context_window`` is the model's window. ``openhands_sdk`` and ``mini_swe_agent`` do not read it. ``vision``
    says whether the policy reads images. ``codex``, ``claude_code``, ``gemini_cli`` and ``mini_swe_agent`` do not
    read it."""
    env: dict[str, str] = Field(default_factory=dict)
    """Environment of the agent's process."""
    mcp_servers: list[MCPServerSpec] = Field(default_factory=list)
    custom_shell: ExecInput | None = None
    """The command the ``shell`` harness runs. The instruction is in ``$MINEBREW_INSTRUCTION``."""

    @model_validator(mode="after")
    def _shell_has_its_command(self) -> AgentSpec:
        if (self.harness == "shell") != (self.custom_shell is not None):
            raise ValueError('agent.custom_shell goes with agent.harness = "shell", and only with it')
        if self.custom_shell is not None and self.mcp_servers:
            raise ValueError("agent.mcp_servers cannot be combined with agent.custom_shell")
        return self


class AgentRunResult(BaseModel):
    """Terminal result for the agent execution."""

    status: Literal["completed", "failed", "timeout"]
    return_code: int
    error: str | None = None
