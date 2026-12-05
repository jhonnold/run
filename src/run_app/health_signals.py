"""Health signals: the daily values from Garmin, their 7-day average and their normal range."""

import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum

from run_app.models import GarminResponse

RANGE_DAYS = (14, 30, 90, 365)
"""The ranges that the Health page offers, in days that end today."""
AVERAGE_DAYS = 7
"""The days that the average of one day covers, that day last."""
MIN_AVERAGE_VALUES = 3
"""With fewer values in its days, a day has no average."""
NORMAL_RANGE_DAYS = 60
"""The days that end today, whose values give the normal range."""
MIN_NORMAL_RANGE_VALUES = 14
"""With fewer values in those days, a signal has no normal range."""
LATEST_DAYS = 7
"""The days that end today, in which the latest value is looked for."""


class HealthSignal(StrEnum):
    """A daily measurement from Garmin. The values carry SI units."""

    SLEEP = "sleep"
    """Seconds asleep, on the day of waking."""
    HRV = "hrv"
    """The overnight average, in ms."""
    RESTING_HR = "resting_hr"
    """In bpm."""
    BODY_BATTERY = "body_battery"
    """The highest level of the day. Garmin sends no level at waking."""
    STRESS = "stress"
    """The average level of the day."""
    STEPS = "steps"
    VO2_MAX = "vo2_max"
    """In ml/kg/min."""
    WEIGHT = "weight"
    """In kg."""
    BMI = "bmi"
    """In kg/m²."""


@dataclass(frozen=True)
class HealthValue:
    """The value of one health signal on one day. A day with no value has no `HealthValue`."""

    day: date
    signal: HealthSignal
    value: float


@dataclass(frozen=True)
class HealthPoint:
    """One day of a chart. None is a gap, never 0."""

    day: date
    value: float | None
    average: float | None


@dataclass(frozen=True)
class NormalRange:
    """The middle half of the values of one signal: the 25th to the 75th percentile."""

    low: float
    high: float


@dataclass(frozen=True)
class HealthSeries:
    """One signal over a range of days that ends today, oldest first."""

    signal: HealthSignal
    latest: HealthValue | None
    normal_range: NormalRange | None
    points: tuple[HealthPoint, ...]


@dataclass(frozen=True)
class HealthFetch:
    """The values that one read from Garmin gave, and the raw responses that held them."""

    responses: tuple[GarminResponse, ...]
    values: tuple[HealthValue, ...]
    unread: tuple[tuple[HealthSignal, str], ...] = ()
    """Each signal that the responses had entries for but no value, with its first endpoint."""


@dataclass(frozen=True)
class HealthSyncAttempt:
    """One read of the health signals. An attempt with no error succeeded."""

    started_at: datetime
    finished_at: datetime
    error: str | None = None


@dataclass(frozen=True)
class HealthSyncHistory:
    last_attempt: HealthSyncAttempt | None = None
    last_success: HealthSyncAttempt | None = None


class HealthSyncState(StrEnum):
    NEVER = "never"
    OK = "ok"
    FAILED = "failed"


@dataclass(frozen=True)
class HealthSyncStatus:
    """The state of the health reads. `last_synced_at` is the end of the last good read."""

    state: HealthSyncState
    last_synced_at: datetime | None = None
    error: str | None = None


def points_needed(today: date, days: int) -> date:
    """The first day whose value a series of `days` days needs: for the average of its first day,
    or for the normal range."""
    first_point = today - timedelta(days=days - 1)
    return min(
        first_point - timedelta(days=AVERAGE_DAYS - 1),
        today - timedelta(days=NORMAL_RANGE_DAYS - 1),
    )


def _window(by_day: Mapping[date, float], last: date, days: int) -> list[float]:
    first = last - timedelta(days=days - 1)
    return [value for day, value in by_day.items() if first <= day <= last]


def average(by_day: Mapping[date, float], day: date) -> float | None:
    """The mean of the values in the `AVERAGE_DAYS` days that end on `day`.

    None when `day` has no value, so that the average breaks where the values do, or when those
    days hold fewer than `MIN_AVERAGE_VALUES` values.
    """
    if day not in by_day:
        return None
    values = _window(by_day, day, AVERAGE_DAYS)
    if len(values) < MIN_AVERAGE_VALUES:
        return None
    return statistics.fmean(values)


def normal_range(by_day: Mapping[date, float], today: date) -> NormalRange | None:
    """The 25th to the 75th percentile of the values in the `NORMAL_RANGE_DAYS` days that end
    today, or None with fewer than `MIN_NORMAL_RANGE_VALUES` values."""
    values = _window(by_day, today, NORMAL_RANGE_DAYS)
    if len(values) < MIN_NORMAL_RANGE_VALUES:
        return None
    low, _, high = statistics.quantiles(values, n=4, method="inclusive")
    return NormalRange(low, high)


def latest(signal: HealthSignal, by_day: Mapping[date, float], today: date) -> HealthValue | None:
    """The most recent value in the `LATEST_DAYS` days that end today."""
    first = today - timedelta(days=LATEST_DAYS - 1)
    days = [day for day in by_day if first <= day <= today]
    if not days:
        return None
    day = max(days)
    return HealthValue(day, signal, by_day[day])


def series(
    signal: HealthSignal,
    values: Sequence[HealthValue],
    today: date,
    days: int,
) -> HealthSeries:
    """The series of one signal over `days` days that end today. `values` may hold other
    signals, which are ignored."""
    by_day = {value.day: value.value for value in values if value.signal is signal}
    first = today - timedelta(days=days - 1)
    points = tuple(
        HealthPoint(day, by_day.get(day), average(by_day, day))
        for day in (first + timedelta(days=index) for index in range(days))
    )
    return HealthSeries(signal, latest(signal, by_day, today), normal_range(by_day, today), points)
