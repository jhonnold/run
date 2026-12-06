from datetime import date, timedelta

import pytest

from run_app.health_signals import (
    HealthPoint,
    HealthSeries,
    HealthSignal,
    HealthValue,
    NormalRange,
    average,
    latest,
    normal_range,
    points_needed,
    series,
)
from run_app.suggestions import causes

TODAY = date(2026, 12, 4)


def ago(days: int) -> date:
    return TODAY - timedelta(days=days)


# d1..d7 = 60, —, 62, 58, —, 64, 61, with d7 today.
WEEK = {ago(6): 60.0, ago(4): 62.0, ago(3): 58.0, ago(1): 64.0, ago(0): 61.0}


@pytest.mark.parametrize(
    ("day", "expected"),
    [(ago(6), None), (ago(4), None), (ago(3), 60.0), (ago(2), None), (ago(0), 61.0)],
    ids=["d1 one value", "d3 two values", "d4 three values", "d5 no value", "d7"],
)
def test_the_average_needs_a_value_on_the_day_and_three_in_seven_days(
    day: date, expected: float | None
) -> None:
    assert average(WEEK, day) == expected


def test_the_average_leaves_out_values_older_than_seven_days() -> None:
    assert average({ago(7): 0.0, **WEEK}, ago(0)) == 61.0


def test_the_normal_range_is_the_middle_half_of_sixty_days() -> None:
    hrv = {ago(index): 50.0 + index for index in range(20)}

    assert normal_range({ago(60): 500.0, **hrv}, TODAY) == NormalRange(54.75, 64.25)


def test_the_normal_range_needs_fourteen_values() -> None:
    values = {ago(index): 50.0 + index for index in range(14)}

    assert normal_range(values, TODAY) is not None
    assert normal_range({day: values[day] for day in list(values)[:13]}, TODAY) is None


@pytest.mark.parametrize(
    ("day", "found"),
    [(ago(0), True), (ago(6), True), (ago(7), False)],
    ids=["today", "6 days old", "7 days old"],
)
def test_the_latest_value_is_at_most_six_days_old(day: date, *, found: bool) -> None:
    by_day = {ago(10): 70.0, day: 72.0}

    expected = HealthValue(day, HealthSignal.HRV, 72.0) if found else None
    assert latest(HealthSignal.HRV, by_day, TODAY) == expected


def test_a_series_has_one_point_per_day_ending_today_and_a_gap_for_a_missing_day() -> None:
    values = [
        HealthValue(ago(day), HealthSignal.RESTING_HR, 48.0 + day) for day in range(20) if day != 2
    ]
    values.append(HealthValue(ago(2), HealthSignal.HRV, 51.0))

    hr = series(HealthSignal.RESTING_HR, values, TODAY, 14)

    assert len(hr.points) == 14
    assert hr.points[0].day == ago(13)
    assert (hr.points[-1].day, hr.points[-1].value) == (TODAY, 48.0)
    assert hr.points[-1].average == pytest.approx((48 + 49 + 51 + 52 + 53 + 54) / 6)
    assert hr.points[-3] == HealthPoint(ago(2), None, None)
    assert hr.latest == HealthValue(TODAY, HealthSignal.RESTING_HR, 48.0)
    assert hr.normal_range is not None
    assert series(HealthSignal.WEIGHT, values, TODAY, 14) == HealthSeries(
        HealthSignal.WEIGHT,
        None,
        None,
        tuple(HealthPoint(point.day, None, None) for point in hr.points),
    )


def test_the_points_needed_cover_the_first_average_and_the_normal_range() -> None:
    assert points_needed(TODAY, 90) == ago(95)
    assert points_needed(TODAY, 14) == ago(59)


NORMAL = (57.0, 58.0, 56.0)
"""HRV on the last 3 days, oldest first, in its normal range of 55 to 60 ms."""


def _signals(
    hrv: tuple[float, ...] = NORMAL,
    hr: tuple[float, ...] = (49.0, 49.0, 49.0),
    *,
    days: int = 60,
    gap: date | None = None,
) -> list[HealthValue]:
    """`days` days that end today: HRV at 55 and 60 ms and resting heart rate at 48 and 50 bpm,
    in turn, then the given last 3 days. HRV has no value on `gap`."""
    values: list[HealthValue] = []
    for n in range(days):
        if ago(n) != gap:
            values.append(
                HealthValue(ago(n), HealthSignal.HRV, hrv[2 - n] if n < 3 else 55.0 + 5 * (n % 2))
            )
        values.append(
            HealthValue(ago(n), HealthSignal.RESTING_HR, hr[2 - n] if n < 3 else 48.0 + 2 * (n % 2))
        )
    return values


LOW, HIGH = (40.0, 39.0, 38.0), (60.0, 61.0, 62.0)


@pytest.mark.parametrize(
    ("values", "signals"),
    [
        (_signals(LOW), [HealthSignal.HRV]),
        (_signals((40.0, 57.0, 38.0)), []),
        (_signals(LOW, gap=ago(1)), []),
        (_signals(LOW, days=13), []),
        (_signals((55.0, 55.0, 55.0)), []),
        (_signals(hr=HIGH), [HealthSignal.RESTING_HR]),
        (_signals(LOW, HIGH), [HealthSignal.HRV, HealthSignal.RESTING_HR]),
        (_signals(), []),
    ],
    ids=[
        "HRV low 3 days",
        "2 low and 1 normal",
        "a missing day",
        "13 values, no normal range",
        "on the low bound",
        "resting heart rate high",
        "both",
        "normal",
    ],
)
def test_a_signal_causes_a_suggestion_only_when_off_its_normal_range_each_of_3_days(
    values: list[HealthValue], signals: list[HealthSignal]
) -> None:
    found = causes(values, TODAY)

    assert [cause.signal for cause in found] == signals
    for cause in found:
        assert [v.day for v in cause.values] == [ago(2), ago(1), ago(0)]
        assert cause.normal_range == (
            NormalRange(55.0, 60.0) if cause.signal is HealthSignal.HRV else NormalRange(48.0, 50.0)
        )
