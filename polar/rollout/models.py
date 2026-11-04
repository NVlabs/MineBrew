"""Task and result models shared by the trainer and the gateways."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from polar.agent.models import AgentSpec
from polar.runtime.models import RuntimeSpec
from polar.trajectory.models import EvaluatorSpec, StrategySpec, Trajectory


class SessionStatus(StrEnum):
    """How a rollout session ended."""

    COMPLETED = "COMPLETED"
    ERROR = "ERROR"
    TIMEOUT = "TIMEOUT"


def _default_builder_spec() -> StrategySpec:
    return StrategySpec(strategy="per_request")


class TaskSpec(BaseModel):
    """Validated container, harness, builder, and evaluator recipe."""

    model_config = ConfigDict(extra="forbid")

    runtime: RuntimeSpec
    agent: AgentSpec
    builder: StrategySpec = Field(default_factory=_default_builder_spec)
    evaluator: EvaluatorSpec
    metadata: dict[str, object] = Field(default_factory=dict)


class TaskRequest(TaskSpec):
    """One prompt group: its task spec, the instruction, and how many sessions run it."""

    task_id: str
    instruction: str
    num_samples: int = Field(ge=1)
    timeout_seconds: float = Field(gt=0)


class SessionTiming(BaseModel):
    """Per-session durations in milliseconds.

    `register_to_init_queue_ms` is the wait at the gateway before INIT starts; the other three
    cover runtime startup + prepare, agent harness execution, and post-run work (build/eval/teardown).
    """

    model_config = ConfigDict(extra="forbid")

    register_to_init_queue_ms: float = 0.0
    init_ms: float = 0.0
    run_ms: float = 0.0
    postrun_ms: float = 0.0


class SessionResult(BaseModel):
    """One finished session."""

    session_id: str
    task_id: str
    status: SessionStatus
    trajectory: Trajectory
    timing: SessionTiming = Field(default_factory=SessionTiming)
    node_id: str | None = None
    error: str | None = None
    metadata: dict[str, object] = Field(default_factory=dict)


class TaskResult(BaseModel):
    """Every session of one task."""

    task_id: str
    instruction: str
    results: list[SessionResult]
