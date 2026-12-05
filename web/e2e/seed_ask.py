"""Seed the ask spec after `seed.py`: a maintenance plan that started last Monday, as in
`seed_major.py` but with no session before today, so no trigger fires and the result does not
depend on the weekday.

Weeks 3 and 4 (next week and the week after) hold an easy run on Monday, a threshold run on
Wednesday and a long run on Saturday. Run days are Monday, Wednesday, Friday and Saturday. The
slow fake proposer answers a request to swap days by moving week 3's Monday easy run to its
Friday, the first free run day: a minor adjustment that applies at once.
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


def run(on: date, run_type: RunType, km: float, description: str = "") -> RunSession:
    return RunSession(on, run_type, km * KM, ZONE_OF[run_type], description)


def sessions(monday: date) -> list[RunSession]:
    """Weeks 3 and 4 of a plan that started on `monday`."""
    planned: list[RunSession] = []
    for week in (2, 3):
        start = monday + timedelta(weeks=week)
        planned += [
            run(start, RunType.EASY, 5),
            run(start + timedelta(days=2), RunType.THRESHOLD, 8, "Hill reps"),
            run(start + timedelta(days=5), RunType.LONG, 16),
        ]
    return planned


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
    # A result for the pace zones: a request needs them.
    SqlResultStore(engine).save(Result(5000, 1200, today, "Park 5K", 1000), at)

    builds = SqlPlanBuildStore(engine)
    build = builds.start_maintenance(29_000, None, at)
    plans = SqlPlanStore(engine)
    monday = today - timedelta(days=today.weekday(), weeks=1)
    planned = sessions(monday)
    weeks = maintenance_weeks(monday, range(1, 5), planned, ())
    pending = plans.add_pending(build.id, Proposal(weeks, tuple(planned)), monday, 29_000, at)
    builds.finish(build.id, BuildState.READY, at, plan_id=pending.id)
    plans.approve(pending.id, at)
    engine.dispose()


if __name__ == "__main__":
    main()
