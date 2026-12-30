"""pi with the pi-clm extension, which lets the model edit its own context: https://github.com/lolipopshock/pi-clm

Before each request pi-clm writes the conversation to a file. The model edits that file with its ordinary tools, and
the next request carries what it left there.
"""

from __future__ import annotations

import json

from minebrew.harness import install
from minebrew.harness.base import write_config
from minebrew.harness.presets.pi import PiHarness
from minebrew.runtime.base import BaseRuntime


class PiClmHarness(PiHarness):
    """The ``pi`` preset, with pi-clm beside it.

    ``[agent.settings.clm]`` is pi-clm's settings file, whose names and values its docs/configuration.md lists.
    """

    NAME = "pi_clm"
    VERSION = "1.8.0"  # the pi that pi-clm is developed and tested on
    EXTENSION = (  # pi-clm 1.2.0
        "https://github.com/lolipopshock/pi-clm/archive/a48ecdeac009c10da7e526e32ebf47ab8ab3f040.tar.gz",
        "d2e9530174ba137838d93772e060caa1055dca263857e1fba2eae60887c7af40",
    )

    def install_command(self) -> str:
        steps = [
            *install.node(),
            install.npm_package(self.PACKAGE, self.version),
            install.node_launcher("pi", self.PACKAGE, "dist/bundle/cli.js"),
            install.fetch(self.EXTENSION),
            install.untar("pi-clm", strip=1),
        ]
        return install.ensure(self.prefix, steps, needs=["libstdc++"])

    async def setup(self, runtime: BaseRuntime) -> None:
        await super().setup(runtime)
        settings = write_config(f"{self.home}/pi-clm/settings.json", json.dumps(self.settings.get("clm", {})))
        # pi loads what it finds in the extensions folder of its home.
        link = f"mkdir -p {self.home}/extensions && ln -sfn {self.prefix}/pi-clm {self.home}/extensions/pi-clm"
        done = await runtime.exec(f"{settings} && {link}")
        if done.return_code:
            raise RuntimeError(f"pi-clm was not set up: {done.stderr}")
