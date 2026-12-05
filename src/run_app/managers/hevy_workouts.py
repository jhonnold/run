import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol

from run_app.errors import (
    HevyKeyRejectedError,
    HevyNotFoundError,
    HevyRateLimitedError,
    HevyRequestRejectedError,
    HevyUnavailableError,
    HevyUnknownEventError,
)
from run_app.hevy import DeletedWorkout, HevyWorkout, StoredHevyKey, WorkoutRead
from run_app.managers.hevy import RATE_LIMITED, RETRY, UNREACHABLE, ActivePlans

logger = logging.getLogger(__name__)

MAX_READ_PAGES = 30
"""The most pages of workout events that one read takes."""
TOO_MANY_WORKOUTS = "Hevy has more workouts than one read takes."
BACKFILL = timedelta(days=28)
"""How far back the first read goes with no active plan."""
OVERLAP = timedelta(minutes=5)
"""How far before the start of a read the next read starts, in case the clocks differ."""
_READ_ERRORS = (
    HevyKeyRejectedError,
    HevyNotFoundError,
    HevyRateLimitedError,
    HevyRequestRejectedError,
    HevyUnavailableError,
)

type WorkoutEvent = HevyWorkout | DeletedWorkout


class WorkoutEvents(Protocol):
    def workout_events(
        self, api_key: str, since: datetime, page: int
    ) -> tuple[list[WorkoutEvent], int]: ...


class WorkoutStore(Protocol):
    def load_key(self) -> StoredHevyKey | None: ...

    def read_state(self) -> WorkoutRead: ...

    def save_read(self, read: WorkoutRead) -> None: ...

    def save_workouts(self, items: Sequence[WorkoutEvent], at: datetime) -> None: ...


class Linker(Protocol):
    def link(self) -> None: ...


def _reason(error: Exception) -> str:
    match error:
        case HevyKeyRejectedError():
            return f"Hevy rejected the key ({error.status_code}). Replace it in Settings."
        case HevyRateLimitedError():
            return RATE_LIMITED
        case HevyUnknownEventError():
            return f"Hevy sent an event this app does not know: {error.event_type}"
        case HevyRequestRejectedError():
            return f"Hevy refused the read of the workouts ({error.status_code})."
        case _:
            return UNREACHABLE


class HevyWorkoutManager:
    """Read the completed Hevy workouts, then link them to the lifting sessions."""

    def __init__(  # noqa: PLR0913 - the clock and the shared lock are injected
        self,
        client: WorkoutEvents,
        store: WorkoutStore,
        plans: ActivePlans,
        linker: Linker,
        *,
        lock: threading.Lock,
        today: Callable[[], date],
        now: Callable[[], datetime],
    ) -> None:
        self._client = client
        self._store = store
        self._plans = plans
        self._linker = linker
        self._lock = lock
        """The Hevy lock, shared with the send. A read holds it only to save, never while it
        calls Hevy."""
        self._today = today
        self._now = now
        self._paused_until: datetime | None = None

    def status(self) -> WorkoutRead:
        return self._store.read_state()

    def read(self) -> None:
        """Read every workout event since the cursor, store them, and link.

        The cursor moves on only after a read of every page. A failed read stores its reason
        and changes nothing else: no workout is taken as gone. A rejected key or a rate limit
        also pauses the reads for RETRY. With no key, Hevy is not called. A restart reads at
        once from the stored cursor and forgets the pause.
        """
        key = self._store.load_key()
        now = self._now()
        if key is None or (self._paused_until is not None and now < self._paused_until):
            return
        state = self._store.read_state()
        try:
            events, complete = self._events(key.api_key, state.since or self._first_since())
        except _READ_ERRORS as error:
            if isinstance(error, HevyKeyRejectedError | HevyRateLimitedError):
                self._paused_until = now + RETRY
            logger.warning("Hevy workouts could not be read: %s", _reason(error))
            self._save(key, replace(state, error=_reason(error)))
            return
        if complete:
            read = WorkoutRead(since=now - OVERLAP, read_at=now)
        else:
            read = WorkoutRead(since=state.since, read_at=now, error=TOO_MANY_WORKOUTS)
        if self._save(key, read, events, now):
            self._linker.link()

    def _events(self, api_key: str, since: datetime) -> tuple[list[WorkoutEvent], bool]:
        """The events of every page, newest first, up to MAX_READ_PAGES pages, and whether that
        was every page. No lock is held."""
        found: list[WorkoutEvent] = []
        page, page_count = 1, 1
        while page <= min(page_count, MAX_READ_PAGES):
            events, page_count = self._client.workout_events(api_key, since, page)
            found.extend(events)
            page += 1
        return found, page_count <= MAX_READ_PAGES

    def _first_since(self) -> datetime:
        """00:00 local of the start of the active plan, else of BACKFILL days ago, in UTC."""
        plan = self._plans.active()
        start = self._today() - BACKFILL if plan is None else plan.starts_on
        return datetime.combine(start, time()).astimezone(UTC)

    def _save(
        self,
        key: StoredHevyKey,
        read: WorkoutRead,
        events: Sequence[WorkoutEvent] = (),
        at: datetime | None = None,
    ) -> bool:
        """Store the events of all pages in one call and the read, under the lock. A read made
        with the key of another Hevy user than the stored one is dropped."""
        with self._lock:
            stored = self._store.load_key()
            if stored is None or stored.user_id != key.user_id:
                return False
            if at is not None:
                self._store.save_workouts(events, at)
            self._store.save_read(read)
        return True
