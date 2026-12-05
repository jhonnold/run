"""Seed the disruption spec after `seed.py`: a maintenance plan that started last Monday, and a
Park 5K result for the pace zones.

Weeks 3 and 4 (next week and the week after) hold an easy run on Monday and Friday, a lifting
session on Tuesday and Thursday, a threshold run "Hill reps" on Wednesday and a long run on
Saturday, and nothing else is planned. The 8 km threshold run is 23% of its week: the plan breaks
the light quality session guardrail before any disruption, and the switch to off and the delete
must still pass, as a disruption is charged only with the failures it adds. Week 3's Monday to
Friday is the disruption range of the spec: it starts 1 to 7 days ahead on every weekday, so it
has not started when the spec deletes it. The fake proposer shortens week 4's Saturday long run,
the first long run after the range, so its proposal never expires during the spec.
"""

from datetime import UTC, date, datetime, timedelta

from run_app import config
from run_app.adapters.db import (
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSettingsStore,
    create_db_engine,
)
from run_app.models import (
    BuildState,
    DistanceUnit,
    ExerciseKey,
    LiftExercise,
    LiftingSession,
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
EXERCISES = (
    LiftExercise(ExerciseKey.GOBLET_SQUAT, 3, 8, 16.0),
    LiftExercise(ExerciseKey.DEAD_BUG, 3, 10, 0.0),
)


def run(on: date, run_type: RunType, km: float, description: str = "") -> RunSession:
    return RunSession(on, run_type, km * KM, ZONE_OF[run_type], description)


def main() -> None:
    today, at = date.today(), datetime.now(UTC)
    engine = create_db_engine(config.database_url())
    settings = SqlSettingsStore(engine)
    settings.save_units(Units(DistanceUnit.KILOMETERS, WeightUnit.KILOGRAMS))
    settings.save_weekly_template(
        WeeklyTemplate(
            run_days=frozenset(
                {Weekday.MONDAY, Weekday.WEDNESDAY, Weekday.FRIDAY, Weekday.SATURDAY}
            ),
            long_run_day=Weekday.SATURDAY,
            lifting_days=frozenset({Weekday.TUESDAY, Weekday.THURSDAY}),
            max_session_min=75,
            max_long_run_min=150,
        )
    )
    SqlResultStore(engine).save(Result(5000, 1200, today, "Park 5K", 1000), at)

    monday = today - timedelta(days=today.weekday(), weeks=1)
    runs: list[RunSession] = []
    lifts: list[LiftingSession] = []
    for week in (2, 3):
        start = monday + timedelta(weeks=week)
        runs += [
            run(start, RunType.EASY, 5),
            run(start + timedelta(days=2), RunType.THRESHOLD, 8, "Hill reps"),
            run(start + timedelta(days=4), RunType.EASY, 6),
            run(start + timedelta(days=5), RunType.LONG, 16),
        ]
        lifts += [LiftingSession(start + timedelta(days=d), EXERCISES) for d in (1, 3)]

    builds = SqlPlanBuildStore(engine)
    build = builds.start_maintenance(33_000, None, at)
    plans = SqlPlanStore(engine)
    weeks = maintenance_weeks(monday, range(1, 5), runs, lifts)
    proposal = Proposal(weeks, tuple(runs), tuple(lifts))
    pending = plans.add_pending(build.id, proposal, monday, 33_000, at)
    builds.finish(build.id, BuildState.READY, at, plan_id=pending.id)
    plans.approve(pending.id, at)
    engine.dispose()


if __name__ == "__main__":
    main()
