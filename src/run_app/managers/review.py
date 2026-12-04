import threading
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Protocol

from run_app.errors import ActivityNotFoundError, GarminKeyRejectedError, GarminUnavailableError
from run_app.managers.charts import chart_points, time_in_hr_zones
from run_app.managers.garmin import GarminKeyStore
from run_app.managers.route import route, thumbnail
from run_app.managers.splits import distance_splits
from run_app.models import (
    Activity,
    ActivityFile,
    ActivityRoute,
    ActivityType,
    FileState,
    HeartRateZones,
    HrZoneTime,
    Lap,
    LapIntensity,
    Recording,
    ReviewLap,
    RunReview,
    Sample,
)
from run_app.units import METERS_PER_KM, METERS_PER_MILE

WORKOUT_LAP_NAMES = {
    LapIntensity.WARMUP: "Warm-up",
    LapIntensity.COOLDOWN: "Cool-down",
    LapIntensity.REST: "Recovery",
    LapIntensity.RECOVERY: "Recovery",
}
RUN_SPORTS = ("RUNNING", "DEFAULT")
"""The Garmin sports whose heart rate zones apply to a run, in order of preference."""


class ActivityLookup(Protocol):
    def get(self, garmin_id: int) -> Activity | None: ...


class ActivityFileStore(Protocol):
    def get(self, garmin_id: int) -> ActivityFile | None: ...

    def add(self, file: ActivityFile) -> None: ...


class ActivityFileSource(Protocol):
    def download(self, api_key: str, garmin_id: int) -> bytes | None:
        """Return None when Garmin has no file.

        Raise GarminKeyRejectedError or GarminUnavailableError when Garmin fails.
        """
        ...


class ActivityRouteStore(Protocol):
    def get(self, garmin_id: int) -> ActivityRoute | None: ...

    def upsert(self, route: ActivityRoute) -> None: ...

    def missing_runs(self, limit: int) -> list[int]:
        """The Garmin ids of up to `limit` runs with no stored route, newest first."""
        ...


class HeartRateZoneLookup(Protocol):
    def get(self, sport: str) -> HeartRateZones | None: ...


class RecordingReader(Protocol):
    def read(self, content: bytes) -> Recording | None:
        """Return None when the file holds nothing that can be read."""
        ...


class ReviewManager:
    def __init__(  # noqa: PLR0913
        self,
        activities: ActivityLookup,
        files: ActivityFileStore,
        source: ActivityFileSource,
        reader: RecordingReader,
        keys: GarminKeyStore,
        *,
        routes: ActivityRouteStore,
        hr_zones: HeartRateZoneLookup,
        now: Callable[[], datetime],
    ) -> None:
        self._activities = activities
        self._files = files
        self._source = source
        self._reader = reader
        self._routes = routes
        self._hr_zones = hr_zones
        self._keys = keys
        self._now = now
        self._lock = threading.Lock()

    def review(self, garmin_id: int) -> RunReview:
        """The activity with its laps and mile and kilometer splits, when its file can be read."""
        activity = self._activities.get(garmin_id)
        if activity is None:
            raise ActivityNotFoundError
        if activity.type != ActivityType.RUN:
            return RunReview(activity, FileState.NONE)
        file = self.activity_file(garmin_id)
        if file is None:
            return RunReview(activity, FileState.UNAVAILABLE)
        recording = self._reader.read(file.content) if file.content is not None else None
        if self._routes.get(garmin_id) is None:
            # Runs opened before routes were stored get their thumbnail now.
            self._store_route(garmin_id, recording)
        if recording is None:
            return RunReview(activity, FileState.NONE)
        distance_m = activity.distance_m or 0.0
        return RunReview(
            activity,
            FileState.READ,
            laps=_named_laps(recording.laps),
            splits=distance_splits(
                recording.samples, distance_m, activity.duration_s, METERS_PER_MILE
            ),
            km_splits=distance_splits(
                recording.samples, distance_m, activity.duration_s, METERS_PER_KM
            ),
            totals=recording.totals,
            route=route(recording.samples),
            chart=chart_points(recording.samples),
            hr_zones=self._time_in_hr_zones(recording.samples, activity.duration_s),
        )

    def _time_in_hr_zones(
        self, samples: Sequence[Sample], duration_s: float
    ) -> tuple[HrZoneTime, ...] | None:
        for sport in RUN_SPORTS:
            zones = self._hr_zones.get(sport)
            if zones is not None:
                return time_in_hr_zones(samples, zones.floors_bpm, duration_s)
        return None

    def activity_file(self, garmin_id: int) -> ActivityFile | None:
        """The stored file, or a new download that is then stored.

        Return None when Garmin could not send it, so that a later call tries again.
        """
        with self._lock:
            stored = self._files.get(garmin_id)
            if stored is not None:
                return stored
            key = self._keys.load()
            if key is None:
                return None
            try:
                content = self._source.download(key.api_key, garmin_id)
            except (GarminKeyRejectedError, GarminUnavailableError):
                return None
            file = ActivityFile(garmin_id=garmin_id, fetched_at=self._now(), content=content)
            self._files.add(file)
            return file

    def record_missing_routes(self, limit: int) -> None:
        """Download the files of runs with no stored route and store their thumbnails.

        Stop at the first run whose file Garmin cannot send, and try again at the next call.
        """
        for garmin_id in self._routes.missing_runs(limit):
            file = self.activity_file(garmin_id)
            if file is None:
                return
            content = file.content
            recording = self._reader.read(content) if content is not None else None
            self._store_route(garmin_id, recording)

    def _store_route(self, garmin_id: int, recording: Recording | None) -> None:
        points = thumbnail(recording.samples) if recording is not None else None
        self._routes.upsert(ActivityRoute(garmin_id, self._now(), points))


def _named_laps(laps: Sequence[Lap]) -> tuple[ReviewLap, ...]:
    """Name the laps of a workout by their step, and other laps by their number."""
    workout = any(lap.intensity in WORKOUT_LAP_NAMES for lap in laps)
    named: list[ReviewLap] = []
    reps = 0
    for number, lap in enumerate(laps, start=1):
        step = WORKOUT_LAP_NAMES.get(lap.intensity) if lap.intensity is not None else None
        if not workout:
            name = f"Lap {number}"
        elif step is not None:
            name = step
        else:
            reps += 1
            name = f"Rep {reps}"
        named.append(ReviewLap(name, lap.distance_m, lap.timer_s, lap.average_hr))
    return tuple(named)
