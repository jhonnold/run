"""Seed the suggest spec after `seed.py`: an approved event plan from this Monday whose goal event
is 10 weeks on, with an 8 km interval run tomorrow and no session before today, and 60 days of
synthetic health signals. HRV is 55 to 58 ms, then 40, 39 and 38 ms on the last 3 days, under
its normal range: the adjustment job's first tick suggests an easy run in place of the interval
run. Resting heart rate stays in its range. No value comes from a real recording.

`renew`, which the spec runs, stands for a new plan session: it puts a new 8 km interval run in
place of tomorrow's run, with a new id, and records a new good health read, so that the job
checks again.
"""

import sys
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from run_app import config
from run_app.adapters.db import (
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSettingsStore,
    create_db_engine,
)
from run_app.adapters.health_signals_db import SqlHealthSignalStore
from run_app.adapters.tables import PlanSessionRow
from run_app.health_signals import HealthSignal, HealthSyncAttempt, HealthValue
from run_app.models import (
    BuildState,
    DistanceUnit,
    Event,
    Phase,
    Proposal,
    Result,
    RunSession,
    RunType,
    SkeletonWeek,
    Units,
    Weekday,
    WeeklyTemplate,
    WeightUnit,
)
from run_app.plan import ZONE_OF

KM = 1000.0
WEEKS = 10
today = date.today()
tomorrow = today + timedelta(days=1)
monday = today - timedelta(days=today.weekday())
engine = create_db_engine(config.database_url())


def run(on: date, run_type: RunType, km: float, description: str = "") -> RunSession:
    return RunSession(on, run_type, km * KM, ZONE_OF[run_type], description)


def sessions() -> list[RunSession]:
    """After today: easy runs on Tuesday and Thursday, a long run on Saturday, and the interval
    run tomorrow, in place of the run of its day."""
    planned = [run(tomorrow, RunType.INTERVAL, 8, "6 x 800 m")]
    for week in range(WEEKS):
        start = monday + timedelta(weeks=week)
        for days, run_type, km in (
            (1, RunType.EASY, 6),
            (3, RunType.EASY, 6),
            (5, RunType.LONG, 12),
        ):
            on = start + timedelta(days=days)
            if on > today and on != tomorrow:
                planned.append(run(on, run_type, km))
    return sorted(planned, key=lambda s: s.on)


def weeks(planned: list[RunSession]) -> tuple[SkeletonWeek, ...]:
    skeleton: list[SkeletonWeek] = []
    for number in range(1, WEEKS + 1):
        start = monday + timedelta(weeks=number - 1)
        days = [s for s in planned if start <= s.on < start + timedelta(days=7)]
        volume = sum(s.distance_m for s in days) or 6 * KM
        long_run = max((s.distance_m for s in days), default=6 * KM)
        phase = Phase.TAPER if number > WEEKS - 2 else Phase.BASE
        skeleton.append(SkeletonWeek(number, start, phase, volume, long_run))
    return tuple(skeleton)


def read(at: datetime) -> None:
    """60 days of values that end today, and a good read at `at`."""
    values: list[HealthValue] = []
    for ago in range(60):
        day = today - timedelta(days=ago)
        hrv = (38.0, 39.0, 40.0)[ago] if ago < 3 else 55.0 + ago % 4  # noqa: PLR2004
        values += [
            HealthValue(day, HealthSignal.HRV, hrv),
            HealthValue(day, HealthSignal.RESTING_HR, 48.0 + ago % 3),
        ]
    store = SqlHealthSignalStore(engine)
    store.upsert(values, at)
    store.record(HealthSyncAttempt(at, at))


def seed() -> None:
    at = datetime.now(UTC)
    settings = SqlSettingsStore(engine)
    settings.save_units(Units(DistanceUnit.KILOMETERS, WeightUnit.KILOGRAMS))
    settings.save_weekly_template(
        WeeklyTemplate(
            run_days=frozenset(Weekday),
            long_run_day=Weekday.SATURDAY,
            lifting_days=frozenset(),
            max_session_min=90,
            max_long_run_min=150,
        )
    )
    # A result for the pace zones: a suggestion needs them.
    SqlResultStore(engine).save(Result(5000, 1200, today, "Park 5K", 1000), at)
    event = Event("Spring Half", 21_097.5, monday + timedelta(weeks=WEEKS - 1, days=6), 6300)
    builds, plans = SqlPlanBuildStore(engine), SqlPlanStore(engine)
    build = builds.start(event, at)
    planned = sessions()
    pending = plans.add_pending(
        build.id, Proposal(weeks(planned), tuple(planned)), monday, 30 * KM, at
    )
    builds.finish(build.id, BuildState.READY, at, plan_id=pending.id)
    plans.approve(pending.id, at)
    read(at)


def renew() -> None:
    with Session(engine) as session, session.begin():
        old = session.scalars(
            select(PlanSessionRow).where(
                PlanSessionRow.on_date == tomorrow, PlanSessionRow.kind == "run"
            )
        ).one()
        columns = {a.key: getattr(old, a.key) for a in inspect(PlanSessionRow).column_attrs}
        columns.update(
            id=None,
            run_type=RunType.INTERVAL.value,
            distance_m=8 * KM,
            pace_zone=ZONE_OF[RunType.INTERVAL].value,
            description="6 x 800 m",
        )
        # The new row first, so that it takes a new id.
        session.add(PlanSessionRow(**columns))
        session.flush()
        session.delete(old)
    read(datetime.now(UTC))


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["renew"]:
            renew()
        case _:
            seed()
    engine.dispose()
