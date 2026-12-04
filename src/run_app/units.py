"""Meters in each distance unit."""

from run_app.models import DistanceUnit

METERS_PER_MILE = 1609.344
METERS_PER_KM = 1000.0


def meters_per(unit: DistanceUnit) -> float:
    """The meters in one `unit`."""
    return METERS_PER_MILE if unit == DistanceUnit.MILES else METERS_PER_KM
