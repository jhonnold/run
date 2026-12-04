"""Seed the recovery spec after `seed.py`: an event plan whose goal event, a half marathon, was
yesterday, and the race that finished it. The recovery job then starts the block at startup.

Whatever the day of the week, the event was yesterday, so the block starts on the Monday after
the event week: today on a Monday, else a later day. No session of the block is past yet. The
race of 1:38:42 beats the goal of 1:39:00. The template lifts on Tuesday, so week 1 of the block
has a mobility session, and runs on Wednesday, Friday and Sunday, apart from `seed.py`'s runs.
"""

from datetime import UTC, date, datetime, timedelta

from run_app import config
from run_app.adapters.db import (
    SqlActivityFileStore,
    SqlActivityStore,
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSettingsStore,
    create_db_engine,
)
from run_app.models import (
    Activity,
    ActivityFile,
    ActivityType,
    BuildState,
    DistanceUnit,
    Event,
    Phase,
    Proposal,
    Result,
    SkeletonWeek,
    Units,
    Weekday,
    WeeklyTemplate,
    WeightUnit,
)

KM = 1000.0
MILE_M = 1609.344
WEEKS = 12

today = date.today()
event_on = today - timedelta(days=1)
monday = event_on - timedelta(days=event_on.weekday(), weeks=WEEKS - 1)
"""The first day of the event plan, whose last week holds the event."""
at = datetime.now(UTC)

engine = create_db_engine(config.database_url())
settings = SqlSettingsStore(engine)
settings.save_units(Units(DistanceUnit.MILES, WeightUnit.POUNDS))
settings.save_weekly_template(
    WeeklyTemplate(
        run_days=frozenset({Weekday.WEDNESDAY, Weekday.FRIDAY, Weekday.SUNDAY}),
        long_run_day=Weekday.SUNDAY,
        lifting_days=frozenset({Weekday.TUESDAY}),
        max_session_min=75,
        max_long_run_min=150,
    )
)
settings.save_maintenance_target(25 * MILE_M)
SqlResultStore(engine).save(Result(5000, 1260, today - timedelta(days=30), "Time trial"), at)

weeks = tuple(
    SkeletonWeek(n, monday + timedelta(weeks=n - 1), Phase.BASE, (40 if n == 9 else 30) * KM, 0)
    for n in range(1, WEEKS + 1)
)
event = Event("Spring Half", 21_097.5, event_on, 5940)
builds = SqlPlanBuildStore(engine)
build = builds.start(event, at)
plans = SqlPlanStore(engine)
pending = plans.add_pending(build.id, Proposal(weeks, ()), monday, 29_000, at)
# A finished build, so that the restart does not mark it failed and nothing waits for it.
builds.finish(build.id, BuildState.READY, at, plan_id=pending.id)
plans.approve(pending.id, at)

start = datetime(event_on.year, event_on.month, event_on.day, 8)  # noqa: DTZ001 - local time
race = Activity(
    garmin_id=3001,
    type=ActivityType.RUN,
    name="Spring Half",
    started_at_local=start,
    started_at_utc=start.replace(tzinfo=UTC),
    duration_s=5922,
    distance_m=21_300,
    average_hr=168,
)
SqlActivityStore(engine).upsert([race])
# Garmin has no file of the race, so its review never asks Garmin for one.
SqlActivityFileStore(engine).add(ActivityFile(3001, at))
engine.dispose()
