# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Host-authored Harbor task.toml: written as plain TOML, read back with tomllib."""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .axes import TaskAxes
from .models import ContractError, Proposal, SkillBundle

TASK_SCHEMA_VERSION = "1.3"
TASK_PACKAGE_ORG = "skill2env"
SKILL_DIR = "skill"

AGENT_TIMEOUT_SEC = 3600.0
VERIFIER_TIMEOUT_SEC = 600.0
ENVIRONMENT_BUILD_TIMEOUT_SEC = 1200.0
ENVIRONMENT_CPUS = 2
ENVIRONMENT_MEMORY_MB = 4096
ENVIRONMENT_STORAGE_MB = 4096
NO_NETWORK = {"network_mode": "no-network", "allowed_hosts": []}
REQUIRED_TABLES = ("task", "metadata", "agent", "verifier", "environment")


class TaskConfigError(ContractError):
    """Raised when task.toml is not valid TOML or misses a required table."""


def build_task_config(
    *,
    task_name: str,
    bundle: SkillBundle,
    proposal: Proposal,
    axes: TaskAxes,
) -> dict[str, Any]:
    keywords = list(dict.fromkeys(value for value in (bundle.id, proposal.id) if value.strip()))
    return {
        "schema_version": TASK_SCHEMA_VERSION,
        "task": {
            "name": f"{TASK_PACKAGE_ORG}/{task_name}",
            "description": proposal.title,
            "keywords": keywords,
            "authors": [{"name": TASK_PACKAGE_ORG}],
        },
        "metadata": {
            "source_skill": f"{bundle.provider}/{bundle.id}",
            "source_bundle_digest": bundle.digest,
            "skill_dir": SKILL_DIR,
            "proposal_id": proposal.id,
            "proposal_title": proposal.title,
            "capability": proposal.capability,
            **axes.to_dict(),
        },
        "agent": {**NO_NETWORK, "timeout_sec": AGENT_TIMEOUT_SEC},
        "verifier": {**NO_NETWORK, "timeout_sec": VERIFIER_TIMEOUT_SEC},
        "environment": {
            **NO_NETWORK,
            "build_timeout_sec": ENVIRONMENT_BUILD_TIMEOUT_SEC,
            "cpus": ENVIRONMENT_CPUS,
            "memory_mb": ENVIRONMENT_MEMORY_MB,
            "storage_mb": ENVIRONMENT_STORAGE_MB,
        },
    }


def write_task_toml(task_dir: Path, **fields: Any) -> Path:
    """Replace any agent-authored task.toml with the host version."""
    return write_toml(task_dir / "task.toml", build_task_config(**fields))


def record_base_image_pins(path: Path, digests: Mapping[str, str]) -> None:
    config = read_task_toml(path.read_text(encoding="utf-8"))
    config["metadata"]["base_image_pins"] = dict(digests)
    write_toml(path, config)


def read_task_toml(text: str) -> dict[str, Any]:
    try:
        config = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise TaskConfigError(f"task.toml is not valid TOML: {exc}") from exc
    missing = [name for name in REQUIRED_TABLES if not isinstance(config.get(name), dict)]
    if missing:
        raise TaskConfigError(f"task.toml misses tables: {', '.join(missing)}")
    return config


def write_toml(path: Path, config: Mapping[str, Any]) -> Path:
    text = dumps_toml(config)
    read_task_toml(text)
    path.write_text(text, encoding="utf-8")
    return path


def dumps_toml(config: Mapping[str, Any]) -> str:
    """Serialize nested dicts of strings, numbers, booleans and lists (arrays of tables included)."""
    lines: list[str] = []
    _emit_table(lines, [], config)
    return "\n".join(lines).strip() + "\n"


def _emit_table(lines: list[str], path: list[str], table: Mapping[str, Any]) -> None:
    def is_table_array(value: Any) -> bool:
        return isinstance(value, list) and bool(value) and all(isinstance(item, dict) for item in value)

    for key, value in table.items():
        if not isinstance(value, dict) and not is_table_array(value):
            lines.append(f"{_key(key)} = {_value(value)}")
    for key, value in table.items():
        child = [*path, _key(key)]
        if isinstance(value, dict):
            lines += ["", f"[{'.'.join(child)}]"]
            _emit_table(lines, child, value)
        elif is_table_array(value):
            for item in value:
                lines += ["", f"[[{'.'.join(child)}]]"]
                _emit_table(lines, child, item)


def _key(key: str) -> str:
    return key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else json.dumps(key, ensure_ascii=False)


def _value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_value(item) for item in value) + "]"
    raise TypeError(f"unsupported TOML value: {value!r}")
