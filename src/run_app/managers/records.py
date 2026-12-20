from collections.abc import Callable, Iterable, Sequence
from datetime import date, datetime, timedelta
from typing import Protocol

from run_app.managers.efforts import EFFORT_METERS, best_efforts
from run_app.models import (
    Activity,
    ActivityFile,
    ActivityType,
    BestEffort,
    DistanceTotal,
    EffortDistance,
    EffortRecord,
    EffortRecords,
    Recording,
    Records,
    Weekday,
)

TOP = 10
"""Each record list holds the best 10."""
EFFORTS_PER_POLL = 25
"""Each poll finds the best efforts of at most this many runs."""


class BestEffortStore(Protocol):
    def missing_runs(self, limit: int) -> list[int]: ...

    def scanned(self) -> int: ...

    def save(self, garmin_id: int, efforts: Sequence[BestEffort], scanned_at: datetime) -> None: ...

    def top(self, distance: EffortDistance, limit: int) -> list[EffortRecord]: ...

    def excluded(self, distance: EffortDistance) -> list[EffortRecord]: ...

    def set_excluded(self, garmin_id: int, distance: EffortDistance, *, excluded: bool) -> None:
        """Raise BestEffortNotFoundError when the run has no effort over the distance."""
        ...


class ActivityFiles(Protocol):
    def activity_file(self, garmin_id: int) -> ActivityFile | None:
        """The stored file or a new download. None when Garmin could not send it."""
        ...


class RecordingReader(Protocol):
    def read(self, content: bytes) -> Recording | None: ...


class ActivityList(Protocol):
    def list(self, since: date | None = None) -> list[Activity]: ...


class WeekStart(Protocol):
    def week_start(self) -> Weekday: ...


class RecordsManager:
    def __init__(  # noqa: PLR0913
        self,
        efforts: BestEffortStore,
        files: ActivityFiles,
        reader: RecordingReader,
        activities: ActivityList,
        *,
        settings: WeekStart,
        now: Callable[[], datetime],
    ) -> None:
        self._efforts = efforts
        self._files = files
        self._reader = reader
        self._activities = activities
        self._settings = settings
        self._now = now

    def poll(self) -> None:
        self.record_missing_efforts(EFFORTS_PER_POLL)

    def record_missing_efforts(self, limit: int) -> None:
        """Find the best efforts of up to `limit` runs that have not been scanned.

        Stop at the first run whose file Garmin cannot send, and try again at the next call.
        """
        for garmin_id in self._efforts.missing_runs(limit):
            file = self._files.activity_file(garmin_id)
            if file is None:
                return
            recording = self._reader.read(file.content) if file.content is not None else None
            efforts = best_efforts(recording.samples) if recording is not None else ()
            self._efforts.save(garmin_id, efforts, self._now())

    def exclude(self, garmin_id: int, distance: EffortDistance, *, excluded: bool) -> None:
        self._efforts.set_excluded(garmin_id, distance, excluded=excluded)

    def records(self) -> Records:
        runs = [a for a in self._activities.list() if a.type == ActivityType.RUN]
        first_day = list(Weekday).index(self._settings.week_start())
        return Records(
            efforts=tuple(
                EffortRecords(
                    distance,
                    tuple(self._efforts.top(distance, TOP)),
                    tuple(self._efforts.excluded(distance)),
                )
                for distance in EFFORT_METERS
            ),
            longest_by_distance=_top(runs, lambda a: a.distance_m or 0.0),
            longest_by_duration=_top(runs, lambda a: a.duration_s),
            weeks=_totals(runs, lambda d: d - timedelta(days=(d.weekday() - first_day) % 7)),
            months=_totals(runs, lambda d: d.replace(day=1)),
            years=_totals(runs, lambda d: d.replace(month=1, day=1)),
            scanned_runs=self._efforts.scanned(),
            runs=len(runs),
        )


def _top(runs: Iterable[Activity], key: Callable[[Activity], float]) -> tuple[Activity, ...]:
    return tuple(sorted(runs, key=key, reverse=True)[:TOP])


def _totals(runs: Iterable[Activity], period: Callable[[date], date]) -> tuple[DistanceTotal, ...]:
    """The 10 periods with the most run distance, by the local date where each run started."""
    distance: dict[date, float] = {}
    count: dict[date, int] = {}
    for run in runs:
        starts_on = period(run.started_at_local.date())
        distance[starts_on] = distance.get(starts_on, 0.0) + (run.distance_m or 0.0)
        count[starts_on] = count.get(starts_on, 0) + 1
    ranked = sorted(distance, key=lambda d: distance[d], reverse=True)[:TOP]
    return tuple(DistanceTotal(d, distance[d], count[d]) for d in ranked)
