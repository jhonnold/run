"""Seed the adjust spec after `seed.py`: a maintenance plan that started last Monday, whose
threshold run and easy run of the last days were missed. The startup link run marks them missed,
and the startup trigger check then adjusts the plan with the fake proposer before the tests.

The missed threshold run is 2 or 3 days back and the missed easy run 1 to 3 days before it, on
days with no seeded activity: so both are missed and inside the last 7 days on any weekday, and
the threshold run counts from 06:00 the morning after its day at any time of day. Last Saturday's
long run links to the seeded 16 km run (id 5), whose pace is in the easy zone, with a stored
activity file. Weeks 3 and 4 hold an easy run on Monday, a threshold run on Wednesday and a long
run on Saturday; Friday is a free run day. Nothing is planned for the rest of this week.
"""

from datetime import UTC, date, datetime, timedelta

from run_app import config
from run_app.adapters.db import (
    SqlActivityFileStore,
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSettingsStore,
    create_db_engine,
)
from run_app.models import (
    ActivityFile,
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
from tests.fit_files import FitLap, recorded_run

KM = 1000.0
SEEDED_RUN_DAYS = {Weekday.TUESDAY, Weekday.THURSDAY, Weekday.SATURDAY}
"""The days of the weeks before this one that hold a run of `seed.py`."""

today = date.today()
this_monday = today - timedelta(days=today.weekday())
monday = this_monday - timedelta(weeks=1)
"""The first day of the plan: last Monday."""
at = datetime.now(UTC)


def free(on: date) -> bool:
    """No run of `seed.py` is on the day: this week holds only today's runs."""
    return on >= this_monday or list(Weekday)[on.weekday()] not in SEEDED_RUN_DAYS


def run(on: date, run_type: RunType, km: float, description: str = "") -> RunSession:
    return RunSession(on, run_type, km * KM, ZONE_OF[run_type], description)


threshold_on, easy_on = [d for d in (today - timedelta(days=n) for n in range(2, 7)) if free(d)][:2]
sessions = [
    run(easy_on, RunType.EASY, 5),
    run(threshold_on, RunType.THRESHOLD, 8, "Hill reps"),
    run(monday + timedelta(days=5), RunType.LONG, 16),
]
for week in (2, 3):
    start = monday + timedelta(weeks=week)
    sessions += [
        run(start, RunType.EASY, 5),
        run(start + timedelta(days=2), RunType.THRESHOLD, 8, "Hill reps"),
        run(start + timedelta(days=5), RunType.LONG, 16),
    ]
sessions.sort(key=lambda s: s.on)

engine = create_db_engine(config.database_url())
settings = SqlSettingsStore(engine)
settings.save_units(Units(DistanceUnit.MILES, WeightUnit.POUNDS))
settings.save_weekly_template(
    WeeklyTemplate(
        run_days=frozenset({Weekday.MONDAY, Weekday.WEDNESDAY, Weekday.FRIDAY, Weekday.SATURDAY}),
        long_run_day=Weekday.SATURDAY,
        lifting_days=frozenset(),
        max_session_min=75,
        max_long_run_min=150,
    )
)
SqlResultStore(engine).save(Result(5000, 1200, today, "Park 5K", 1000), at)

builds = SqlPlanBuildStore(engine)
build = builds.start_maintenance(29_000, None, at)
plans = SqlPlanStore(engine)
weeks = maintenance_weeks(monday, range(1, 5), sessions, ())
pending = plans.add_pending(build.id, Proposal(weeks, tuple(sessions)), monday, 29_000, at)
# A finished build with no call to Claude: the trigger's call is the only one this week.
builds.finish(build.id, BuildState.READY, at, plan_id=pending.id)
plans.approve(pending.id, at)

# The long run's file is stored, so that its review never asks Garmin.
SqlActivityFileStore(engine).add(ActivityFile(5, at, recorded_run([FitLap("active", 16e3, 5280, 140)])))
engine.dispose()
