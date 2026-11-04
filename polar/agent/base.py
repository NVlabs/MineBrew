"""Base harness contract for agent runners."""

from __future__ import annotations

import shlex
from abc import ABC, abstractmethod
from typing import ClassVar

from polar.agent.install import INSTALL_ROOT
from polar.agent.models import AgentRunResult, AgentSpec
from polar.runtime.base import RUNTIME_SESSION_DIR, BaseRuntime
from polar.runtime.models import ExecInput

# Stands for the gateway's OpenAI base URL in a config file; ``write_config`` fills it in from the run step's env,
# the only place the gateway env exists.
GATEWAY_URL = "__POLAR_GATEWAY_BASE_URL__"


def write_config(path: str, content: str) -> str:
    """A shell command that writes ``content`` to ``path``, with ``GATEWAY_URL`` replaced by ``$OPENAI_BASE_URL``."""
    directory = path.rsplit("/", 1)[0]
    return (
        f"mkdir -p {directory} && printf '%s' {shlex.quote(content)} "
        f'| sed "s|{GATEWAY_URL}|$OPENAI_BASE_URL|g" > {path}'
    )


class BaseHarness(ABC):
    """Abstract base for all agent harnesses.

    Each harness converts structured AgentSpec configuration into a sequence
    of ExecInput commands that the gateway node runs inside a runtime.
    """

    NAME: ClassVar[str]
    VERSION: ClassVar[str | None] = None  # the pinned upstream release; None installs nothing

    def __init__(
        self,
        agent_spec: AgentSpec,
    ) -> None:
        self.agent_spec = agent_spec
        self.model_name = agent_spec.model_name
        self.settings = agent_spec.settings
        self.env = agent_spec.env
        self.mcp_servers = agent_spec.mcp_servers
        self.skills_path = agent_spec.skills_path

    @property
    def version(self) -> str | None:
        version = self.settings.get("version", self.VERSION)
        return None if version is None else str(version)

    @property
    def prefix(self) -> str:
        """Where ``install_command()`` puts the agent and its runtime; presets launch it from ``{prefix}/bin``."""
        return f"{INSTALL_ROOT}/{self.NAME}-{self.version}"

    @property
    def context_window(self) -> int:
        """The model's context window, handed to the agent so it compacts before the gateway must cut the prompt."""
        return int(self.settings.get("context_window", 262144))

    @property
    def vision(self) -> bool:
        """Whether the policy reads images. Agents that ask their model's capabilities are told; without it they
        replace an image with a note instead of sending it."""
        return bool(self.settings.get("vision", True))

    @property
    def home(self) -> str:
        """The agent's config and state for this session, outside the workspace and away from ``$HOME``."""
        return f"{RUNTIME_SESSION_DIR}/{self.NAME}"

    def install_command(self) -> str | None:
        """One idempotent POSIX-sh snippet that installs the agent under ``prefix``; None if nothing to install.

        Recipes bake it into the task image and keep it as an INIT prepare step, where it is a no-op on a baked image.
        """
        return None

    async def setup(self, runtime: BaseRuntime) -> None:
        """Optional setup step run before the agent.

        Override to install packages, write config files, etc.
        """

    async def copy_skills(self, runtime: BaseRuntime, directory: str) -> None:
        """Copy the spec's skills into the directory the agent reads them from."""
        if self.skills_path:
            await runtime.exec(
                f"mkdir -p {directory} && cp -r {shlex.quote(self.skills_path)}/* {directory}/ 2>/dev/null || true"
            )

    @abstractmethod
    def run_steps(self, instruction: str) -> list[ExecInput]:
        """Return the ordered list of commands to execute the agent task."""

    def postrun_steps(self) -> list[ExecInput]:
        """Return best-effort commands to run during post-run teardown.

        This hook runs after trajectory building/evaluation has finished but
        before the runtime is stopped.
        """
        return []

    async def postprocess(
        self, runtime: BaseRuntime, result: AgentRunResult
    ) -> None:
        """Optional artifact collection after the run-step exec loop completes.

        ``result`` may represent a successful run, a command failure, or a
        step-level timeout.
        """
