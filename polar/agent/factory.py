"""Harness factory with built-in name map and import_path support."""

from __future__ import annotations

from polar._imports import import_subclass
from polar.agent.base import BaseHarness
from polar.agent.models import AgentSpec


def _builtin_harness_map() -> dict[str, type[BaseHarness]]:
    """Lazy import to avoid circular imports at module level."""
    from polar.agent import presets

    return {cls.NAME: cls for cls in (getattr(presets, name) for name in presets.__all__)}


def create_harness(agent_spec: AgentSpec) -> BaseHarness:
    """Resolve and instantiate a harness from an AgentSpec."""
    if agent_spec.import_path is not None:
        cls = _import_harness_class(agent_spec.import_path)
        return cls(agent_spec)

    if agent_spec.harness is not None:
        harness_map = _builtin_harness_map()
        cls = harness_map.get(agent_spec.harness)
        if cls is None:
            raise ValueError(f"Unknown harness: {agent_spec.harness!r}")
        return cls(agent_spec)

    raise ValueError("AgentSpec must specify harness or import_path")


def _import_harness_class(import_path: str) -> type[BaseHarness]:
    return import_subclass(import_path, BaseHarness, kind="harness import path")
