# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Sandbox runtimes: the container a session runs in, from start to teardown.

``[runtime] backend`` names one: ``docker``, ``apptainer``, ``agentenv``, or your own ``BaseRuntime`` as
``package.module:Class`` or ``path/file.py:Class``. A backend is imported when a task first asks for it.
"""

from pathlib import Path

from minebrew.plugins import Registry
from minebrew.runtime.base import BaseRuntime
from minebrew.runtime.models import ExecInput, ExecResult, PrepareAction, RuntimeSettings, RuntimeSpec

RUNTIMES: Registry[BaseRuntime] = Registry(
    "runtime backend",
    BaseRuntime,
    {
        "docker": "minebrew.runtime.docker:DockerRuntime",
        "apptainer": "minebrew.runtime.apptainer:ApptainerRuntime",
        "agentenv": "minebrew.runtime.agentenv:AgentEnvRuntime",
    },
)


def backend(spec: RuntimeSettings) -> type[BaseRuntime]:
    """The class ``spec.backend`` names, refused if ``spec.options`` holds a key that backend does not read."""
    found = RUNTIMES.resolve(spec.backend)
    unknown = sorted(set(spec.options) - set(found.OPTIONS))
    if unknown:
        known = ", ".join(found.OPTIONS) or "none"
        raise ValueError(f"runtime.options of {spec.backend!r} has no {', '.join(unknown)}. It reads: {known}")
    return found


def create_runtime(spec: RuntimeSpec, session_id: str, session_dir: Path, run_id: str, gateway_url: str) -> BaseRuntime:
    """A sandbox of the backend ``spec.backend`` names, refused if the backend cannot do what ``spec`` asks."""
    runtime = backend(spec)(spec, session_id, session_dir, run_id, gateway_url)
    limits = {
        "GPUs": (spec.gpus > 0, runtime.supports_gpus),
        "CPU limits": (spec.cpus is not None, runtime.supports_cpu_limits),
        "memory limits": (spec.memory_mb is not None, runtime.supports_memory_limits),
        "a sandbox without internet": (not spec.allow_internet, runtime.can_disable_internet),
    }
    for what, (asked, supported) in limits.items():
        if asked and not supported:
            raise ValueError(f"runtime backend {spec.backend!r} does not support {what}")
    if not spec.allow_internet and spec.network not in (None, "", "host", "none"):
        raise ValueError("runtime.network must be unset, 'host' or 'none' when allow_internet is false")
    return runtime


__all__ = [
    "RUNTIMES",
    "BaseRuntime",
    "ExecInput",
    "ExecResult",
    "PrepareAction",
    "RuntimeSettings",
    "RuntimeSpec",
    "backend",
    "create_runtime",
]
