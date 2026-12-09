from run_app.heart_rate_zones import heart_rate_targets
from run_app.managers.review import RUN_SPORTS, HeartRateZoneLookup
from run_app.models import HeartRateTarget


class HeartRateZoneManager:
    """Give the heart rate zone that each pace zone aims at, from the zones Garmin holds."""

    def __init__(self, hr_zones: HeartRateZoneLookup) -> None:
        self._hr_zones = hr_zones

    def targets(self) -> tuple[HeartRateTarget, ...] | None:
        """The targets from the heart rate zones of a run, or None with no heart rate zones."""
        for sport in RUN_SPORTS:
            zones = self._hr_zones.get(sport)
            if zones is not None:
                return heart_rate_targets(zones.floors_bpm)
        return None
