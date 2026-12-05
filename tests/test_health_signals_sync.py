import logging
import time
from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from run_app.adapters.db import SqlSyncLog
from run_app.adapters.health_signals_db import SqlHealthSignalStore
from run_app.adapters.tables import GarminResponseRow
from run_app.errors import GarminKeyRejectedError, GarminNotConnectedError, GarminUnavailableError
from run_app.health_signals import HealthSignal, HealthSyncState, HealthSyncStatus, HealthValue
from run_app.managers.health_signals import HEALTH_SYNC_HOURS, HealthSignalsManager, ResponseLog
from run_app.models import StoredGarminKey
from tests.fakes import (
    FakeActivitySource,
    FakeClock,
    FakeGarminKeyStore,
    FakeHealthSignalSource,
    UnavailableResponseLog,
)
from tests.test_sync import manager_with as activity_sync_with

KEY = StoredGarminKey(api_key="key", expires_on=date(2027, 10, 3))
DAY = FakeClock.START.date()
HRV = HealthValue(DAY, HealthSignal.HRV, 51.0)


def manager_with(
    engine: Engine,
    source: FakeHealthSignalSource,
    clock: FakeClock,
    key: StoredGarminKey | None = KEY,
    log: ResponseLog | None = None,
) -> HealthSignalsManager:
    return HealthSignalsManager(
        source,
        FakeGarminKeyStore(key),
        SqlHealthSignalStore(engine),
        log if log is not None else SqlSyncLog(engine),
        today=lambda: clock.now().astimezone().date(),
        now=clock.now,
    )


def responses(engine: Engine) -> int | None:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(GarminResponseRow))


@pytest.fixture
def auckland(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A host 13 hours ahead of UTC, where FakeClock.START is already the next day."""
    monkeypatch.setenv("TZ", "Pacific/Auckland")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.usefixtures("auckland")
def test_the_first_read_covers_a_year_and_later_ones_start_3_days_before_the_last(
    migrated_engine: Engine,
) -> None:
    source = FakeHealthSignalSource()
    clock = FakeClock()
    manager = manager_with(migrated_engine, source, clock)

    manager.sync()
    clock.advance(minutes=60 * 24 * 3)
    manager.sync()

    assert source.windows == [
        (date(2025, 12, 1), date(2026, 11, 30)),
        (date(2026, 11, 27), date(2026, 12, 3)),
    ]


def test_the_poll_reads_every_6_hours_also_after_a_failure(migrated_engine: Engine) -> None:
    source = FakeHealthSignalSource()
    clock = FakeClock()
    manager = manager_with(migrated_engine, source, clock)

    manager.poll()
    clock.advance(minutes=60 * HEALTH_SYNC_HOURS - 1)
    manager.poll()
    assert len(source.windows) == 1

    clock.advance(minutes=1)
    source.error = GarminUnavailableError()
    manager.poll()
    manager.poll()
    assert len(source.windows) == 2

    clock.advance(minutes=60 * HEALTH_SYNC_HOURS)
    manager.poll()
    assert len(source.windows) == 3


def test_with_no_key_nothing_is_read(migrated_engine: Engine) -> None:
    source = FakeHealthSignalSource()
    manager = manager_with(migrated_engine, source, FakeClock(), key=None)

    manager.poll()
    with pytest.raises(GarminNotConnectedError):
        manager.sync()

    assert source.windows == []
    assert manager.status() == HealthSyncStatus(HealthSyncState.NEVER)


def test_a_read_stores_the_values_the_responses_and_the_attempt_once(
    migrated_engine: Engine,
) -> None:
    clock = FakeClock()
    manager = manager_with(migrated_engine, FakeHealthSignalSource((HRV,)), clock)
    assert manager.status() == HealthSyncStatus(HealthSyncState.NEVER)

    manager.sync()
    status = manager.sync()

    assert status == HealthSyncStatus(HealthSyncState.OK, clock.START)
    assert SqlHealthSignalStore(migrated_engine).values(DAY, DAY) == [HRV]
    assert responses(migrated_engine) == 2


@pytest.mark.parametrize(
    ("error", "text"),
    [
        (
            GarminUnavailableError(),
            "Garmin is not reachable or sent health data the app cannot read.",
        ),
        (GarminKeyRejectedError(401), "Garmin rejected the key (401)."),
    ],
)
def test_a_failed_read_keeps_the_old_values_and_records_the_error(
    migrated_engine: Engine,
    error: Exception,
    text: str,
) -> None:
    source = FakeHealthSignalSource((HRV,))
    clock = FakeClock()
    manager = manager_with(migrated_engine, source, clock)
    manager.sync()

    source.error = error
    clock.advance(minutes=60)
    status = manager.sync()

    assert status == HealthSyncStatus(HealthSyncState.FAILED, clock.START, text)
    assert SqlHealthSignalStore(migrated_engine).values(DAY, DAY) == [HRV]
    assert responses(migrated_engine) == 1


def test_a_read_that_cannot_be_stored_is_a_failed_attempt(migrated_engine: Engine) -> None:
    source = FakeHealthSignalSource((HRV,))
    manager = manager_with(migrated_engine, source, FakeClock(), log=UnavailableResponseLog())

    status = manager.sync()
    manager.poll()

    assert status == HealthSyncStatus(
        HealthSyncState.FAILED, None, "The app could not store the health data."
    )
    assert len(source.windows) == 1


def test_the_health_reads_and_the_activity_sync_keep_their_own_status(
    migrated_engine: Engine,
) -> None:
    clock = FakeClock()
    activity_sync = activity_sync_with(migrated_engine, FakeActivitySource(), clock)
    health = manager_with(
        migrated_engine,
        FakeHealthSignalSource(error=GarminUnavailableError()),
        clock,
    )

    synced = activity_sync.sync()
    assert health.status() == HealthSyncStatus(HealthSyncState.NEVER)
    clock.advance(minutes=1)
    health.sync()

    assert activity_sync.status() == synced
    assert health.status().state is HealthSyncState.FAILED
    assert health.status().last_synced_at is None


def test_a_signal_with_entries_but_no_value_is_logged_when_it_had_values(
    migrated_engine: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = FakeHealthSignalSource((HRV,))
    clock = FakeClock()
    manager = manager_with(migrated_engine, source, clock)
    manager.sync()

    source.values = ()
    source.unread = ((HealthSignal.HRV, "/hrv"), (HealthSignal.SLEEP, "/sleep"))
    clock.advance(minutes=60)
    with caplog.at_level(logging.WARNING, logger="run_app.managers.health_signals"):
        manager.sync()

    assert [
        r.getMessage() for r in caplog.records if r.name == "run_app.managers.health_signals"
    ] == ["No hrv value in the entries of /hrv"]
