"""Seed the Hevy workouts spec after `seed.py`, or with `garmin`, add its strength activity.

The plan started this Monday. Today holds two lifting sessions: Lift A (15 min), goblet squats
at 50 lb and Romanian deadlifts at 40 lb, then Lift B (20 min), push-ups. Lift A comes again in
seven days with its Romanian deadlifts at 30 lb. The Hevy key of the fake Hevy is stored, so
the app reads the fake's workouts at once; the fake gives a workout only for a routine that it
holds.

`garmin` adds what a Garmin sync would: a strength activity today from 18:05 to 18:45 local
time, at the time of the fake's Hevy workout of Lift A (18:00 to 18:40). By its length alone it
would link to Lift B, so only the time of the Hevy workout keeps it on Lift A. The spec adds it
after the Hevy workout is linked, as the strength activity would otherwise complete a lift
before its routine is sent.
"""

import sys
from datetime import UTC, date, datetime, time, timedelta

from run_app import config
from run_app.adapters.db import (
    SqlActivityStore,
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlSettingsStore,
    create_db_engine,
)
from run_app.adapters.hevy_db import SqlHevyStore
from run_app.hevy import StoredHevyKey
from run_app.models import (
    Activity,
    ActivityType,
    BuildState,
    DistanceUnit,
    Event,
    ExerciseKey,
    LiftExercise,
    LiftingSession,
    Phase,
    Proposal,
    SkeletonWeek,
    Units,
    WeightUnit,
)

KG_PER_LB = 0.45359237
WEEKS = 12
GARMIN_ID = 3001

today = date.today()
monday = today - timedelta(days=today.weekday())
at = datetime.now(UTC)
engine = create_db_engine(config.database_url())


def lift_a(on: date, rdl_lb: int) -> LiftingSession:
    return LiftingSession(
        on,
        (
            LiftExercise(ExerciseKey.GOBLET_SQUAT, 3, 10, 50 * KG_PER_LB),
            LiftExercise(ExerciseKey.ROMANIAN_DEADLIFT, 3, 8, rdl_lb * KG_PER_LB),
        ),
        "Lift A",
    )


def seed() -> None:
    SqlSettingsStore(engine).save_units(Units(DistanceUnit.MILES, WeightUnit.POUNDS))
    lifts = (
        lift_a(today, 40),
        LiftingSession(today, (LiftExercise(ExerciseKey.PUSH_UP, 8, 12, 0.0),), "Lift B"),
        lift_a(today + timedelta(days=7), 30),
    )
    weeks = tuple(
        SkeletonWeek(n, monday + timedelta(weeks=n - 1), Phase.BASE, 30_000, 16_000)
        for n in range(1, WEEKS + 1)
    )
    event = Event("Spring Half", 21_097.5, monday + timedelta(weeks=WEEKS, days=-1), 6300)
    builds = SqlPlanBuildStore(engine)
    build = builds.start(event, at)
    plans = SqlPlanStore(engine)
    pending = plans.add_pending(build.id, Proposal(weeks, (), lifts), monday, 29_000, at)
    # A finished build, so that the restart does not mark it failed.
    builds.finish(build.id, BuildState.READY, at, plan_id=pending.id)
    plans.approve(pending.id, at)
    SqlHevyStore(engine).save_key(StoredHevyKey("e2e-key", "e2e-user"), at)


def garmin() -> None:
    start = datetime.combine(today, time(18, 5))
    SqlActivityStore(engine).upsert(
        [
            Activity(
                garmin_id=GARMIN_ID,
                type=ActivityType.STRENGTH,
                name="Strength",
                started_at_local=start,
                started_at_utc=start.astimezone(UTC),
                duration_s=40 * 60.0,
                distance_m=None,
            )
        ]
    )


if sys.argv[1:] == ["garmin"]:
    garmin()
else:
    seed()
engine.dispose()
