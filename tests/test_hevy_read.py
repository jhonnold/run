import logging
import threading
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Engine

from run_app.adapters.db import SqlPlanStore
from run_app.adapters.hevy_db import SqlHevyStore
from run_app.errors import (
    HevyKeyRejectedError,
    HevyNotFoundError,
    HevyRateLimitedError,
    HevyRequestRejectedError,
    HevyUnavailableError,
    HevyUnknownEventError,
)
from run_app.hevy import DeletedWorkout, HevyWorkout, StoredHevyKey, WorkoutRead
from run_app.managers.hevy_workouts import (
    BACKFILL,
    EVENT_ORDER,
    MAX_READ_PAGES,
    OVERLAP,
    TOO_MANY_WORKOUTS,
    HevyWorkoutManager,
)
from tests.fakes import FakeClock, FakeHevyClient, FakeLinker, a_workout
from tests.plans import STARTS_ON
from tests.test_hevy_send import approved

KEY = StoredHevyKey("secret-hevy-key", "u1")
TODAY = date(2026, 12, 8)
NOW = FakeClock.START
W1 = a_workout("w1", datetime(2026, 12, 7, 23, tzinfo=UTC), 40)
W2 = a_workout("w2", datetime(2026, 12, 8, 23, tzinfo=UTC), 40)


def _local_midnight(day: date) -> datetime:
    return datetime.combine(day, time()).astimezone(UTC)


class _Saved(SqlHevyStore):
    """The store, noting the id of each event that a read saves."""

    def __init__(self, engine: Engine) -> None:
        super().__init__(engine)
        self.saved: list[str] = []

    def save_workouts(self, items: Sequence[HevyWorkout | DeletedWorkout], at: datetime) -> None:
        self.saved.extend(item.id for item in items)
        super().save_workouts(items, at)


class _Reader:
    """A read manager on the test database, with a fake Hevy, linker and lock."""

    def __init__(
        self, engine: Engine, hevy: FakeHevyClient | None = None, tz: tzinfo | None = None
    ) -> None:
        self.hevy = hevy or FakeHevyClient()
        self.store = _Saved(engine)
        self.lock = threading.Lock()
        self.linker = FakeLinker(lock=self.lock)
        self.clock = FakeClock()
        self.manager = HevyWorkoutManager(
            self.hevy,
            self.store,
            SqlPlanStore(engine),
            self.linker,
            lock=self.lock,
            today=lambda: TODAY,
            now=self.clock.now,
            tz=tz,
        )

    def since(self) -> list[object]:
        return [args[1] for name, args in self.hevy.calls if name == "workout_events"]


@pytest.fixture
def reader(migrated_engine: Engine) -> _Reader:
    reader = _Reader(migrated_engine)
    reader.store.save_key(KEY, NOW)
    return reader


def test_the_first_read_starts_at_the_plan_start_then_at_the_cursor_after_every_page(
    migrated_engine: Engine, reader: _Reader
) -> None:
    approved(migrated_engine)
    reader.hevy.known_events = [W2, W1]
    reader.hevy.events_per_page = 1
    reader.manager.read()
    reader.clock.advance(30)
    restarted = _Reader(migrated_engine, reader.hevy)  # a restart reads from the stored cursor
    restarted.manager.read()

    first = _local_midnight(STARTS_ON)
    assert reader.since() == [first, first, NOW - OVERLAP, NOW - OVERLAP]
    assert reader.store.read_state() == WorkoutRead(since=NOW - OVERLAP, read_at=NOW)
    assert [w.id for w in reader.store.workouts(STARTS_ON)] == ["w1", "w2"]
    assert (reader.linker.calls, restarted.linker.calls) == (1, 1)
    assert reader.linker.held == [False]  # it links only after the Hevy lock is released


def test_with_no_active_plan_the_first_read_goes_back_the_backfill(
    migrated_engine: Engine, reader: _Reader
) -> None:
    """From 00:00 in the server's time zone, or in the time zone given to the manager."""
    auckland = _Reader(migrated_engine, tz=ZoneInfo("Pacific/Auckland"))
    reader.manager.read()
    reader.store.save_read(WorkoutRead())
    auckland.manager.read()

    assert reader.since() == [_local_midnight(TODAY - BACKFILL)]
    assert auckland.since() == [datetime(2026, 11, 9, 11, tzinfo=UTC)]


def _history(count: int) -> list[HevyWorkout]:
    """`count` workouts edited an hour apart, newest first, as Hevy gives the events."""
    first = datetime(2026, 11, 11, tzinfo=UTC)  # after the backfill
    return [a_workout(f"w{n}", first + timedelta(hours=n), 40) for n in reversed(range(count))]


def test_a_read_over_the_page_cap_stores_the_oldest_pages_and_moves_the_cursor_past_them(
    reader: _Reader, caplog: pytest.LogCaptureFixture
) -> None:
    history = _history(MAX_READ_PAGES + 1)
    reader.hevy.known_events = [*history]
    reader.hevy.events_per_page = 1

    reader.manager.read()

    assert len(reader.since()) == MAX_READ_PAGES
    oldest = history[2:]
    assert reader.store.saved == [w.id for w in oldest]
    since = oldest[0].updated_at - timedelta(seconds=1)
    assert reader.store.read_state() == WorkoutRead(since, NOW, TOO_MANY_WORKOUTS)
    # Events that come oldest first, against the assumption, never move the cursor: the read
    # says so, stores no workout and logs one warning.
    reader.store.save_read(WorkoutRead())
    reader.hevy.known_events = [*reversed(history)]
    with caplog.at_level(logging.DEBUG):
        reader.manager.read()
    assert reader.store.read_state() == WorkoutRead(None, NOW, EVENT_ORDER)
    assert reader.store.saved == [w.id for w in oldest]
    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    assert KEY.api_key not in caplog.text
    assert "w0" not in caplog.text


