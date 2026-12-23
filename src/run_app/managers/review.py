import threading
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Protocol

from run_app.errors import (
    ActivityNotFoundError,
    GarminKeyRejectedError,
    GarminUnavailableError,
    LapMatchingError,
)
from run_app.guardrails import HARD_RUNS
from run_app.links import rep_score, shows_unplanned
from run_app.managers.charts import chart_points, time_in_hr_zones
from run_app.managers.garmin import GarminKeyStore
from run_app.managers.links import SessionLookup
from run_app.managers.records import TOP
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
    LapSteps,
    LegKind,
    LiftingSession,
    PaceZone,
    PaceZones,
    Recording,
    Rep,
    ReviewLap,
    ReviewStep,
    RunEffort,
    RunReview,
    RunSession,
    Sample,
    SavedLapMatching,
    StepLeg,
    StepMatch,
)
from run_app.steps import match_laps, matching_fits, step_legs, steps_key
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


class PaceZoneSource(Protocol):
    def current(self) -> PaceZones | None: ...


class LapMatchingStore(Protocol):
    def get(self, garmin_id: int) -> SavedLapMatching | None: ...

    def save(self, matching: SavedLapMatching) -> None: ...

    def delete(self, garmin_id: int) -> None: ...


class RunEfforts(Protocol):
    def of_run(self, garmin_id: int, ranks: int) -> list[RunEffort]:
        """The run's best efforts, shortest distance first, with a rank in the top `ranks`."""
        ...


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
        sessions: SessionLookup,
        zones: PaceZoneSource,
        matchings: LapMatchingStore,
        efforts: RunEfforts,
        now: Callable[[], datetime],
    ) -> None:
        self._activities = activities
        self._files = files
        self._source = source
        self._reader = reader
        self._routes = routes
        self._hr_zones = hr_zones
        self._sessions = sessions
        self._zones = zones
        self._matchings = matchings
        self._efforts = efforts
        self._keys = keys
        self._now = now
        self._lock = threading.Lock()

    def review(self, garmin_id: int) -> RunReview:
        """The activity with its laps and mile and kilometer splits, when its file can be read."""
        activity = self._activities.get(garmin_id)
        if activity is None:
            raise ActivityNotFoundError
        session = self._sessions.sessions_of([garmin_id]).get(garmin_id)
        unplanned = shows_unplanned(activity, session, self._sessions.first_plan_day())
        weeks = self._sessions.active_weeks()
        linkable = weeks is not None and weeks[0] <= activity.started_at_local.date() < weeks[1]
        summary = RunReview(
            activity, FileState.NONE, session=session, unplanned=unplanned, linkable=linkable
        )
        if activity.type != ActivityType.RUN:
            return summary
        file = self.activity_file(garmin_id)
        if file is None:
            return replace(summary, file=FileState.UNAVAILABLE)
        recording = self._reader.read(file.content) if file.content is not None else None
        if self._routes.get(garmin_id) is None:
            # Runs opened before routes were stored get their thumbnail now.
            self._store_route(garmin_id, recording)
        if recording is None:
            return summary
        distance_m = activity.distance_m or 0.0
        zone = self._rep_zone(session)
        laps = _named_laps(recording.laps, zone)
        lap_steps = self._lap_steps(garmin_id, recording.laps, session, zone)
        scored = any(lap.score is not None for lap in laps) or (
            lap_steps is not None and any(step.score is not None for step in lap_steps.steps)
        )
        return replace(
            summary,
            file=FileState.READ,
            laps=laps,
            lap_steps=lap_steps,
            rep_zone=zone if scored else None,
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
            efforts=tuple(self._efforts.of_run(garmin_id, TOP)),
        )

    def trend_reps(self, session: RunSession) -> tuple[Rep, ...] | None:
        """The reps of the session's stored activity file: the reps of a workout on the watch,
        else the rep steps that its laps match. None with no stored file or no content, or laps
        that do not fit the steps. It never downloads, so the weekly review never calls
        Garmin."""
        if session.activity is None:
            return None
        garmin_id = session.activity.garmin_id
        file = self._files.get(garmin_id)
        recording = (
            None if file is None or file.content is None else self._reader.read(file.content)
        )
        if recording is None:
            return None
        laps = recording.laps
        if _is_workout(laps):
            return tuple(
                Rep(lap.distance_m, lap.timer_s, lap.average_hr)
                for lap in laps
                if lap.intensity not in WORKOUT_LAP_NAMES
            )
        steps = self._lap_steps(garmin_id, laps, session, None)
        if steps is None or steps.match is StepMatch.NONE:
            return None
        return tuple(
            Rep(step.distance_m, step.timer_s, step.average_hr)
            for step in steps.steps
            if step.kind is LegKind.REP and step.laps
        )

    def run_hr_zones(self) -> HeartRateZones | None:
        """The heart rate zones that apply to a run."""
        return next(
            (zones for sport in RUN_SPORTS if (zones := self._hr_zones.get(sport)) is not None),
            None,
        )

    def match_laps(self, garmin_id: int, legs: Sequence[int]) -> RunReview:
        """Save the runner's matching of the laps to the steps: the step of each lap, in order.

        Raise LapMatchingError when the run has no steps to match or the matching does not fit.
        """
        review = self.review(garmin_id)
        session = review.session
        if review.lap_steps is None or not isinstance(session, RunSession) or session.id is None:
            raise LapMatchingError
        if not matching_fits(legs, len(review.laps), len(review.lap_steps.steps)):
            raise LapMatchingError
        key = steps_key(session.steps)
        self._matchings.save(SavedLapMatching(garmin_id, session.id, key, tuple(legs)))
        return self.review(garmin_id)

    def reset_laps(self, garmin_id: int) -> RunReview:
        """Drop the runner's matching, so that the laps match the steps automatically."""
        self._matchings.delete(garmin_id)
        return self.review(garmin_id)

    def _lap_steps(
        self,
        garmin_id: int,
        laps: Sequence[Lap],
        session: RunSession | LiftingSession | None,
        zone: PaceZone | None,
    ) -> LapSteps | None:
        """The laps matched to the steps of a linked hard session: the runner's matching while it
        fits the session and its steps, else the automatic one. None for a run with no steps, or
        laps from a workout on the watch, which name their own steps."""
        if (
            not isinstance(session, RunSession)
            or session.run_type not in HARD_RUNS
            or not session.steps
            or not laps
            or _is_workout(laps)
        ):
            return None
        legs = step_legs(session)
        saved = self._matchings.get(garmin_id)
        if (
            saved is not None
            and saved.session_id == session.id
            and saved.steps_key == steps_key(session.steps)
            and matching_fits(saved.legs, len(laps), len(legs))
        ):
            return LapSteps(StepMatch.MANUAL, _steps(legs, laps, saved.legs, zone), saved.legs)
        matching = match_laps(laps, legs, self._zones.current())
        if matching is None or not matching.fits:
            steps = tuple(_review_step(leg, name, laps, (), zone) for leg, name in _named(legs))
            return LapSteps(StepMatch.NONE, steps, matching.legs if matching else ())
        return LapSteps(StepMatch.AUTOMATIC, _steps(legs, laps, matching.legs, zone), matching.legs)

    def _rep_zone(self, session: RunSession | LiftingSession | None) -> PaceZone | None:
        """The pace zone of a linked hard session, not a race, from the current pace zones."""
        if not isinstance(session, RunSession) or session.run_type not in HARD_RUNS:
            return None
        zones = self._zones.current()
        if zones is None:
            return None
        return next((z for z in zones.zones if z.name == session.pace_zone), None)

    def _time_in_hr_zones(
        self, samples: Sequence[Sample], duration_s: float
    ) -> tuple[HrZoneTime, ...] | None:
        zones = self.run_hr_zones()
        return None if zones is None else time_in_hr_zones(samples, zones.floors_bpm, duration_s)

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


