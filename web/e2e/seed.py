"""Store a fake Garmin key and 6 weeks of runs before the end-to-end tests.

With the key, pages do not send the tests to setup. The poller is off in these tests, so the app
never sends the key to Garmin. Each full week holds runs of 5, 8 and 16 km, which is 18 miles.
Today also holds a 5K race, for the pace zones.
"""

from datetime import UTC, date, datetime, timedelta

from run_app import config
from run_app.adapters.db import (
    SqlActivityStore,
    SqlGarminKeyStore,
    create_db_engine,
    upgrade_to_head,
)
from run_app.adapters.health_signals_db import SqlHealthSignalStore
from run_app.health_signals import HealthSignal, HealthSyncAttempt, HealthValue
from run_app.models import Activity, ActivityType, StoredGarminKey

WEEKS = 6
RUNS_KM = ((1, 5), (3, 8), (5, 16))
"""Day of the week (Monday is 0) and distance."""


def _run(garmin_id: int, day: date, km: float) -> Activity:
    start = datetime(day.year, day.month, day.day, 6)  # noqa: DTZ001 - local time, no offset
    return Activity(
        garmin_id=garmin_id,
        type=ActivityType.RUN,
        name="Seeded run",
        started_at_local=start,
        started_at_utc=start.replace(tzinfo=UTC),
        duration_s=km * 330,
        distance_m=km * 1000,
    )


today = date.today()
monday = today - timedelta(days=today.weekday())
runs = [
    _run(len(RUNS_KM) * week + index, monday - timedelta(weeks=week) + timedelta(days=day), km)
    for week in range(1, WEEKS + 1)
    for index, (day, km) in enumerate(RUNS_KM)
]
runs.append(_run(0, today, 5))
race_start = datetime(today.year, today.month, today.day, 8)  # noqa: DTZ001 - local time, no offset
runs.append(
    Activity(
        garmin_id=1000,
        type=ActivityType.RUN,
        name="Park 5K",
        started_at_local=race_start,
        started_at_utc=race_start.replace(tzinfo=UTC),
        duration_s=1200,
        distance_m=5000,
    )
)

engine = create_db_engine(config.database_url())
upgrade_to_head(engine)
SqlGarminKeyStore(engine).save(StoredGarminKey(api_key="e2e-fake-key", expires_on=date(2099, 1, 1)))
SqlActivityStore(engine).upsert(runs)

# 120 days of health signals for every Playwright project: today's HRV is 57 ms and its weight
# 78.2 kg (172.4 lb) with BMI 24.1. HRV has no value 3 days ago, and weight comes every 3rd day.
HEALTH_DAYS = 120
health: list[HealthValue] = []
for ago in range(HEALTH_DAYS):
    day = today - timedelta(days=ago)
    health += [
        HealthValue(day, HealthSignal.SLEEP, 25920 + 600 * (ago % 3)),
        HealthValue(day, HealthSignal.RESTING_HR, 48 + ago % 3),
        HealthValue(day, HealthSignal.BODY_BATTERY, 70 + ago % 10),
        HealthValue(day, HealthSignal.STRESS, 25 + ago % 6),
        HealthValue(day, HealthSignal.STEPS, 6000 + 70 * (ago % 5)),
        HealthValue(day, HealthSignal.VO2_MAX, 52),
    ]
    if ago != 3:
        health.append(HealthValue(day, HealthSignal.HRV, 57 - ago % 4))
    if ago % 3 == 0:
        health.append(HealthValue(day, HealthSignal.WEIGHT, 78.2))
health.append(HealthValue(today, HealthSignal.BMI, 24.1))
read_at = datetime.now(UTC)
health_store = SqlHealthSignalStore(engine)
health_store.upsert(health, read_at)
health_store.record(HealthSyncAttempt(read_at, read_at))
engine.dispose()
