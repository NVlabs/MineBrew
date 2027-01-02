from __future__ import annotations

import pytest

from minebrew.gateway.actor import GatewayActor
from minebrew.gateway.saved import SavedRollouts
from minebrew.task import SessionResult, TaskSpec
from minebrew.trajectory.models import Trajectory


def _task(name: str | None) -> TaskSpec:
    return TaskSpec(
        instruction=f"Do {name}.",
        runtime={"image": "fake"},
        agent={"harness": "codex"},
        evaluator={"strategy": "session_completed"},
        metadata={"task_name": name} if name else {},
    )


def _save(root, task: TaskSpec, task_id: str, session_id: str, status: str = "COMPLETED") -> None:
    """Save a session the way the gateway that ran it does."""
    gateway = object.__new__(GatewayActor)
    gateway._save_dir, gateway._keep_routes = root, False
    gateway._persist(
        SessionResult(
            session_id=session_id,
            task_id=task_id,
            status=status,
            trajectory=Trajectory(status=status, traces=[]),
            metadata=task.metadata,
        )
    )


def test_a_task_counts_as_run_once_a_session_of_it_did_not_end_in_error(tmp_path):
    fix, build, lint = _task("fix"), _task("build"), _task("lint")
    _save(tmp_path, fix, "run-of-fix", "ses-fix", status="ERROR")
    _save(tmp_path, build, "run-of-build", "ses-build", status="TIMEOUT")
    _save(tmp_path, lint, "run-1-of-lint", "ses-lint-1", status="ERROR")
    _save(tmp_path, lint, "run-2-of-lint", "ses-lint-2")
    saved = SavedRollouts(tmp_path)

    assert fix not in saved
    assert build in saved
    assert lint in saved
    assert _task("never-run") not in saved


def test_tasks_without_metadata_cannot_be_told_apart(tmp_path):
    with pytest.raises(ValueError, match="needs metadata"):
        assert _task(None) not in SavedRollouts(tmp_path)
