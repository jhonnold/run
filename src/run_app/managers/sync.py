import threading
from collections.abc import Callable, Sequence
from contextlib import suppress
from datetime import date, datetime, timedelta
from typing import Protocol

from run_app.errors import (
    GarminKeyRejectedError,
    GarminNotConnectedError,
    GarminUnavailableError,
    SyncInProgressError,
)
from run_app.managers.garmin import GarminKeyStore
from run_app.models import (
    Activity,
    GarminFetch,
    GarminResponse,
    SyncAttempt,
    SyncHistory,
    SyncStatus,
)

FIRST_SYNC_DAYS = 84
"""The first sync reads about 12 weeks of history."""
OVERLAP_DAYS = 7
"""Later syncs read again from a week before the last success, for late uploads and renames."""


class ActivitySource(Protocol):
    def fetch(self, api_key: str, start: date, end: date) -> GarminFetch:
        """Raise GarminKeyRejectedError or GarminUnavailableError when Garmin fails."""
        ...


class ActivityStore(Protocol):
    def upsert(self, activities: Sequence[Activity]) -> None: ...

    def list(self, since: date | None = None) -> list[Activity]: ...


class SyncLog(Protocol):
    def add_responses(self, responses: Sequence[GarminResponse]) -> None: ...

    def record(self, attempt: SyncAttempt) -> None: ...

    def history(self) -> SyncHistory: ...


class SyncManager:
    def __init__(  # noqa: PLR0913
        self,
        source: ActivitySource,
        keys: GarminKeyStore,
        activities: ActivityStore,
        log: SyncLog,
        *,
        now: Callable[[], datetime],
        interval: timedelta | None,
    ) -> None:
        self._source = source
        self._keys = keys
        self._activities = activities
        self._log = log
        self._now = now
        self._interval = interval
        self._lock = threading.Lock()

    def sync(self) -> SyncStatus:
        """Read new activities from Garmin. A Garmin failure is recorded and keeps the old data."""
        if not self._lock.acquire(blocking=False):
            raise SyncInProgressError
        try:
            key = self._keys.load()
            if key is None:
                raise GarminNotConnectedError
            started_at = self._now()
            last_success = self._log.history().last_success
            if last_success is None:
                start = started_at.date() - timedelta(days=FIRST_SYNC_DAYS)
            else:
                start = last_success.started_at.date() - timedelta(days=OVERLAP_DAYS)
            # One day past today, so a time zone ahead of UTC still gets today's activities.
            end = started_at.date() + timedelta(days=1)
            error = None
            try:
                fetched = self._source.fetch(key.api_key, start, end)
            except GarminKeyRejectedError as rejected:
                error = f"Garmin rejected the key ({rejected.status_code})."
            except GarminUnavailableError:
                error = "Garmin is not reachable."
            else:
                self._log.add_responses(fetched.responses)
                self._activities.upsert(fetched.activities)
            self._log.record(SyncAttempt(started_at, self._now(), error))
        finally:
            self._lock.release()
        return self.status()

    def poll(self) -> None:
        """Sync when a key is stored and the next sync is due."""
        due = self.status().next_sync_at
        if due is not None and self._now() < due:
            return
        if self._keys.load() is None:
            return
        with suppress(SyncInProgressError):
            self.sync()

    def status(self) -> SyncStatus:
        history = self._log.history()
        attempt = history.last_attempt
        if attempt is None:
            return SyncStatus()
        success = history.last_success
        return SyncStatus(
            last_synced_at=success.finished_at if success is not None else None,
            last_attempt_at=attempt.finished_at,
            error=attempt.error,
            next_sync_at=attempt.finished_at + self._interval if self._interval else None,
        )

    def activities(self, since: date | None = None) -> list[Activity]:
        return self._activities.list(since)
