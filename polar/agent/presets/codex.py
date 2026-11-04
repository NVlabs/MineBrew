"""Codex CLI harness — https://github.com/openai/codex"""

from __future__ import annotations

import json
import shlex

from polar.agent import install
from polar.agent.base import GATEWAY_URL, BaseHarness, write_config
from polar.runtime.base import RUNTIME_AGENT_LOG_DIR, BaseRuntime
from polar.runtime.models import ExecInput

_SHA256 = {"0.166.0": "a0bf572d2f93f056c6712a6da348e96078dc84f3885fd7be67807ef389cb3978"}
# Training must sample at the same model_reasoning_effort eval runs default to.
DEFAULT_REASONING_EFFORT = "high"
# Keep a slug codex knows: an unknown one gets no apply_patch tool at all.
DEFAULT_MODEL_NAME = "gpt-5.5"


class CodexHarness(BaseHarness):
    """Run OpenAI Codex CLI in non-interactive mode against a custom ``polar`` provider.

    Under the built-in OpenAI provider codex keeps remote compaction and
    WebSockets on, neither of which the gateway serves, and its idle timeout
    cannot be changed. A custom provider speaking the Responses API turns both
    off and takes its key from ``OPENAI_API_KEY``, so no ``auth.json`` is needed.
    """

    NAME = "codex"
    VERSION = "0.166.0"

    def install_command(self) -> str:
        asset = "codex-x86_64-unknown-linux-musl"  # static, so one build serves both libcs
        url = f"https://github.com/openai/codex/releases/download/rust-v{self.version}/{asset}.tar.gz"
        steps = [
            install.fetch((url, install.pinned(_SHA256, self.NAME, self.version))),
            install.untar("bin"),
            f'mv "$P/bin/{asset}" "$P/bin/codex"',
        ]
        return install.ensure(self.prefix, steps)

    async def setup(self, runtime: BaseRuntime) -> None:
        # Host-uploaded files keep the host UID, which blocks codex's
        # exec_command-based edits (cat/tee/open) on a non-root container
        # user. Other harnesses survive by rm+recreating the file. Best-effort;
        # a no-op on images without sudo.
        workdir = runtime.spec.workdir or runtime.runtime_session_dir
        await runtime.exec(f'sudo chown -R "$(id -u):$(id -g)" {shlex.quote(workdir)} 2>/dev/null || true')
        await self.copy_skills(runtime, "$HOME/.agents/skills")

    def run_steps(self, instruction: str) -> list[ExecInput]:
        flags = [
            "--dangerously-bypass-approvals-and-sandbox",
            "--skip-git-repo-check",
            f"--model {shlex.quote(_cli_model_name(self.model_name))}",
            "--json",
            "--enable unified_exec",
        ]
        for key, cli, default in [
            ("reasoning_effort", "model_reasoning_effort", DEFAULT_REASONING_EFFORT),
            ("reasoning_summary", "model_reasoning_summary", None),
        ]:
            value = self.settings.get(key, default)
            if value is not None:
                flags.append(f"-c {cli}={shlex.quote(str(value))}")

        env = {**self.env, "CODEX_HOME": self.home}
        return [
            ExecInput(
                command=(
                    write_config(f"{self.home}/config.toml", self._config_toml()) + " && "
                    f"set -o pipefail && {self.prefix}/bin/codex exec {' '.join(flags)} -- {shlex.quote(instruction)} "
                    f"2>&1 </dev/null | tee {RUNTIME_AGENT_LOG_DIR}/codex.txt"
                ),
                env=env,
            )
        ]

    def postrun_steps(self) -> list[ExecInput]:
        return [
            ExecInput(
                command=(
                    'if [ -d "$CODEX_HOME/sessions" ]; then '
                    f"rm -rf {RUNTIME_AGENT_LOG_DIR}/sessions && "
                    f'cp -R "$CODEX_HOME/sessions" {RUNTIME_AGENT_LOG_DIR}/sessions; '
                    "fi"
                ),
                env={"CODEX_HOME": self.home},
            )
        ]

    def _config_toml(self) -> str:
        tables: dict[str, dict] = {
            "": {
                "model_provider": "polar",
                "model_context_window": self.context_window,
                "web_search": str(self.settings.get("web_search", "disabled")),
                "check_for_update_on_startup": False,
            },
            "analytics": {"enabled": False},
            "feedback": {"enabled": False},
            "otel": {"metrics_exporter": "none"},
            "model_providers.polar": {
                # Not "OpenAI": that name alone turns remote compaction back on.
                "name": "polar",
                "base_url": GATEWAY_URL,
                "env_key": "OPENAI_API_KEY",
                "wire_api": "responses",
                # Codex's watchdog counts parsed events, so the gateway's keepalives do not reset it.
                "stream_idle_timeout_ms": 3_600_000,
            },
        }
        for server in self.mcp_servers:
            entry = {"command": server.command, "args": server.args} if server.transport == "stdio" else {"url": server.url}
            tables[f"mcp_servers.{json.dumps(server.name)}"] = entry
        return "\n".join(_toml_table(name, values) for name, values in tables.items())


def _toml_table(name: str, values: dict) -> str:
    """One TOML table of plain values; root keys come first, under no header."""
    lines = [f"[{name}]"] if name else []
    lines += [f"{key} = {json.dumps(value)}" for key, value in values.items()]  # JSON scalars and lists are TOML
    return "\n".join(lines) + "\n"


def _cli_model_name(model_name: str | None) -> str:
    model = model_name or DEFAULT_MODEL_NAME
    for prefix in ("openai/", "anthropic/", "google/", "gcp/google/"):
        if model.startswith(prefix):
            return model[len(prefix):]
    return model
