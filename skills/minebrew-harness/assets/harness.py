"""A harness for an agent of your own. Copy it to plugins/harness.py in the project and name it in the harness
file, by its path from the folder `mbrew` runs in:

  [agent]
  harness = "plugins/harness.py:MyAgent"
  model_name = "policy"       # the gateway answers with the policy whatever name the agent asks for

  [agent.settings]
  context_window = 131072     # the engine's context is this plus rollout.max_new_tokens
  max_turns = 200             # a setting of your own; read it from self.settings
"""

import json
import shlex

from minebrew.harness import GATEWAY_URL, BaseHarness, ExecInput, install, write_config


class MyAgent(BaseHarness):
    """Install `my-agent` into the task images and run it on a task."""

    NAME = "my_agent"  # names the install folder (self.prefix) and the agent's folder in a session (self.home)
    VERSION = "1.4.2"  # the release that is installed; `version` under [agent.settings] picks another

    def install_command(self) -> str:
        """Shell that installs the agent under self.prefix.

        It runs when a task image is built and again at the start of every session, where `install.ensure`
        makes it do nothing. Its text is part of the image's name: change it and every task image is built
        again, so pin exact versions. Leave the method out when the task images already hold the agent.
        """
        steps = [
            *install.node(),  # a private Node under the prefix: the task image's own is never touched
            install.npm_package("my-agent", self.version),
            install.node_launcher("my-agent", "my-agent", "dist/cli.js"),  # -> {prefix}/bin/my-agent
        ]
        # A Python agent instead: [*install.uv_python(f"my-agent=={self.version}"), install.venv_launcher("my-agent")]
        return install.ensure(self.prefix, steps, needs=["libstdc++"])  # Node needs it, and Alpine images lack it

    async def setup(self, runtime) -> None:
        """Runs in each session before the agent. `await runtime.exec(command)` runs shell in the sandbox."""
        # The task's Agent Skills, if it has any, into the folder the agent reads them from.
        await self.copy_skills(runtime, f"{self.home}/skills")

    def run_steps(self, instruction: str) -> list[ExecInput]:
        """The commands that run the agent on one task, in order. They run under bash, as root, in the task's
        workdir. One that exits non-zero ends the session as an error."""
        config = {
            "model": self.model_name,
            "base_url": GATEWAY_URL,  # write_config puts the gateway's OpenAI URL here (it ends in /v1)
            "context_window": self.context_window,
            "max_turns": int(self.settings.get("max_turns", 200)),
        }
        return [
            ExecInput(
                command=(
                    f"{write_config(f'{self.home}/config.json', json.dumps(config))} && "
                    f"{self.prefix}/bin/my-agent --config {self.home}/config.json "
                    f"--prompt {shlex.quote(instruction)} </dev/null"  # no stdin: nobody is there to answer
                ),
                # Laid over `[agent] env` and what the gateway sets: OPENAI_BASE_URL and OPENAI_API_KEY (and the
                # Anthropic and Google pairs), so an agent that reads those needs no config file at all.
                env={"MY_AGENT_TELEMETRY": "0"},
            )
        ]
