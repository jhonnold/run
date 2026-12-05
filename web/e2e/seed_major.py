"""Seed the major spec after `seed.py`: a maintenance plan that started last Monday, with a long
run yesterday that a shorter activity links to. The startup link marks it partial, and the startup
trigger check gives a major proposal with the fake proposer, which waits for approval.

Yesterday is free of `seed.py` runs on every weekday: this week holds only today's runs, and on a
Monday yesterday is last Sunday, which holds none. The partial long run fires at any time of day,
since its activity is linked, and yesterday is inside the 7-day lookback. No other session lies
before today, so no other trigger fires. Weeks 3 and 4 (next week and the week after) hold an
easy run on Monday, a threshold run on Wednesday and a long run on Saturday, and nothing else is
planned. So the first long run after today is always week 3's Saturday, 6 to 12 days ahead: the
fake cuts it from 16 to 14.4 km, and the proposal never expires during the tests.
"""

from datetime import UTC, date, datetime, timedelta

from run_app import config
from run_app.adapters.db import (
    SqlActivityStore,
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSettingsStore,
    create_db_engine,
)
from run_app.models import (
    Activity,
    ActivityType,
    BuildState,
    DistanceUnit,
    Proposal,
    Result,
    RunSession,
    RunType,
    Units,
    Weekday,
    WeeklyTemplate,
    WeightUnit,
)
from run_app.plan import ZONE_OF, maintenance_weeks

KM = 1000.0
PARTIAL_ID = 9001
"""The Garmin id of the activity of the partial long run."""


def run(on: date, run_type: RunType, km: float, description: str = "") -> RunSession:
    return RunSession(on, run_type, km * KM, ZONE_OF[run_type], description)


def first_monday(today: date) -> date:
    """The first day of the plan: last Monday."""
    return today - timedelta(days=today.weekday(), weeks=1)


def sessions(today: date) -> list[RunSession]:
    """The partial long run of yesterday, then weeks 3 and 4."""
    monday = first_monday(today)
    planned = [run(today - timedelta(days=1), RunType.LONG, 20)]
    for week in (2, 3):
        start = monday + timedelta(weeks=week)
        planned += [
            run(start, RunType.EASY, 5),
            run(start + timedelta(days=2), RunType.THRESHOLD, 8, "Hill reps"),
            run(start + timedelta(days=5), RunType.LONG, 16),
        ]
    return planned


def partial_activity(today: date) -> Activity:
    """15 km of the 20 km long run, under the 80% of a full one."""
    on = today - timedelta(days=1)
    start = datetime(on.year, on.month, on.day, 8)  # noqa: DTZ001 - local time, no offset
    return Activity(
        garmin_id=PARTIAL_ID,
        type=ActivityType.RUN,
        name="Seeded long run",
        started_at_local=start,
        started_at_utc=start.replace(tzinfo=UTC),
        duration_s=5400,
        distance_m=15 * KM,
    )


def main() -> None:
    today, at = date.today(), datetime.now(UTC)
    engine = create_db_engine(config.database_url())
    settings = SqlSettingsStore(engine)
    settings.save_units(Units(DistanceUnit.MILES, WeightUnit.POUNDS))
    settings.save_weekly_template(
        WeeklyTemplate(
            run_days=frozenset(
                {Weekday.MONDAY, Weekday.WEDNESDAY, Weekday.FRIDAY, Weekday.SATURDAY}
            ),
            long_run_day=Weekday.SATURDAY,
            lifting_days=frozenset(),
            max_session_min=75,
            max_long_run_min=150,
        )
    )
    SqlResultStore(engine).save(Result(5000, 1200, today, "Park 5K", 1000), at)
    SqlActivityStore(engine).upsert([partial_activity(today)])

    builds = SqlPlanBuildStore(engine)
    build = builds.start_maintenance(29_000, None, at)
    plans = SqlPlanStore(engine)
    planned = sessions(today)
    monday = first_monday(today)
    weeks = maintenance_weeks(monday, range(1, 5), planned, ())
    pending = plans.add_pending(build.id, Proposal(weeks, tuple(planned)), monday, 29_000, at)
    builds.finish(build.id, BuildState.READY, at, plan_id=pending.id)
    plans.approve(pending.id, at)
    engine.dispose()


if __name__ == "__main__":
    main()
