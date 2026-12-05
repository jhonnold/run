import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Protocol

from run_app.errors import (
    HevyKeyRejectedError,
    HevyNotFoundError,
    HevyRateLimitedError,
    HevyRequestRejectedError,
    HevyUnavailableError,
    HevyUnknownEventError,
    SessionNotFoundError,
)
from run_app.hevy import (
    DeletedWorkout,
    HevyTemplate,
    HevyWorkout,
    StoredHevyKey,
    WorkoutRead,
    event_at,
)
from run_app.managers.hevy import RATE_LIMITED, RETRY, UNREACHABLE, ActivePlans
from run_app.models import ExerciseKey
from run_app.plan import week_of
from run_app.workout_links import local_date
from run_app.workouts import LiftReview, compare

logger = logging.getLogger(__name__)

MAX_READ_PAGES = 30
"""The most pages of workout events that one read takes, apart from pages that come in while
it reads."""
TOO_MANY_WORKOUTS = "Hevy has more workouts than one read takes. The next read goes on."
EVENT_ORDER = "Hevy sent the events in an order this app does not expect. No workout was read."
_SAME_SECOND = timedelta(seconds=1)
"""Hevy takes `since` to the second, so a read that stops part way reads that second again."""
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

    def workouts(self, since: date) -> list[HevyWorkout]:
        """The workouts not deleted that started from `since` on, UTC, by start."""
        ...

    def templates(self) -> dict[ExerciseKey, HevyTemplate]: ...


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
        case HevyNotFoundError():
            return "Hevy refused the read of the workouts (404)."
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
        tz: tzinfo | None = None,
    ) -> None:
        """`tz` gives the local date of a workout; None is the server's time zone."""
        self._tz = tz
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

    def review(self, session_id: int) -> LiftReview:
        """The lifting session of the active plan with its Hevy workout and the planned against
        done of each exercise. Hevy is not called. Raise SessionNotFoundError when the active plan
        has no lift with the id."""
        plan = self._plans.active()
        lift = None if plan is None else next((s for s in plan.lifts if s.id == session_id), None)
        if plan is None or lift is None:
            raise SessionNotFoundError
        workouts = self._store.workouts(plan.starts_on - timedelta(days=1))
        workout = next((w for w in workouts if w.id == lift.hevy_workout_id), None)
        keys = {template.id: key for key, template in self._store.templates().items()}
        linked = {s.hevy_workout_id for s in plan.lifts}
        week = week_of(plan.starts_on, lift.on)
        unlinked = tuple(
            w
            for w in workouts
            if w.id not in linked and week_of(plan.starts_on, local_date(w, self._tz)) == week
        )
        results = () if workout is None else compare(lift, workout, keys)
        return LiftReview(lift, workout, results, unlinked)

    def read(self) -> None:
        """Read every workout event since the cursor, store them, and link.

        The cursor moves to the start of this read after a read of every page. With more pages
        than one read takes, it stores the oldest pages and moves the cursor to the newest of
        them, so the next read goes on from there; when those pages are not newest first, it
        stores only the reason. A failed read stores its reason and changes
        nothing else: no workout is taken as gone. A rejected key or a rate limit
        also pauses the reads for RETRY. With no key, Hevy is not called. A restart reads at
        once from the stored cursor and forgets the pause.
        """
        key = self._store.load_key()
        now = self._now()
        if key is None or (self._paused_until is not None and now < self._paused_until):
            return
        state = self._store.read_state()
        since = state.since or self._first_since()
        try:
            events, complete = self._events(key.api_key, since)
        except _READ_ERRORS as error:
            if isinstance(error, HevyKeyRejectedError | HevyRateLimitedError):
                self._paused_until = now + RETRY
            logger.warning("Hevy workouts could not be read: %s", _reason(error))
            self._save(key, replace(state, error=_reason(error)))
            return
        if complete:
            read = WorkoutRead(since=now - OVERLAP, read_at=now)
        elif not _newest_first(events):  # the cursor would not move: no run would get further
            logger.warning("Hevy sent the workout events in an unexpected order.")
            self._save(key, replace(state, read_at=now, error=EVENT_ORDER))
            return
        else:
            read = WorkoutRead(_progress(events, state.since), now, TOO_MANY_WORKOUTS)
        if self._save(key, read, events, now):
            self._linker.link()

    def _events(self, api_key: str, since: datetime) -> tuple[list[WorkoutEvent], bool]:
        """The events of every page, newest first, and True. With more than MAX_READ_PAGES
        pages, the events of the last MAX_READ_PAGES - 1 pages, the oldest, and False. Either
        way it reads up to the last page, also when pages come in meanwhile. No lock is held."""
        found, page_count = self._client.workout_events(api_key, since, 1)
        complete = page_count <= MAX_READ_PAGES
        if not complete:
            found = []
        page = 2 if complete else page_count - MAX_READ_PAGES + 2
        while page <= page_count:
            events, page_count = self._client.workout_events(api_key, since, page)
            found.extend(events)
            page += 1
        return found, complete

    def _first_since(self) -> datetime:
        """00:00 local (`tz`, else the server's zone) of the start of the active plan, else of
        BACKFILL days ago, in UTC."""
        plan = self._plans.active()
        start = self._today() - BACKFILL if plan is None else plan.starts_on
        return datetime.combine(start, time(), tzinfo=self._tz).astimezone(UTC)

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


def _newest_first(events: Sequence[WorkoutEvent]) -> bool:
    """Hevy gives the events newest first (ASSUMED)."""
    times = [at for e in events if (at := event_at(e)) is not None]
    return times == sorted(times, reverse=True)


def _progress(events: Sequence[WorkoutEvent], since: datetime | None) -> datetime | None:
    """Where the read after a part read starts: the second of the newest event read. With no
    time read, the cursor stays."""
    at = next((at for e in events if (at := event_at(e)) is not None), None)
    return since if at is None else at - _SAME_SECOND
