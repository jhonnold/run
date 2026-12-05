import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from time import monotonic as time_now
from time import sleep

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.db import (
    SqlActivityStore,
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSettingsStore,
)
from run_app.app import build_app
from run_app.models import (
    Activity,
    ActivityType,
    BuildState,
    Phase,
    Proposal,
    Result,
    SkeletonWeek,
)
from run_app.recovery import block_start, recovery_block
from tests.plans import HALF, STARTS_ON, TEMPLATE, ZONES, design_plan

AT = datetime(2027, 3, 29, 5, tzinfo=UTC)
RACE = Activity(
    3001,
    ActivityType.RUN,
    "Spring Half",
    datetime(2027, 3, 28, 8),  # noqa: DTZ001 - local time, no offset
    datetime(2027, 3, 28, 15, tzinfo=UTC),
    5922,
    21_300,
    168,
)


def test_the_event_result_is_the_goal_event_of_the_last_block_and_its_race(
    migrated_engine: Engine,
) -> None:
    plans, builds = SqlPlanStore(migrated_engine), SqlPlanBuildStore(migrated_engine)
    build = builds.start(HALF, AT)
    builds.finish(build.id, BuildState.READY, AT)
    event_plan = plans.approve(plans.add_pending(build.id, design_plan(), STARTS_ON, 0, AT).id, AT)
    first = block_start(HALF.run_on)
    block = recovery_block(first, 2, TEMPLATE, ZONES, 64_000, today=first)
    event = {"name": "Spring Half", "distance_m": 21_097.5, "run_on": "2027-03-28", "goal_s": 6300}

    with TestClient(build_app()) as client:
        assert client.get("/api/event-result").json() is None
        added = plans.add_recovery(event_plan.id, block, first, 64_000, AT)
        assert added is not None
        no_race = client.get("/api/event-result").json()
        SqlActivityStore(migrated_engine).upsert([RACE])
        plans.save_event_activity(added.id, RACE.garmin_id)
        found = client.get("/api/event-result").json()

    assert no_race == {"plan_id": added.id, "event": event, "activity": None, "met": None}
    assert found == {
        "plan_id": added.id,
        "event": event,
        "activity": {
            "garmin_id": 3001,
            "name": "Spring Half",
            "distance_m": 21_300,
            "duration_s": 5922,
            "average_hr": 168,
        },
        "met": True,
    }


@pytest.mark.parametrize("sync_minutes", ["0", "30"])
def test_with_the_job_on_the_app_starts_the_block_and_records_the_race_the_day_after_the_event(
    migrated_engine: Engine, monkeypatch: pytest.MonkeyPatch, sync_minutes: str
) -> None:
    """The real today: the event was yesterday. With the Garmin poll off the job runs at once,
    with the race stored. Else the race comes only with the first poll, a fake that calls no
    one, and the job waits for it: its next check is a minute later."""
    yesterday = datetime.now().astimezone().date() - timedelta(days=1)
    first = yesterday - timedelta(days=yesterday.weekday(), weeks=11)
    weeks = tuple(
        SkeletonWeek(n, first + timedelta(weeks=n - 1), Phase.BASE, 30_000, 12_000)
        for n in range(1, 13)
    )
    plans, builds = SqlPlanStore(migrated_engine), SqlPlanBuildStore(migrated_engine)
    build = builds.start(replace(HALF, run_on=yesterday), AT)
    pending = plans.add_pending(build.id, Proposal(weeks, ()), first, 30_000, AT)
    builds.finish(build.id, BuildState.READY, AT, plan_id=pending.id)
    plans.approve(pending.id, AT)
    SqlResultStore(migrated_engine).save(Result(5000, 1260, first, "Time trial"), AT)
    SqlSettingsStore(migrated_engine).save_weekly_template(TEMPLATE)
    start = datetime.combine(yesterday, time(8))
    race = replace(RACE, started_at_local=start, started_at_utc=start.replace(tzinfo=UTC))
    if sync_minutes == "0":
        SqlActivityStore(migrated_engine).upsert([race])

    async def first_poll(
        poll: Callable[[], None],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        polled: asyncio.Event | None = None,
        then: Callable[[], None] | None = None,
    ) -> None:
        del poll, then
        await sleep(0.3)
        SqlActivityStore(migrated_engine).upsert([race])
        if polled is not None:
            polled.set()
        await asyncio.Event().wait()

    monkeypatch.setattr("run_app.app.poll_garmin", first_poll)
    monkeypatch.setenv("RUN_RECOVERY_JOB", "1")
    monkeypatch.setenv("RUN_GARMIN_SYNC_MINUTES", sync_minutes)

    with TestClient(build_app()) as client:
        deadline = time_now() + 10
        while (found := client.get("/api/event-result").json()) is None or not found["activity"]:
            assert time_now() < deadline, "no recovery block with its race in 10 s"
            sleep(0.05)
        active = client.get("/api/plans").json()["active"]

    assert (found["activity"]["garmin_id"], found["met"]) == (3001, True)
    assert (active["kind"], active["starts_on"]) == ("recovery", block_start(yesterday).isoformat())
    assert len(active["weeks"]) == 2
