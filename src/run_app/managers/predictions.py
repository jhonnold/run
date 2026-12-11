from typing import Protocol

from run_app.baseline import effective_values
from run_app.errors import InvalidEventError
from run_app.models import Baseline, PaceZones, Prediction
from run_app.pace_zones import predict
from run_app.plan import EVENT_DISTANCE, MAX_EVENT_M, MIN_EVENT_M


class PaceZoneSource(Protocol):
    def current(self) -> PaceZones | None: ...


class BaselineSource(Protocol):
    def baseline(self) -> Baseline: ...


class PredictionManager:
    """Predict the finish time range of an event from the current VDOT and the baseline."""

    def __init__(self, zones: PaceZoneSource, baseline: BaselineSource) -> None:
        self._zones = zones
        self._baseline = baseline

    def predict(self, distance_m: float) -> Prediction | None:
        """The predicted range, or None with no result or no baseline: a plan build needs both."""
        if not MIN_EVENT_M <= distance_m <= MAX_EVENT_M:
            raise InvalidEventError(EVENT_DISTANCE)
        zones = self._zones.current()
        if zones is None:
            return None
        values = effective_values(self._baseline.baseline())
        if values is None:
            return None
        return predict(zones.result, values, distance_m, zones.vdot)
