from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.db import SqlActivityStore, SqlPlanBuildStore, SqlPlanStore
from run_app.app import build_app
from run_app.models import Activity, ActivityType, BuildState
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
