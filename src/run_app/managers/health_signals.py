import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol

from run_app.errors import (
    DatabaseUnavailableError,
    GarminKeyRejectedError,
    GarminNotConnectedError,
    GarminUnavailableError,
)
from run_app.health_signals import (
    HealthFetch,
    HealthSeries,
    HealthSignal,
    HealthSyncAttempt,
    HealthSyncHistory,
    HealthSyncState,
    HealthSyncStatus,
    HealthValue,
    points_needed,
    series,
)
from run_app.managers.garmin import GarminKeyStore
from run_app.models import GarminResponse

_LOG = logging.getLogger(__name__)
HEALTH_SYNC_HOURS = 6
"""A health read is due this long after the last attempt, good or failed, so a rejected key
does not call Garmin each poll."""
FIRST_SYNC_DAYS = 365
"""The first health read covers a year that ends today, for the 1 y range."""
OVERLAP_DAYS = 3
"""Later health reads start this many days before the last good read, for late sleep and
weight entries."""


class HealthSignalSource(Protocol):
    def fetch(self, api_key: str, start: date, end: date) -> HealthFetch:
        """Raise GarminKeyRejectedError or GarminUnavailableError when Garmin fails."""
        ...


class HealthSignalStore(Protocol):
    def upsert(self, values: Sequence[HealthValue], fetched_at: datetime) -> None: ...

    def values(self, start: date, end: date) -> list[HealthValue]: ...

    def record(self, attempt: HealthSyncAttempt) -> None: ...

    def history(self) -> HealthSyncHistory: ...


class ResponseLog(Protocol):
    def add_responses(self, responses: Sequence[GarminResponse]) -> None: ...


@dataclass(frozen=True)
class HealthSignalsView:
    """Every health signal over `days` days that end today, in the order of `HealthSignal`."""

    today: date
    days: int
    sync: HealthSyncStatus
    series: tuple[HealthSeries, ...]


class HealthSignalsManager:
    def __init__(  # noqa: PLR0913
        self,
        source: HealthSignalSource,
        keys: GarminKeyStore,
        store: HealthSignalStore,
        log: ResponseLog,
        *,
        today: Callable[[], date],
        now: Callable[[], datetime],
    ) -> None:
        self._source = source
        self._keys = keys
        self._store = store
        self._log = log
        self._today = today
        self._now = now

    def sync(self) -> HealthSyncStatus:
        """Read the health signals from Garmin. A failed Garmin read stores nothing but the attempt
        and its error, so the stored values stay. When storing fails, the new values may already
        be stored without their raw responses."""
        key = self._keys.load()
        if key is None:
            raise GarminNotConnectedError
        started_at = self._now()
        end = self._today()
        last_success = self._store.history().last_success
        if last_success is None:
            start = end - timedelta(days=FIRST_SYNC_DAYS - 1)
        else:
            # `today` is the host's local date, so take the local date of the last good read.
            start = last_success.started_at.astimezone().date() - timedelta(days=OVERLAP_DAYS)
        error = None
        try:
            fetched = self._source.fetch(key.api_key, start, end)
        except GarminKeyRejectedError as rejected:
            error = f"Garmin rejected the key ({rejected.status_code})."
        except GarminUnavailableError:
            error = "Garmin is not reachable or sent health data the app cannot read."
        else:
            try:
                self._store.upsert(fetched.values, started_at)
                self._log.add_responses(fetched.responses)
                self._warn_unread(fetched.unread, end)
            except DatabaseUnavailableError:
                # Record the attempt, so that the next poll does not repeat the read at once.
                error = "The app could not store the health data."
        self._store.record(HealthSyncAttempt(started_at, self._now(), error))
        return self.status()

    def _warn_unread(self, unread: Sequence[tuple[HealthSignal, str]], end: date) -> None:
        """Warn for each signal with entries but no value that had values: a renamed key."""
        if unread:
            stored = self._store.values(end - timedelta(days=FIRST_SYNC_DAYS - 1), end)
            for signal, endpoint in unread:
                if signal in {value.signal for value in stored}:
                    _LOG.warning("No %s value in the entries of %s", signal.value, endpoint)

    def poll(self) -> None:
        """Read when a key is stored and `HEALTH_SYNC_HOURS` have passed since the last attempt."""
        if self._keys.load() is None:
            return
        attempt = self._store.history().last_attempt
        due = attempt is None or self._now() >= attempt.finished_at + timedelta(
            hours=HEALTH_SYNC_HOURS,
        )
        if due:
            self.sync()

    def status(self) -> HealthSyncStatus:
        history = self._store.history()
        attempt = history.last_attempt
        if attempt is None:
            return HealthSyncStatus(HealthSyncState.NEVER)
        success = history.last_success
        last_synced_at = success.finished_at if success is not None else None
        if attempt.error is not None:
            return HealthSyncStatus(HealthSyncState.FAILED, last_synced_at, attempt.error)
        return HealthSyncStatus(HealthSyncState.OK, last_synced_at)

    def view(self, days: int) -> HealthSignalsView:
        """The series of every signal over `days` days that end today. Reads no Garmin data."""
        today = self._today()
        values = self._store.values(points_needed(today, days), today)
        signals = tuple(series(signal, values, today, days) for signal in HealthSignal)
        return HealthSignalsView(today, days, self.status(), signals)
