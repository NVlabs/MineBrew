import asyncio

import pytest

from minebrew.gateway.dispatcher import ManagedSession, SessionDispatcher
from minebrew.gateway.timer import StageTimer


@pytest.mark.asyncio
async def test_a_session_passes_the_three_stages_in_order_and_a_cancelled_one_goes_straight_to_the_last(tmp_path):
    seen: list[tuple[str, str]] = []

    def stage(name: str):
        async def callback(managed: ManagedSession) -> None:
            seen.append((managed.session_id, name))
            if name == "postrun":
                managed.done.set_result(None)

        return callback

    dispatcher = SessionDispatcher(
        max_init_workers=1,
        max_run_workers=1,
        max_postrun_workers=1,
        on_init=stage("init"),
        on_run=stage("run"),
        on_postrun=stage("postrun"),
    )
    await dispatcher.start()
    ran, cancelled = (
        ManagedSession(session_id=name, request=None, timer=StageTimer(), session_dir=tmp_path, artifacts_dir=tmp_path)
        for name in ("ran", "cancelled")
    )
    cancelled.cancel_event.set()

    await dispatcher.enqueue(ran)
    await asyncio.wait_for(ran.done, timeout=5.0)
    await dispatcher.enqueue(cancelled)
    await asyncio.wait_for(cancelled.done, timeout=5.0)
    await asyncio.wait_for(dispatcher.stop(), timeout=5.0)

    assert seen == [("ran", "init"), ("ran", "run"), ("ran", "postrun"), ("cancelled", "postrun")]
    with pytest.raises(RuntimeError, match="not accepting"):
        await dispatcher.enqueue(ran)
