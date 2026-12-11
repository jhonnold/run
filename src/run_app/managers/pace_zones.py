from collections.abc import Callable
from datetime import date, datetime
from typing import Protocol

from run_app.errors import ActivityNotFoundError, InvalidResultError
from run_app.models import Activity, ActivityType, PaceZones, Result
from run_app.pace_zones import MAX_DISTANCE_M, MIN_DISTANCE_M, latest, pace_zones, vdot


class ResultStore(Protocol):
    def list(self) -> list[Result]:
        """Return the results in the order they were last logged. A re-logged result moves last."""
        ...

    def save(self, result: Result, logged_at: datetime) -> None:
        """Add the result, or update the one from the same Garmin activity."""
        ...


class ActivityLookup(Protocol):
    def get(self, garmin_id: int) -> Activity | None: ...


class StepSource(Protocol):
    def approved_step(self, result: Result) -> float:
        """The sum of the fitness trend steps approved for `result`."""
        ...


class _NoSteps:
    def approved_step(self, result: Result) -> float:
        del result
        return 0.0


NO_STEPS = _NoSteps()


class PaceZoneManager:
    """Keep the results that the runner logs, and calculate the pace zones from the latest one,
    at its VDOT moved by the fitness trend steps approved for it."""

    def __init__(
        self,
        results: ResultStore,
        activities: ActivityLookup,
        today: Callable[[], date],
        now: Callable[[], datetime],
        steps: StepSource = NO_STEPS,
    ) -> None:
        self._results = results
        self._activities = activities
        self._today = today
        self._now = now
        self._steps = steps

    def current(self) -> PaceZones | None:
        result = latest(self._results.list())
        return self._zones(result) if result is not None else None

    def _zones(self, result: Result) -> PaceZones:
        step = self._steps.approved_step(result)
        return pace_zones(result, vdot(result.distance_m, result.duration_s) + step)

    def from_activity(self, garmin_id: int) -> Result:
        """The result of a Garmin run, with its distance, time, date and name."""
        activity = self._activities.get(garmin_id)
        if activity is None:
            raise ActivityNotFoundError
        if activity.type is not ActivityType.RUN or not activity.distance_m:
            msg = "Pick a run with a distance."
            raise InvalidResultError(msg)
        return Result(
            distance_m=activity.distance_m,
            duration_s=activity.duration_s,
            run_on=activity.started_at_local.date(),
            name=activity.name,
            garmin_id=activity.garmin_id,
        )

    def preview(self, result: Result) -> PaceZones:
        """The pace zones as they would be after the result is logged.

        An older result than the latest one leaves the zones as they are.
        """
        self._validate(result)
        return self._zones(latest([*self._results.list(), result]) or result)

    def log(self, result: Result) -> PaceZones:
        self._validate(result)
        self._results.save(result, self._now())
        return self._zones(latest(self._results.list()) or result)

    def _validate(self, result: Result) -> None:
        if result.duration_s <= 0:
            msg = "Enter a time above zero."
            raise InvalidResultError(msg)
        if not MIN_DISTANCE_M <= result.distance_m <= MAX_DISTANCE_M:
            msg = "Enter a distance from 1,500 m to the marathon."
            raise InvalidResultError(msg)
        if result.run_on > self._today():
            msg = "Enter a date that is not in the future."
            raise InvalidResultError(msg)
