"""Seed the health spec after `seed.py`: 120 days of health signals and one good read.

Today's HRV is 57 ms (7-day average 56) and its weight 78.2 kg (172.4 lb) with BMI 24.1. HRV has
no value 3 days ago, and weight comes every 3rd day.
"""

from datetime import UTC, date, datetime, timedelta

from run_app import config
from run_app.adapters.db import create_db_engine
from run_app.adapters.health_signals_db import SqlHealthSignalStore
from run_app.health_signals import HealthSignal, HealthSyncAttempt, HealthValue

HEALTH_DAYS = 120

today = date.today()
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

engine = create_db_engine(config.database_url())
read_at = datetime.now(UTC)
store = SqlHealthSignalStore(engine)
store.upsert(health, read_at)
store.record(HealthSyncAttempt(read_at, read_at))
engine.dispose()
