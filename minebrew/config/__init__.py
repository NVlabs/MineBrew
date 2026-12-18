# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""The run config: what a run's TOML files may hold, how they are read, and what must hold between keys.

  schema.py      every table and key, with its default and its documentation
  load.py        three files and command-line overrides into one ``Config``
  check.py       defaults that follow from other keys, and combinations that cannot run
  reference.py   the schema as text: ``mbrew help``, and the tables of docs/config.md
"""

import re

from minebrew.config.check import Machine
from minebrew.config.load import build, dumps, load
from minebrew.config.schema import Config

# Set for every run unless the shell already has them. Ray's memory monitor is off because task containers carry
# their own memory limits and Ray cannot reclaim their memory. Unbuffered output keeps a log file up to date.
ENV = {
    "PYTHONUNBUFFERED": "1",
    "TOKENIZERS_PARALLELISM": "true",
    "RAY_USAGE_STATS_ENABLED": "0",
    "VLLM_WORKER_MULTIPROC_METHOD": "spawn",
    "RAY_memory_monitor_refresh_ms": "0",
    "NCCL_NVLS_ENABLE": "0",
    "VLLM_ALLREDUCE_USE_SYMM_MEM": "0",
    "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
    "VLLM_ENGINE_READY_TIMEOUT_S": "1800",  # a large model compiles its kernels for over 10 minutes at its first start
}

_CREDENTIAL = re.compile(
    r"(?:^|[_-])(?:(?:api|access|private)?[_-]?keys?|password|secret|token|authorization|cookie|proxy)$",
    re.IGNORECASE,
)


def redacted(value, *, hide_env: bool = False):
    """Mask credential fields for display. The Board also hides every environment value."""
    if isinstance(value, list):
        return [redacted(item, hide_env=hide_env) for item in value]
    if not isinstance(value, dict):
        return value
    shown = {}
    for key, item in value.items():
        if hide_env and key == "env" and isinstance(item, dict):
            shown[key] = dict.fromkeys(item, "***")
        elif _CREDENTIAL.search(key) and item is not None:
            shown[key] = "***"
        else:
            shown[key] = redacted(item, hide_env=hide_env)
    return shown


__all__ = ["ENV", "Config", "Machine", "build", "dumps", "load", "redacted"]
