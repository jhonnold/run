"""Seed the links spec after `seed.py`: an event plan that started last Monday, its activities and
a pace zone result. The startup link run then links them before the first test.

Last week (week 1) holds an easy run and a marked lift on Tuesday, a threshold run on Thursday,
an easy run on Friday with no activity, and a long run on Saturday that the seeded 16 km run
covers only in part. A strength activity on Tuesday links to the marked lift. A 6 km run on
Sunday has no session. Today (week 2) holds an easy 5 km run, which the seeded 5 km run at 06:00
completes; the Park 5K at 08:00 is unplanned. The threshold run has an activity file with three
reps: one in the middle of the zone, one 10 s/km fast and one 10 s/km slow.
"""

from dataclasses import replace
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
    ExerciseKey,
    HandMark,
    LiftExercise,
    LiftingSession,
    PaceZoneName,
    Phase,
    Proposal,
    Result,
    RunSession,
    RunType,
    SessionState,
    SkeletonWeek,
    Units,
    Weekday,
    WeeklyTemplate,
    WeightUnit,
)
from run_app.pace_zones import pace_zones
from run_app.plan import ZONE_OF
from tests.fit_files import FitLap, recorded_run

KM = 1000.0
WEEKS = 12

today = date.today()
monday = today - timedelta(days=today.weekday()) - timedelta(weeks=1)
"""The first day of the plan: last Monday."""
at = datetime.now(UTC)


def run(day: int, run_type: RunType, km: float, description: str = "") -> RunSession:
    """A run session on a day of week 1: Monday is 0."""
    on = monday + timedelta(days=day)
    return RunSession(on, run_type, km * KM, ZONE_OF[run_type], description)


def activity(garmin_id: int, on: date, hour: int, km: float | None, minutes: int) -> Activity:
    start = datetime(on.year, on.month, on.day, hour)  # noqa: DTZ001 - local time, no offset
    return Activity(
        garmin_id=garmin_id,
        type=ActivityType.RUN if km is not None else ActivityType.STRENGTH,
        name="Seeded run" if km is not None else "Strength",
        started_at_local=start,
        started_at_utc=start.replace(tzinfo=UTC),
        duration_s=minutes * 60.0,
        distance_m=None if km is None else km * KM,
    )


engine = create_db_engine(config.database_url())
settings = SqlSettingsStore(engine)
settings.save_units(Units(DistanceUnit.MILES, WeightUnit.POUNDS))
settings.save_weekly_template(
    WeeklyTemplate(
        run_days=frozenset({Weekday.TUESDAY, Weekday.THURSDAY, Weekday.FRIDAY, Weekday.SATURDAY}),
        long_run_day=Weekday.SATURDAY,
        lifting_days=frozenset({Weekday.TUESDAY}),
        max_session_min=75,
        max_long_run_min=150,
    )
)
result = Result(5000, 1200, today, "Park 5K", 1000)
SqlResultStore(engine).save(result, at)

lift = LiftingSession(
    monday + timedelta(days=1),
    (
        LiftExercise(ExerciseKey.GOBLET_SQUAT, 3, 8, 16.0),
        LiftExercise(ExerciseKey.DEAD_BUG, 3, 10, 0.0),
    ),
    state=SessionState.COMPLETED,
    mark=HandMark(38, at),
)
sessions = (
    run(1, RunType.EASY, 5),
    run(3, RunType.THRESHOLD, 8, "Cruise intervals"),
    run(4, RunType.EASY, 5),
    run(5, RunType.LONG, 22),
    replace(run(0, RunType.EASY, 5), on=today),
)
weeks = tuple(
    SkeletonWeek(n, monday + timedelta(weeks=n - 1), Phase.BASE, 30 * KM, 16 * KM)
    for n in range(1, WEEKS + 1)
)
event = Event("Spring Half", 21_097.5, monday + timedelta(weeks=WEEKS, days=-1), 6300)
builds = SqlPlanBuildStore(engine)
build = builds.start(event, at)
plans = SqlPlanStore(engine)
pending = plans.add_pending(build.id, Proposal(weeks, sessions, (lift,)), monday, 29_000, at)
# A finished build, so that the restart does not mark it failed.
builds.finish(build.id, BuildState.READY, at, plan_id=pending.id)
plans.approve(pending.id, at)

SqlActivityStore(engine).upsert(
    [
        activity(2001, monday + timedelta(days=1), 18, None, 40),
        activity(2002, monday + timedelta(days=6), 7, 6, 36),
    ]
)
zone = next(z for z in pace_zones(result).zones if z.name is PaceZoneName.THRESHOLD)
rep_km = 1.6
laps = [
    FitLap("warmup", 1600, 600, 130),
    FitLap("active", rep_km * KM, rep_km * (zone.slow_s_per_km + zone.fast_s_per_km) / 2, 160),
    FitLap("rest", 400, 180, 140),
    FitLap("active", rep_km * KM, rep_km * (zone.fast_s_per_km - 10), 165),
    FitLap("rest", 400, 180, 140),
    FitLap("active", rep_km * KM, rep_km * (zone.slow_s_per_km + 10), 160),
    FitLap("cooldown", 1600, 600, 135),
]
SqlActivityFileStore(engine).add(ActivityFile(4, at, recorded_run(laps)))
engine.dispose()
