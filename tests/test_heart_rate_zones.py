from datetime import UTC, datetime

from run_app.heart_rate_zones import heart_rate_targets
from run_app.managers.heart_rate_zones import HeartRateZoneManager
from run_app.models import HeartRateTarget, HeartRateZones, PaceZoneName
from tests.fakes import FakeHeartRateZoneStore

AT = datetime(2026, 12, 9, 12, tzinfo=UTC)
FLOORS = (100, 128, 142, 156, 170)


def test_each_pace_zone_but_repetition_aims_at_its_heart_rate_zones() -> None:
    assert heart_rate_targets(FLOORS) == (
        HeartRateTarget(PaceZoneName.EASY, 1, 3, None, 155),
        HeartRateTarget(PaceZoneName.THRESHOLD, 4, 4, 156, 169),
        HeartRateTarget(PaceZoneName.INTERVAL, 5, 5, 170, None),
    )


def test_the_running_zones_come_before_the_default_zones() -> None:
    running = HeartRateZones("RUNNING", FLOORS, AT)
    default = HeartRateZones("DEFAULT", (90, 120, 140, 150, 160), AT)

    assert HeartRateZoneManager(FakeHeartRateZoneStore(default, running)).targets() == (
        heart_rate_targets(FLOORS)
    )
    assert HeartRateZoneManager(FakeHeartRateZoneStore(default)).targets() == (
        heart_rate_targets(default.floors_bpm)
    )
    assert HeartRateZoneManager(FakeHeartRateZoneStore()).targets() is None
