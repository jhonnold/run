"""Seed the hand spec after `seed.py`: a maintenance plan that starts this Monday, whose sessions
the runner moves by hand. Every background job is off in its server, so nothing else moves them.

The weekly template runs on Monday, Wednesday, Thursday and Saturday, with the long run on
Saturday: Tuesday and Friday are not run days. Week 1 holds a lift that the runner marked done
today and, unless today is Sunday, an easy run tomorrow. Week 2 (next week, always in the
future) holds intervals on Monday, a threshold run on Wednesday, an easy run on Thursday and a long
run on Saturday. Week 3 holds a tune-up race on Saturday, a fixed session.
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
    HandMark,
    LiftExercise,
    LiftingSession,
    Proposal,
    Result,
    RunSession,
    RunType,
    SessionState,
    Units,
    Weekday,
    WeeklyTemplate,
    WeightUnit,
)
from run_app.plan import ZONE_OF, maintenance_weeks

KM = 1000.0


def run(on: date, run_type: RunType, km: float, description: str = "") -> RunSession:
    return RunSession(on, run_type, km * KM, ZONE_OF[run_type], description)


def sessions(monday: date, today: date) -> list[RunSession]:
    """Tomorrow's easy run in week 1, then weeks 2 and 3."""
    week2, week3 = monday + timedelta(weeks=1), monday + timedelta(weeks=2)
    tomorrow = [] if today.weekday() == 6 else [today + timedelta(days=1)]  # noqa: PLR2004 - Sunday
    return [
        *(run(on, RunType.EASY, 5) for on in tomorrow),
        run(week2, RunType.INTERVAL, 6, "Intervals"),
        run(week2 + timedelta(days=2), RunType.THRESHOLD, 8),
        run(week2 + timedelta(days=3), RunType.EASY, 5),
        run(week2 + timedelta(days=5), RunType.LONG, 16),
        run(week3, RunType.EASY, 5),
        run(week3 + timedelta(days=2), RunType.THRESHOLD, 8),
        run(week3 + timedelta(days=5), RunType.RACE, 5, "Park 5K"),
    ]


def main() -> None:
    today, at = date.today(), datetime.now(UTC)
    monday = today - timedelta(days=today.weekday())
    engine = create_db_engine(config.database_url())
    settings = SqlSettingsStore(engine)
    settings.save_units(Units(DistanceUnit.MILES, WeightUnit.POUNDS))
    settings.save_weekly_template(
        WeeklyTemplate(
            run_days=frozenset(
                {Weekday.MONDAY, Weekday.WEDNESDAY, Weekday.THURSDAY, Weekday.SATURDAY}
            ),
            long_run_day=Weekday.SATURDAY,
            lifting_days=frozenset(),
            max_session_min=75,
            max_long_run_min=150,
        )
    )
    SqlResultStore(engine).save(Result(5000, 1200, today, "Park 5K", 1000), at)
    lift = LiftingSession(
        today,
        (LiftExercise(ExerciseKey.GOBLET_SQUAT, 3, 8, 16.0),),
        "Done lift",
        state=SessionState.COMPLETED,
        mark=HandMark(30, at),
    )

    builds = SqlPlanBuildStore(engine)
    build = builds.start_maintenance(29_000, None, at)
    plans = SqlPlanStore(engine)
    planned = sessions(monday, today)
    weeks = maintenance_weeks(monday, range(1, 5), planned, (lift,))
    proposal = Proposal(weeks, tuple(planned), (lift,))
    pending = plans.add_pending(build.id, proposal, monday, 29_000, at)
    builds.finish(build.id, BuildState.READY, at, plan_id=pending.id)
    plans.approve(pending.id, at)
    engine.dispose()


if __name__ == "__main__":
    main()
