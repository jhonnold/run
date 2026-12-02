"""Store a fake Garmin key and 6 weeks of runs before the end-to-end tests.

With the key, pages do not send the tests to setup. The poller is off in these tests, so the app
never sends the key to Garmin. Each full week holds runs of 5, 8 and 16 km, which is 18 miles.
"""

from datetime import UTC, date, datetime, timedelta

from run_app import config
from run_app.adapters.db import (
    SqlActivityStore,
    SqlGarminKeyStore,
    create_db_engine,
    upgrade_to_head,
)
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

engine = create_db_engine(config.database_url())
upgrade_to_head(engine)
SqlGarminKeyStore(engine).save(StoredGarminKey(api_key="e2e-fake-key", expires_on=date(2099, 1, 1)))
SqlActivityStore(engine).upsert(runs)
engine.dispose()