def test_a_long_history_is_read_in_full_over_runs_and_an_error_keeps_the_progress(
    reader: _Reader,
) -> None:
    """700 events: each run stores the oldest it can, a failed run loses nothing, and the
    third run that works reads the rest. No workout is stored twice."""
    history = _history(700)
    reader.hevy.known_events = [*history]
    reader.hevy.events_per_page = 10
    reader.manager.read()
    progress = reader.store.read_state().since
    reader.hevy.fail["workout_events"] = HevyUnavailableError()
    reader.manager.read()
    assert reader.store.read_state().since == progress
    del reader.hevy.fail["workout_events"]
    reader.manager.read()
    reader.manager.read()

    assert set(reader.store.saved) == {w.id for w in history}
    assert len(reader.store.saved) == 700 + 2  # each stop's second is read again, at no cost
    assert len(reader.store.workouts(date(2026, 11, 10))) == 700
    assert reader.store.read_state() == WorkoutRead(NOW - OVERLAP, NOW)


@pytest.mark.parametrize(
    ("error", "reason", "paused"),
    [
        (HevyKeyRejectedError(401), "Hevy rejected the key (401). Replace it in Settings.", True),
        (HevyRateLimitedError(), "Hevy's rate limit was reached (429).", True),
        (HevyUnavailableError(), "Hevy is not reachable.", False),
        (HevyNotFoundError(), "Hevy refused the read of the workouts (404).", False),
        (HevyRequestRejectedError(403), "Hevy refused the read of the workouts (403).", False),
        (
            HevyUnknownEventError("workout_updated"),
            "Hevy sent an event this app does not know: workout_updated",
            False,
        ),
    ],
)
def test_a_failed_read_stores_its_reason_and_changes_nothing_else(
    reader: _Reader,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    reason: str,
    *,
    paused: bool,
) -> None:
    reader.hevy.known_events = [W1]
    reader.manager.read()
    reader.hevy.known_events = [DeletedWorkout("w1", NOW)]
    reader.hevy.fail["workout_events"] = error
    reader.clock.advance(30)
    with caplog.at_level(logging.DEBUG):
        reader.manager.read()
    reader.clock.advance(1)
    reader.manager.read()

    assert reader.store.read_state() == WorkoutRead(NOW - OVERLAP, NOW, reason)
    assert [w.id for w in reader.store.workouts(STARTS_ON)] == ["w1"]
    assert reader.linker.calls == 1
    assert len(reader.since()) == (2 if paused else 3)
    assert KEY.api_key not in caplog.text


def test_a_deleted_workout_is_no_longer_read_back(reader: _Reader) -> None:
    reader.hevy.known_events = [W1, W2]
    reader.manager.read()
    reader.hevy.known_events = [DeletedWorkout("w1", NOW)]
    reader.manager.read()

    assert [w.id for w in reader.store.workouts(STARTS_ON)] == ["w2"]


def test_with_no_key_hevy_is_never_called(migrated_engine: Engine) -> None:
    reader = _Reader(migrated_engine)

    reader.manager.read()

    assert (reader.hevy.calls, reader.linker.calls) == ([], 0)


class _Watched(FakeHevyClient):
    """Hevy that notes whether the Hevy lock is held at each call, and can store another key
    in the middle of a read."""

    def __init__(self) -> None:
        super().__init__()
        self.lock: threading.Lock | None = None
        self.held: list[bool] = []
        self.store: SqlHevyStore | None = None

    def workout_events(
        self, api_key: str, since: datetime, page: int
    ) -> tuple[list[HevyWorkout | DeletedWorkout], int]:
        self.held.append(self.lock is not None and self.lock.locked())
        if self.store is not None:
            self.store.save_key(StoredHevyKey("other-key", "u2"), NOW)
        return super().workout_events(api_key, since, page)


def test_the_read_holds_no_lock_while_it_calls_hevy(migrated_engine: Engine) -> None:
    hevy = _Watched()
    reader = _Reader(migrated_engine, hevy)
    hevy.lock = reader.lock
    reader.store.save_key(KEY, NOW)
    hevy.known_events = [W1, W2]
    hevy.events_per_page = 1

    reader.manager.read()

    assert hevy.held == [False, False]
    assert not reader.lock.locked()


def test_a_read_made_with_a_key_replaced_by_another_account_is_dropped(
    migrated_engine: Engine,
) -> None:
    hevy = _Watched()
    reader = _Reader(migrated_engine, hevy)
    reader.store.save_key(KEY, NOW)
    hevy.store = reader.store
    hevy.known_events = [W1]

    reader.manager.read()

    assert reader.store.workouts(STARTS_ON) == []
    assert reader.store.read_state() == WorkoutRead()
    assert reader.linker.calls == 0
