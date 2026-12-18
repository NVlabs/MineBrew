from types import SimpleNamespace

import pytest

from minebrew.gateway.node import GatewayNodeManager
from minebrew.trajectory.builder.base import BaseTrajectoryBuilder
from minebrew.trajectory.models import CompletionSession, StrategySpec, Trajectory


class DummyBuilder(BaseTrajectoryBuilder):
    def __init__(self, *, status: str = "COMPLETED") -> None:
        self.status = status

    async def build(self, session: CompletionSession) -> Trajectory:
        return Trajectory(status=self.status, metadata={"session_id": session.session_id})


class PlainDefBuilder(DummyBuilder):
    def build(self, session: CompletionSession) -> Trajectory:
        return Trajectory(status=self.status, metadata={"session_id": session.session_id})


@pytest.mark.parametrize("builder", ["DummyBuilder", "PlainDefBuilder"])
def test_the_gateway_builds_with_the_builder_and_config_the_task_names(builder) -> None:
    spec = StrategySpec(strategy=f"{__name__}:{builder}", config={"status": "TIMEOUT"})
    storage = SimpleNamespace(load_completion_session=lambda session_id: CompletionSession(session_id=session_id))
    managed = SimpleNamespace(session_id="session-1", request=SimpleNamespace(builder=spec))

    trajectory = GatewayNodeManager._build_trajectory(SimpleNamespace(storage=storage), managed)

    assert trajectory.status == "TIMEOUT"
    assert trajectory.metadata["session_id"] == "session-1"
