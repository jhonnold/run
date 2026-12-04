"""Meters in each distance unit and kilograms in each weight unit."""

from run_app.models import DistanceUnit, WeightUnit

METERS_PER_MILE = 1609.344
METERS_PER_KM = 1000.0
KG_PER_LB = 0.45359237


def meters_per(unit: DistanceUnit) -> float:
    """The meters in one `unit`."""
    return METERS_PER_MILE if unit == DistanceUnit.MILES else METERS_PER_KM


def kg_per(unit: WeightUnit) -> float:
    """The kilograms in one `unit`."""
    return KG_PER_LB if unit == WeightUnit.POUNDS else 1.0
