"""mini-SWE-agent harness — https://github.com/swe-agent/mini-swe-agent"""

from __future__ import annotations

import shlex

from polar.agent import install
from polar.agent.base import BaseHarness
from polar.runtime.base import RUNTIME_AGENT_LOG_DIR
from polar.runtime.models import ExecInput


class MiniSweAgentHarness(BaseHarness):
    """Run mini-SWE-agent non-interactively (``mini-swe-agent --yolo``).

    mini-SWE-agent talks to models only through LiteLLM. The gateway exposes an
    OpenAI-compatible endpoint and injects ``OPENAI_BASE_URL`` + ``OPENAI_API_KEY``
    into the run step, but LiteLLM's OpenAI provider reads the base URL from
    ``OPENAI_API_BASE`` — so we alias it. The model is forced onto the ``openai/``
    provider so LiteLLM uses that transport; the gateway rewrites the model id to
    the served model regardless, so the id itself is cosmetic.

    Matches the eval-side mini-swe-agent setup: ``--yolo`` (no confirmations),
    ``--cost-limit 0`` (disabled) plus ``MSWEA_COST_TRACKING=ignore_errors`` so the
    served model's missing price table doesn't error, ``MSWEA_CONFIGURED=true`` to
    skip the first-run interactive setup, and ``--exit-immediately`` to finish
    without prompting.
    """

    NAME = "mini_swe_agent"
    VERSION = "2.4.6"

    def install_command(self) -> str:
        # LiteLLM 1.106 imports its MCP handlers for any tool call; Harbor adds the same extras.
        packages = (f"mini-swe-agent=={self.version}", "litellm[mcp]", "orjson", "fastapi")
        return install.ensure(self.prefix, [*install.uv_python(*packages), install.venv_launcher("mini-swe-agent")])

    def run_steps(self, instruction: str) -> list[ExecInput]:
        model_id = (self.model_name or "gpt-5.4").rsplit("/", 1)[-1]
        cost_limit = self.settings.get("cost_limit", 0)

        # -c is a spec *list*, not a merge over the defaults: any -c suppresses
        # the packaged config, so "-c mini" comes first. The session timeout
        # bounds a turn, so LiteLLM waits as long as the gateway's liveness cap.
        configs = ["mini", "model.model_kwargs.timeout=3600"]
        step_limit = self.settings.get("step_limit")
        if step_limit is not None:
            configs.append(f"agent.step_limit={int(step_limit)}")
        flags = [
            "--yolo",
            f"--model={shlex.quote(f'openai/{model_id}')}",
            f"--task={shlex.quote(instruction)}",
            f"--cost-limit {shlex.quote(str(cost_limit))}",
            "--exit-immediately",
            *(f"-c {config}" for config in configs),
        ]

        return [
            ExecInput(
                command=(
                    # LiteLLM reads OPENAI_API_BASE; the gateway only sets OPENAI_BASE_URL.
                    'export OPENAI_API_BASE="$OPENAI_BASE_URL" && '
                    f"set -o pipefail && {self.prefix}/bin/mini-swe-agent {' '.join(flags)} "
                    f"2>&1 | tee {RUNTIME_AGENT_LOG_DIR}/mini-swe-agent.txt"
                ),
                env={
                    **self.env,
                    "MSWEA_CONFIGURED": "true",
                    "MSWEA_COST_TRACKING": "ignore_errors",
                    "MSWEA_GLOBAL_CONFIG_DIR": self.home,
                    # The bundled price table instead of a download at import.
                    "LITELLM_LOCAL_MODEL_COST_MAP": "True",
                },
            )
        ]