def _is_workout(laps: Sequence[Lap]) -> bool:
    """Whether the laps come from a workout on the watch, which tags its warm-up, recoveries and
    cool-down."""
    return any(lap.intensity in WORKOUT_LAP_NAMES for lap in laps)


def _named(legs: Sequence[StepLeg]) -> list[tuple[StepLeg, str]]:
    """Each leg with its name: a single rep is named by its pace zone, more are numbered."""
    reps = sum(leg.kind is LegKind.REP for leg in legs)
    recoveries = sum(leg.kind is LegKind.RECOVERY for leg in legs)
    named: list[tuple[StepLeg, str]] = []
    counts = {LegKind.REP: 0, LegKind.RECOVERY: 0}
    for leg in legs:
        if leg.kind is LegKind.WARMUP:
            name = "Warm-up"
        elif leg.kind is LegKind.COOLDOWN:
            name = "Cool-down"
        else:
            counts[leg.kind] += 1
            many = (reps if leg.kind is LegKind.REP else recoveries) > 1
            base = "Recovery" if leg.kind is LegKind.RECOVERY else "Rep"
            if leg.kind is LegKind.REP and not many:
                name = leg.zone.value.capitalize()
            else:
                name = f"{base} {counts[leg.kind]}" if many else base
        named.append((leg, name))
    return named


def _steps(
    legs: Sequence[StepLeg], laps: Sequence[Lap], matching: Sequence[int], zone: PaceZone | None
) -> tuple[ReviewStep, ...]:
    """Each leg with the laps that `matching` gives it."""
    return tuple(
        _review_step(
            leg, name, laps, tuple(i for i, leg_of in enumerate(matching) if leg_of == index), zone
        )
        for index, (leg, name) in enumerate(_named(legs))
    )


def _review_step(
    leg: StepLeg,
    name: str,
    laps: Sequence[Lap],
    positions: tuple[int, ...],
    zone: PaceZone | None,
) -> ReviewStep:
    """A leg with its laps added up. A rep with laps is scored against the zone."""
    own = [laps[i] for i in positions]
    total = Lap(sum(lap.timer_s for lap in own), sum(lap.distance_m for lap in own))
    timed = [(lap.average_hr, lap.timer_s) for lap in own if lap.average_hr is not None]
    timed_s = sum(seconds for _, seconds in timed)
    hr = round(sum(hr * seconds for hr, seconds in timed) / timed_s) if timed_s > 0 else None
    score = rep_score(total, zone) if zone is not None and leg.kind is LegKind.REP else None
    return ReviewStep(
        leg.kind,
        name,
        leg.distance_m,
        leg.zone,
        positions,
        total.distance_m,
        total.timer_s,
        hr,
        score,
    )


def _named_laps(laps: Sequence[Lap], zone: PaceZone | None) -> tuple[ReviewLap, ...]:
    """Name the laps of a workout by their step, and other laps by their number.

    With a zone, each rep of the workout gets its score.
    """
    workout = _is_workout(laps)
    named: list[ReviewLap] = []
    reps = 0
    for number, lap in enumerate(laps, start=1):
        step = WORKOUT_LAP_NAMES.get(lap.intensity) if lap.intensity is not None else None
        score = None
        if not workout:
            name = f"Lap {number}"
        elif step is not None:
            name = step
        else:
            reps += 1
            name = f"Rep {reps}"
            score = rep_score(lap, zone) if zone is not None else None
        named.append(ReviewLap(name, lap.distance_m, lap.timer_s, lap.average_hr, score))
    return tuple(named)
