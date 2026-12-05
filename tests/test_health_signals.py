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
