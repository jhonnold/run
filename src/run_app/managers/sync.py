import logging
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
from run_app.links import shows_unplanned
from run_app.managers.garmin import GarminKeyStore
from run_app.managers.links import SessionLookup
from run_app.models import (
    Activity,
    GarminFetch,
    GarminResponse,
    HeartRateZoneFetch,
    HeartRateZones,
    LatLon,
    ListedActivity,
    SyncAttempt,
    SyncHistory,
    SyncStatus,
)

FIRST_SYNC_DAYS = 84
"""The first sync reads about 12 weeks of history."""
OVERLAP_DAYS = 7
"""Later syncs read again from a week before the last success, for late uploads and renames."""
ROUTES_PER_POLL = 25
"""Each poll downloads at most this many activity files for route thumbnails."""

logger = logging.getLogger(__name__)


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


class HeartRateZoneSource(Protocol):
    def fetch(self, api_key: str) -> HeartRateZoneFetch:
        """Raise GarminKeyRejectedError or GarminUnavailableError when Garmin fails."""
        ...


class HeartRateZoneStore(Protocol):
    def upsert(self, zones: Sequence[HeartRateZones]) -> None: ...


class RouteThumbnails(Protocol):
    def get_many(self, garmin_ids: Sequence[int]) -> dict[int, tuple[LatLon, ...]]:
        """The thumbnails of those activities that have a route."""
        ...


class RouteRecorder(Protocol):
    def record_missing_routes(self, limit: int) -> None:
        """Store the route thumbnails of up to `limit` runs that have none yet."""
        ...


class Linker(Protocol):
    def link(self) -> None:
        """Link the activities to the sessions of the active plan and set the session states."""
        ...


class SyncManager:
    def __init__(  # noqa: PLR0913
        self,
        source: ActivitySource,
        keys: GarminKeyStore,
        activities: ActivityStore,
        log: SyncLog,
        *,
        routes: RouteRecorder,
        thumbnails: RouteThumbnails,
        hr_zone_source: HeartRateZoneSource,
        hr_zone_store: HeartRateZoneStore,
        now: Callable[[], datetime],
        interval: timedelta | None,
        linker: Linker,
        skip: Callable[[], None],
        sessions: SessionLookup,
    ) -> None:
        self._source = source
        self._keys = keys
        self._activities = activities
        self._log = log
        self._routes = routes
        self._thumbnails = thumbnails
        self._hr_zone_source = hr_zone_source
        self._hr_zone_store = hr_zone_store
        self._now = now
        self._interval = interval
        self._linker = linker
        self._skip = skip
        self._sessions = sessions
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
                self._sync_hr_zones(key.api_key)
            self._log.record(SyncAttempt(started_at, self._now(), error))
            if error is None:
                self._link()
        finally:
            self._lock.release()
        return self.status()

    def _link(self) -> None:
        """Link the new activities at once, after `skip` has skipped the sick days, as each tick
        of the link job does. A failure is logged and does not fail the sync."""
        try:
            self._skip()
        except Exception:  # The sync succeeded. The job skips again within a minute.
            logger.exception("Skipping the sick days after the sync failed")
        try:
            self._linker.link()
        except Exception:  # The sync succeeded. The job links again within a minute.
            logger.exception("Linking after the sync failed")

    def _sync_hr_zones(self, api_key: str) -> None:
        """Read the heart rate zones. A failure keeps the old zones and does not fail the sync."""
        try:
            fetched = self._hr_zone_source.fetch(api_key)
        except (GarminKeyRejectedError, GarminUnavailableError):
            return
        self._log.add_responses([fetched.response])
        self._hr_zone_store.upsert(fetched.zones)

    def poll(self) -> None:
        """Sync when a key is stored and the next sync is due, then fetch missing routes.

        Routes are fetched here and not in `sync`, so that Sync now stays quick. After a failed
        sync they wait for the next good one, so a rejected key does not call Garmin each poll.
        """
        if self._keys.load() is None:
            return
        due = self.status().next_sync_at
        if due is None or self._now() >= due:
            with suppress(SyncInProgressError):
                self.sync()
        if not self.status().failed:
            self._routes.record_missing_routes(ROUTES_PER_POLL)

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

    def activities(self, since: date | None = None) -> list[ListedActivity]:
        activities = self._activities.list(since)
        ids = [a.garmin_id for a in activities]
        thumbnails = self._thumbnails.get_many(ids)
        sessions = self._sessions.sessions_of(ids)
        first = self._sessions.first_plan_day()
        return [
            ListedActivity(
                a,
                thumbnails.get(a.garmin_id),
                session := sessions.get(a.garmin_id),
                shows_unplanned(a, session, first),
            )
            for a in activities
        ]
