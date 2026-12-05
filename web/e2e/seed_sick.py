"""Seed the sick spec after `seed.py`: a maintenance plan that started on the Monday 2 weeks ago,
and a Park 5K result for the pace zones.

Every weekday is a run day. The plan holds one run a day from 2 days ago, the start of the sick
entry that the spec logs, to 8 days ahead within its 4 weeks, by offset from today: a threshold
run 2 days ago and 2 days ahead, a long run 5 days ahead, and an easy run on every other day.
Nothing is planned before 2 days ago, and the activities of `seed.py` from then on go, so that
no run links to a sick day. The startup link turns the runs of 2 days ago and yesterday missed,
before the spec logs sick. A week with no run holds 40 km in its skeleton, so that the week
before the sick entry has a volume for the ramp.
"""

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import text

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
LEVEL_M = 40 * KM
KINDS = {-2: (RunType.THRESHOLD, 6), 2: (RunType.THRESHOLD, 6), 5: (RunType.LONG, 12)}


def main() -> None:
    today, at = date.today(), datetime.now(UTC)
    engine = create_db_engine(config.database_url())
    settings = SqlSettingsStore(engine)
    settings.save_units(Units(DistanceUnit.KILOMETERS, WeightUnit.KILOGRAMS))
    settings.save_weekly_template(
        WeeklyTemplate(
            run_days=frozenset(Weekday),
            long_run_day=list(Weekday)[(today + timedelta(days=5)).weekday()],
            lifting_days=frozenset(),
            max_session_min=75,
            max_long_run_min=150,
        )
    )
    SqlResultStore(engine).save(Result(5000, 1200, today, "Park 5K"), at)
    first = datetime.combine(today - timedelta(days=2), time())
    with engine.begin() as connection:
        connection.execute(
            text("DELETE FROM activity WHERE started_at_local >= :first"), {"first": first}
        )

    monday = today - timedelta(days=today.weekday(), weeks=2)
    last = monday + timedelta(weeks=4, days=-1)
    runs: list[RunSession] = []
    for offset in range(-2, 9):
        on = today + timedelta(days=offset)
        if on > last:
            break
        run_type, km = KINDS.get(offset, (RunType.EASY, 5))
        description = "Hill reps" if run_type is RunType.THRESHOLD else ""
        runs.append(RunSession(on, run_type, km * KM, ZONE_OF[run_type], description))

    builds = SqlPlanBuildStore(engine)
    build = builds.start_maintenance(LEVEL_M, None, at)
    plans = SqlPlanStore(engine)
    weeks = tuple(
        w if w.volume_m > 0 else replace(w, volume_m=LEVEL_M)
        for w in maintenance_weeks(monday, range(1, 5), runs, ())
    )
    proposal = Proposal(weeks, tuple(runs), ())
    pending = plans.add_pending(build.id, proposal, monday, LEVEL_M, at)
    builds.finish(build.id, BuildState.READY, at, plan_id=pending.id)
    plans.approve(pending.id, at)
    engine.dispose()


if __name__ == "__main__":
    main()
