"""Seed the niggle spec after `seed.py`: a maintenance plan that started on the Monday of last
week, a Park 5K result for the pace zones, and an off day that has not started.

Run days are Monday, Wednesday, Friday and Saturday, with the long run on Saturday, and lifting
days Tuesday and Thursday. Weeks 3 and 4, next week and the week after, each hold an easy 5 km
run "Easy with 6 strides" on Monday, a lift on Tuesday and Thursday (goblet squat, single-leg
calf raise, box jump, dead bug and push-up), an 8 km threshold run "Hill reps" on Wednesday and a
16 km long run on Saturday: over 75 min at the slow end of the easy zone. Weeks 1 and 2 hold no
session. An off day on Wednesday of week 4 has skipped its threshold run, by rule.
"""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

from run_app import config
from run_app.adapters.db import (
    SqlDisruptionStore,
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSettingsStore,
    create_db_engine,
)
from run_app.disruptions import rule_changes, rule_reason
from run_app.models import (
    BuildState,
    Disruption,
    DisruptionMode,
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
from run_app.pace_zones import pace_zones
from run_app.plan import ZONE_OF, maintenance_weeks

KM = 1000.0
LEVEL_M = 29 * KM
WEEK = [
    (0, RunType.EASY, 5, "Easy with 6 strides"),
    (2, RunType.THRESHOLD, 8, "Hill reps"),
    (5, RunType.LONG, 16, ""),
]
LIFT = (
    (ExerciseKey.GOBLET_SQUAT, 3, 8, 16),
    (ExerciseKey.SINGLE_LEG_CALF_RAISE, 3, 12, 0),
    (ExerciseKey.BOX_JUMP, 3, 6, 0),
    (ExerciseKey.DEAD_BUG, 2, 10, 0),
    (ExerciseKey.PUSH_UP, 2, 10, 0),
)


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
    result = Result(5000, 1200, today, "Park 5K")
    SqlResultStore(engine).save(result, at)

    monday = today - timedelta(days=today.weekday(), weeks=1)
    weeks_3_4 = [monday + timedelta(weeks=w) for w in (2, 3)]
    runs = tuple(
        RunSession(start + timedelta(days=d), t, km * KM, ZONE_OF[t], text)
        for start in weeks_3_4
        for d, t, km, text in WEEK
    )
    exercises = tuple(LiftExercise(*e) for e in LIFT)
    lifts = tuple(
        LiftingSession(start + timedelta(days=d), exercises, "Legs + core")
        for start in weeks_3_4
        for d in (1, 3)
    )
    builds = SqlPlanBuildStore(engine)
    build = builds.start_maintenance(LEVEL_M, None, at)
    plans = SqlPlanStore(engine)
    weeks = tuple(
        w if w.volume_m > 0 else replace(w, volume_m=LEVEL_M)
        for w in maintenance_weeks(monday, range(1, 5), runs, lifts)
    )
    pending = plans.add_pending(build.id, Proposal(weeks, runs, lifts), monday, LEVEL_M, at)
    builds.finish(build.id, BuildState.READY, at, plan_id=pending.id)
    active = plans.approve(pending.id, at)

    wednesday = weeks_3_4[1] + timedelta(days=2)
    off = Disruption(wednesday, wednesday, DisruptionMode.OFF, reason="Work trip")
    zones, unit = pace_zones(result), DistanceUnit.KILOMETERS
    writes = rule_changes(active, off, zones, unit, today)
    SqlDisruptionStore(engine).save(
        off, active.id, writes, rule_reason(off, writes, 0), propose=False, at=at
    )
    engine.dispose()


if __name__ == "__main__":
    main()
